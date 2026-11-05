"""Tests for the package, unreleased and deps commands' command-line behavior."""
import json
import time

import pytest
import typer
from typer.testing import CliRunner

from broforce_tools import thunderstore
from broforce_tools.cli import _run_batch, app
from broforce_tools.config import get_cache_file
from broforce_tools.project import Project
from broforce_tools.thunderstore import PromptCancelled
from conftest import make_mod as _mod

runner = CliRunner()


@pytest.fixture
def repo_env(tmp_path, monkeypatch):
    repos_parent = tmp_path / "repos"
    repo = repos_parent / "TestRepo"
    _mod(repo, "GoodMod")
    _mod(repo, "BrokenMod")
    (repo / "BrokenMod" / "_ModContent" / "BrokenMod.dll").unlink()
    _mod(repo, "BareMod", manifest=False)
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "config.json").write_text(json.dumps({"repos": ["TestRepo"]}))
    monkeypatch.setenv("BROFORCE_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("BROFORCE_REPOS_PARENT", str(repos_parent))
    monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(tmp_path / "templates"))
    return repo


class TestRunBatch:
    def _projects(self, *names):
        return [Project(n, "R", n, "/tmp") for n in names]

    def test_failure_exits_one_after_running_the_rest(self, capsys):
        ran = []

        def action(project):
            ran.append(project.name)
            if project.name == "B":
                raise typer.Exit(1)

        with pytest.raises(typer.Exit) as excinfo:
            _run_batch(self._projects("A", "B", "C"), action)
        assert excinfo.value.exit_code == 1
        assert ran == ["A", "B", "C"]
        assert "1 project(s) failed: B" in capsys.readouterr().out

    def test_declined_prompt_is_skipped_not_failed(self, capsys):
        def action(project):
            raise typer.Exit()

        _run_batch(self._projects("A"), action)
        assert "skipped: A" in capsys.readouterr().out

    def test_cancelled_prompt_stops_the_batch(self):
        ran = []

        def action(project):
            ran.append(project.name)
            raise PromptCancelled()

        _run_batch(self._projects("A", "B"), action)
        assert ran == ["A"]


class TestUnreleasedBatch:
    def test_failed_project_gives_exit_one(self, repo_env):
        result = runner.invoke(app, ["unreleased", "--package", "BrokenMod"])
        assert result.exit_code == 1
        assert "failed: BrokenMod" in result.output

    def test_unknown_project_gives_exit_one(self, repo_env):
        result = runner.invoke(app, ["unreleased", "--package", "NoSuchMod"])
        assert result.exit_code == 1
        assert "'NoSuchMod' is not among the unreleased projects" in result.output

    def test_package_flags_pass_through(self, repo_env):
        first = runner.invoke(app, ["unreleased", "--package", "GoodMod", "--keep-unreleased"])
        assert first.exit_code == 0
        again = runner.invoke(app, ["unreleased", "--package", "GoodMod"])
        assert again.exit_code == 1
        assert "Use --overwrite" in again.output
        forced = runner.invoke(app, ["unreleased", "--package", "GoodMod", "--overwrite", "--keep-unreleased",
                                     "--no-update-deps", "--no-add-missing-deps", "--allow-outdated-changelog"])
        assert forced.exit_code == 0
        assert "(unreleased)" in (repo_env / "Releases" / "GoodMod" / "Changelog.md").read_text()


class TestPackageCommand:
    def test_project_without_manifest_points_at_init(self, repo_env):
        result = runner.invoke(app, ["package", "BareMod", "-y"])
        assert result.exit_code == 1
        assert "has no Thunderstore metadata" in result.output
        assert 'bt init-thunderstore "BareMod"' in result.output


class TestDepsCommand:
    def test_offline_refresh_says_it_failed_and_keeps_fetch_times(self, monkeypatch):
        monkeypatch.setattr(thunderstore, "fetch_thunderstore_version", lambda ns, pkg: None)
        cache = json.loads(get_cache_file().read_text())
        fetched = time.time() - 7200
        cache["timestamp"] = fetched
        get_cache_file().write_text(json.dumps(cache))

        result = runner.invoke(app, ["deps", "--refresh"])
        assert result.exit_code == 0
        assert "Refresh failed" in result.output
        assert "Cache refreshed" not in result.output
        assert "fetched 2.0h ago" in result.output
        assert json.loads(get_cache_file().read_text())["fetched_at"]["UMM"] == pytest.approx(fetched)

    def test_successful_refresh_records_fetch_times(self, monkeypatch):
        monkeypatch.setattr(thunderstore, "fetch_thunderstore_version", lambda ns, pkg: "1.0.0")
        result = runner.invoke(app, ["deps", "--refresh"])
        assert "Cache refreshed." in result.output
        fetched_at = json.loads(get_cache_file().read_text())["fetched_at"]
        assert set(fetched_at) == set(thunderstore.THUNDERSTORE_PACKAGES)

    def test_clear_cache_warns_about_offline_use(self):
        result = runner.invoke(app, ["--clear-cache"])
        assert "offline copy" in result.output
