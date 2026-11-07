"""Tests for bt list: one line per project, with or without Thunderstore metadata, in both release layouts."""
import errno
import json
import os
import sys

import pytest
from typer.testing import CliRunner

from broforce_tools import cli
from broforce_tools.cli import app
from conftest import make_mod, make_release, run_bt

runner = CliRunner()


def write_repos_config(bt_env, *repos):
    config_dir = bt_env.parent.parent / "config"
    (config_dir / "config.json").write_text(json.dumps({"repos": list(repos)}))


def make_flat_repo(bt_env, name="FlatRepo"):
    """A repo whose one project keeps its release files directly in Release/."""
    repo = bt_env.parent / name
    make_mod(repo, "FlatMod", manifest=False)
    make_release(repo / "Release", "FlatMod", changelog="## v0.3.0\n- Flat\n")
    return repo


def make_fixture(bt_env):
    """AlphaMod in Releases/AlphaMod/ with a csproj and differing versions; BareMod with no Thunderstore metadata."""
    make_mod(bt_env, "AlphaMod", changelog="## v1.2.0 (unreleased)\n- Faster\n")
    (bt_env / "AlphaMod" / "AlphaMod.csproj").write_text("<Project />")
    (bt_env / "AlphaMod" / "Other.csproj").write_text("<Project />")
    make_mod(bt_env, "BareMod", manifest=False)
    make_flat_repo(bt_env)
    write_repos_config(bt_env, "TestRepo", "FlatRepo")


def alpha_entry(repo):
    return {
        "name": "AlphaMod", "repo": "TestRepo", "type": "mod",
        "csproj": str(repo / "AlphaMod" / "AlphaMod.csproj"),
        "metadata": str(repo / "AlphaMod" / "_ModContent"),
        "release": str(repo / "Releases" / "AlphaMod"),
        "versions": {"changelog": "1.2.0", "manifest": "1.0.0", "metadata": "1.0.0"},
        "state": ["Changelog.md", "manifest.json", "README.md", "icon.png"],
    }


def bare_entry(repo):
    return {
        "name": "BareMod", "repo": "TestRepo", "type": "mod", "csproj": None,
        "metadata": str(repo / "BareMod" / "_ModContent"), "release": None,
        "versions": {"changelog": None, "manifest": None, "metadata": "1.0.0"}, "state": [],
    }


def flat_entry(repo):
    return {
        "name": "FlatMod", "repo": "FlatRepo", "type": "mod", "csproj": None,
        "metadata": str(repo / "FlatMod" / "_ModContent"), "release": str(repo / "Release"),
        "versions": {"changelog": "0.3.0", "manifest": "1.0.0", "metadata": "1.0.0"},
        "state": ["Changelog.md", "manifest.json", "README.md", "icon.png"],
    }


class TestPlain:
    def test_one_tab_separated_line_per_project_in_the_current_repo(self, bt_env):
        make_fixture(bt_env)
        result = run_bt(["list"], bt_env, separate_stderr=True)
        assert result.returncode == 0, result.stderr
        a = alpha_entry(bt_env)
        assert result.stdout.splitlines() == [
            "\t".join(["AlphaMod", "type=mod", f"csproj={a['csproj']}", f"metadata={a['metadata']}",
                       f"release={a['release']}", "versions=changelog:1.2.0,manifest:1.0.0,metadata:1.0.0",
                       "state=Changelog.md,manifest.json,README.md,icon.png"]),
            "\t".join(["BareMod", "type=mod", "csproj=", f"metadata={bt_env / 'BareMod' / '_ModContent'}",
                       "release=", "versions=changelog:-,manifest:-,metadata:1.0.0", "state="]),
        ]
        assert result.stderr == ""

    def test_all_repos_adds_the_repo_with_the_flat_release_layout(self, bt_env):
        make_fixture(bt_env)
        result = run_bt(["list", "--all-repos"], bt_env, separate_stderr=True)
        assert result.returncode == 0, result.stderr
        flat = flat_entry(bt_env.parent / "FlatRepo")
        lines = [line.split("\t") for line in result.stdout.splitlines()]
        assert [line[0] for line in lines] == ["AlphaMod", "BareMod", "FlatMod"]
        assert lines[2] == ["FlatMod", "type=mod", "csproj=", f"metadata={flat['metadata']}",
                            f"release={flat['release']}", "versions=changelog:0.3.0,manifest:1.0.0,metadata:1.0.0",
                            "state=Changelog.md,manifest.json,README.md,icon.png"]

    def test_state_names_only_the_files_that_exist(self, bt_env):
        releases = make_mod(bt_env, "AlphaMod")
        (releases / "icon.png").unlink()
        (releases / "Changelog.md").unlink()
        result = run_bt(["list"], bt_env, separate_stderr=True)
        assert result.stdout.splitlines()[0].endswith("\tversions=changelog:-,manifest:1.0.0,metadata:1.0.0\tstate=manifest.json,README.md")

    def test_the_csproj_named_for_the_project_wins(self, bt_env):
        make_fixture(bt_env)
        (bt_env / "AlphaMod" / "Aardvark.csproj").write_text("<Project />")
        entry = json.loads(run_bt(["list", "--json"], bt_env).stdout)["projects"][0]
        assert entry["csproj"] == str(bt_env / "AlphaMod" / "AlphaMod.csproj")

    def test_a_wardrobe_has_no_metadata_version(self, bt_env):
        wardrobe = bt_env / "Wearer" / "Wearer"
        wardrobe.mkdir(parents=True)
        (wardrobe / "Wearer.fa.json").write_text("{}")
        result = run_bt(["list", "--json"], bt_env, separate_stderr=True)
        entry = json.loads(result.stdout)["projects"][0]
        assert (entry["type"], entry["versions"]) == ("wardrobe", {"changelog": None, "manifest": None, "metadata": None})

    def test_an_unreadable_manifest_lists_without_its_version_and_warns_on_stderr(self, bt_env):
        releases = make_mod(bt_env, "AlphaMod")
        (releases / "manifest.json").write_text("{not json")
        result = run_bt(["list"], bt_env, separate_stderr=True)
        assert result.returncode == 0, result.stderr
        assert "manifest:-" in result.stdout and "Warning:" not in result.stdout
        assert "manifest.json is not valid JSON" in result.stderr

    def test_no_projects_prints_nothing(self, bt_env):
        result = run_bt(["list"], bt_env, separate_stderr=True)
        assert (result.returncode, result.stdout) == (0, "")

    def test_no_repos_is_an_error(self, tmp_path, monkeypatch):
        config_dir = tmp_path / "config"
        config_dir.mkdir()
        (config_dir / "config.json").write_text(json.dumps({"repos": []}))
        monkeypatch.setenv("BROFORCE_CONFIG_DIR", str(config_dir))
        monkeypatch.setenv("BROFORCE_REPOS_PARENT", str(tmp_path / "repos"))
        (tmp_path / "repos").mkdir()
        result = run_bt(["list"], tmp_path / "repos", separate_stderr=True)
        assert result.returncode == 1
        assert "Error: No repos configured" in result.stderr + result.stdout

    def test_a_file_error_is_an_error_line_with_exit_one(self, bt_env, monkeypatch):
        def deny(*args, **kwargs):
            raise PermissionError(errno.EACCES, "Permission denied", str(bt_env / "AlphaMod"))

        monkeypatch.setattr("broforce_tools.cli.find_projects", deny)
        result = runner.invoke(app, ["list"])
        assert result.exit_code == 1
        assert f"Error: {bt_env / 'AlphaMod'}: Permission denied" in result.output


class TestJson:
    def test_one_document_on_stdout_and_nothing_else(self, bt_env):
        make_fixture(bt_env)
        result = run_bt(["list", "--json"], bt_env, separate_stderr=True)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == {"projects": [alpha_entry(bt_env), bare_entry(bt_env)]}
        assert result.stdout.count("\n") > 1 and result.stdout.lstrip().startswith("{")
        assert result.stderr == ""

    def test_all_repos_holds_both_release_layouts(self, bt_env):
        make_fixture(bt_env)
        result = run_bt(["list", "--all-repos", "--json"], bt_env, separate_stderr=True)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == {"projects": [
            alpha_entry(bt_env), bare_entry(bt_env), flat_entry(bt_env.parent / "FlatRepo")]}

    def test_paths_are_absolute(self, bt_env):
        make_fixture(bt_env)
        for entry in json.loads(run_bt(["list", "--json"], bt_env).stdout)["projects"]:
            for key in ("csproj", "metadata", "release"):
                assert entry[key] is None or os.path.isabs(entry[key])

    def test_no_projects_is_an_empty_list(self, bt_env):
        result = run_bt(["list", "--json"], bt_env, separate_stderr=True)
        assert (result.returncode, json.loads(result.stdout)) == (0, {"projects": []})

    def test_an_unreadable_manifest_warns_on_stderr_and_stdout_stays_one_document(self, bt_env):
        releases = make_mod(bt_env, "AlphaMod")
        (releases / "manifest.json").write_text("{not json")
        result = run_bt(["list", "--json"], bt_env, separate_stderr=True)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)["projects"][0]["versions"]["manifest"] is None
        assert "not valid JSON" in result.stderr

    def test_a_file_error_gives_an_error_document_and_exit_one(self, bt_env, monkeypatch, capsys):
        unreadable = str(bt_env / "AlphaMod")

        def deny(*args, **kwargs):
            raise PermissionError(errno.EACCES, "Permission denied", unreadable)

        monkeypatch.setattr("broforce_tools.cli.find_projects", deny)
        monkeypatch.setattr(sys, "argv", ["bt", "list", "--json"])
        with pytest.raises(SystemExit) as exit_info:
            cli.run()
        captured = capsys.readouterr()
        assert exit_info.value.code == 1
        assert json.loads(captured.out) == {"error": f"{unreadable}: Permission denied"}
        assert f"Error: {unreadable}: Permission denied" in captured.err
