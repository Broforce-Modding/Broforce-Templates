"""bt package's placeholder warnings, package --check, and package --json."""
import errno
import io
import json
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from broforce_tools import cli, thunderstore
from broforce_tools.cli import app
from broforce_tools.paths import TemplatesDirNotFound
from broforce_tools.project import find_project_by_name
from broforce_tools.thunderstore import NO_AUTHOR_FAILURE, OUTDATED_CHANGELOG_FAILURE, check_package
from conftest import make_mod, make_release, run_bt

runner = CliRunner()

TEMPLATES = Path(__file__).parent.parent.parent
WARDROBE_PLACEHOLDER = TEMPLATES / "Wardrobe Template" / "placeholder.png"
FEATURES_PLACEHOLDER = "*Describe your mod's features here*"


def snapshot(root: Path) -> dict:
    """Every path under root, with each file's bytes."""
    return {str(p.relative_to(root)): p.read_bytes() if p.is_file() else None for p in root.rglob("*")}


def edit_manifest(releases: Path, **fields) -> None:
    path = releases / "manifest.json"
    path.write_text(json.dumps(dict(json.loads(path.read_text()), **fields)))


def finished(releases: Path) -> Path:
    """Give a release a README and website_url that raise no warning."""
    (releases / "README.md").write_text("# Ready\n\nDoes a thing.\n")
    edit_manifest(releases, website_url="https://example.com/ready")
    return releases


def report_lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if "Warning:" in line or "Error:" in line]


def make_wardrobe(repo: Path, sprite: bytes, sprite_name: str = "placeholder.png") -> Path:
    (repo / "Outfit").mkdir()
    (repo / "Outfit" / "Outfit.fa.json").write_text(json.dumps({"Name": "Outfit", "Wearer": "Brommando"}))
    (repo / "Outfit" / sprite_name).write_bytes(sprite)
    return finished(make_release(repo / "Releases" / "Outfit", "Outfit",
                                 deps=["UMM-UMM-1.0.0", "Gorzontrok-DresserMod-4.0.0"]))


class TestPlaceholderWarnings:
    @pytest.fixture
    def ready(self, bt_env):
        make_mod(bt_env, "Neighbour", manifest=False)
        return finished(make_mod(bt_env, "Ready"))

    def package(self, releases: Path) -> str:
        result = runner.invoke(app, ["package", "Ready", "-y"])
        assert result.exit_code == 0, result.output
        assert (releases / "Tester-Ready-1.0.0.zip").is_file()
        return result.output

    def test_finished_release_has_no_placeholder_warning(self, ready):
        assert "Warning:" not in self.package(ready)

    def test_readme_features_placeholder_warns(self, ready):
        (ready / "README.md").write_text(f"# Ready\n\n## Current Features\n\n{FEATURES_PLACEHOLDER}\n")
        assert f"Warning: README.md still has the template's placeholder text: {FEATURES_PLACEHOLDER}" \
            in self.package(ready)

    def test_leftover_placeholder_token_warns(self, ready):
        (ready / "README.md").write_text("# Ready\n\nDESCRIPTION_PLACEHOLDER\n")
        assert "Warning: README.md still has the template's placeholder text: DESCRIPTION_PLACEHOLDER" \
            in self.package(ready)

    @pytest.mark.parametrize("website_url", ["", "   ", None])
    def test_empty_website_url_warns(self, ready, website_url):
        edit_manifest(ready, website_url=website_url)
        assert "Warning: manifest.json has an empty website_url" in self.package(ready)

    def test_wardrobe_placeholder_sprite_warns_under_any_name(self, bt_env):
        make_mod(bt_env, "Neighbour", manifest=False)
        releases = make_wardrobe(bt_env, WARDROBE_PLACEHOLDER.read_bytes(), "OutfitSprite.png")
        result = runner.invoke(app, ["package", "Outfit", "-y"])
        assert result.exit_code == 0, result.output
        assert "Warning: OutfitSprite.png is still the Wardrobe Template's placeholder placeholder.png" in result.output
        assert list(releases.glob("*.zip"))

    def test_wardrobe_with_its_own_sprite_does_not_warn(self, bt_env):
        make_mod(bt_env, "Neighbour", manifest=False)
        make_wardrobe(bt_env, WARDROBE_PLACEHOLDER.read_bytes() + b"edited")
        result = runner.invoke(app, ["package", "Outfit", "-y"])
        assert result.exit_code == 0, result.output
        assert "placeholder" not in result.output


class TestCheck:
    @pytest.fixture
    def flawed(self, bt_env):
        """A project with one failing check (a long description) and placeholder README text."""
        make_mod(bt_env, "Neighbour", manifest=False)
        releases = make_mod(bt_env, "Flawed")
        (releases / "README.md").write_text(f"# Flawed\n\n{FEATURES_PLACEHOLDER}\n")
        edit_manifest(releases, description="x" * 251)
        return releases

    def test_prints_what_package_would_writes_nothing_and_exits_one(self, bt_env, flawed):
        before = snapshot(bt_env)
        checked = runner.invoke(app, ["package", "Flawed", "--check"])
        assert checked.exit_code == 1, checked.output
        assert snapshot(bt_env) == before

        packaged = runner.invoke(app, ["package", "Flawed", "-y"])
        assert packaged.exit_code == 1
        assert report_lines(checked.output) == report_lines(packaged.output)
        assert "Error: manifest.json description is 251 characters; Thunderstore allows 250" in checked.output
        assert f"Warning: README.md still has the template's placeholder text: {FEATURES_PLACEHOLDER}" in checked.output
        assert "Flawed: 1 check(s) failed" in checked.output

    def test_passing_check_exits_zero_and_writes_nothing(self, bt_env):
        make_mod(bt_env, "Neighbour", manifest=False)
        finished(make_mod(bt_env, "Ready"))
        before = snapshot(bt_env)
        result = runner.invoke(app, ["package", "Ready", "--check"])
        assert result.exit_code == 0, result.output
        assert "Ready: ready to package" in result.output
        assert snapshot(bt_env) == before

    def test_existing_zip_never_reaches_the_overwrite_prompt(self, bt_env):
        make_mod(bt_env, "Neighbour", manifest=False)
        releases = finished(make_mod(bt_env, "Ready"))
        assert runner.invoke(app, ["package", "Ready", "-y", "--keep-unreleased"]).exit_code == 0
        before = snapshot(bt_env)
        result = run_bt(["package", "Ready", "--check"], bt_env)
        assert result.returncode == 0, result.stdout
        assert "already exists" not in result.stdout
        assert snapshot(bt_env) == before
        assert (releases / "Tester-Ready-1.0.0.zip").is_file()

    def test_outdated_changelog_is_a_failure_and_the_other_checks_run(self, bt_env, flawed):
        edit_manifest(flawed, version_number="2.0.0")
        before = snapshot(bt_env)
        result = run_bt(["package", "Flawed", "--check", "--json"], bt_env, separate_stderr=True)
        assert result.returncode == 1, result.stderr
        (project,) = json.loads(result.stdout)["projects"]
        assert project["project"] == "Flawed"
        assert project["failures"] == [OUTDATED_CHANGELOG_FAILURE,
                                       "manifest.json description is 251 characters; Thunderstore allows 250"]
        assert f"README.md still has the template's placeholder text: {FEATURES_PLACEHOLDER}" in project["warnings"]
        assert snapshot(bt_env) == before

    def test_allow_outdated_changelog_drops_that_failure(self, bt_env):
        make_mod(bt_env, "Neighbour", manifest=False)
        releases = finished(make_mod(bt_env, "Ready"))
        edit_manifest(releases, version_number="2.0.0")
        assert runner.invoke(app, ["package", "Ready", "--check"]).exit_code == 1
        result = runner.invoke(app, ["package", "Ready", "--check", "--allow-outdated-changelog"])
        assert result.exit_code == 0, result.output

        result = run_bt(["package", "Ready", "--check", "--allow-outdated-changelog", "--json"], bt_env,
                        separate_stderr=True)
        assert result.returncode == 0, result.stderr
        (project,) = json.loads(result.stdout)["projects"]
        assert project["failures"] == []
        assert project["warnings"] == ["Changelog.md is out of date!"]
        assert "Warning: Changelog.md is out of date!" in result.stderr

    def test_unparsable_csproj_is_a_warning(self, bt_env):
        make_mod(bt_env, "Neighbour", manifest=False)
        finished(make_mod(bt_env, "Ready"))
        (bt_env / "Ready" / "Ready.csproj").write_text("<Project><not closed")
        result = run_bt(["package", "Ready", "--check", "--json"], bt_env, separate_stderr=True)
        assert result.returncode == 0, result.stderr
        (project,) = json.loads(result.stdout)["projects"]
        assert [w for w in project["warnings"] if w.startswith("Could not parse .csproj: ")]

    def test_missing_author_is_a_failure(self, bt_env):
        make_mod(bt_env, "Neighbour", manifest=False)
        releases = finished(make_mod(bt_env, "Ready"))
        edit_manifest(releases, author="")
        result = runner.invoke(app, ["package", "Ready", "--check"])
        assert result.exit_code == 1
        assert f"Error: {NO_AUTHOR_FAILURE}" in result.output

    def test_no_name_and_no_all_repos_names_the_argument(self, bt_env):
        make_mod(bt_env, "Ready")
        before = snapshot(bt_env)
        result = run_bt(["package", "--check"], bt_env)
        assert result.returncode == 1
        assert "Error: --check needs a project name argument" in result.stdout
        assert "--all-repos" in result.stdout
        assert snapshot(bt_env) == before

    def test_all_repos_checks_every_project_with_metadata_without_prompting(self, bt_env):
        other = bt_env.parent / "OtherRepo"
        make_mod(bt_env, "Ready")
        make_mod(bt_env, "Bare", manifest=False)
        make_mod(other, "Elsewhere")
        config = Path(bt_env.parent.parent / "config" / "config.json")
        config.write_text(json.dumps({"repos": ["TestRepo", "OtherRepo"]}))
        before = snapshot(bt_env.parent)

        result = run_bt(["package", "--check", "--all-repos", "--json"], bt_env, separate_stderr=True)
        assert result.returncode == 0, result.stderr
        assert sorted(p["project"] for p in json.loads(result.stdout)["projects"]) == ["Elsewhere", "Ready"]
        assert snapshot(bt_env.parent) == before

    def test_outdated_dependency_prints_what_package_y_does_and_writes_nothing(self, bt_env):
        make_mod(bt_env, "Neighbour", manifest=False)
        releases = finished(make_mod(bt_env, "OldDeps", deps=["UMM-UMM-0.1.0"]))
        before = snapshot(bt_env)
        checked = run_bt(["package", "OldDeps", "--check"], bt_env)
        assert checked.returncode == 0, checked.stdout
        assert snapshot(bt_env) == before
        assert json.loads((releases / "manifest.json").read_text())["dependencies"] == ["UMM-UMM-0.1.0"]

        packaged = run_bt(["package", "OldDeps", "-y"], bt_env)
        assert packaged.returncode == 0, packaged.stdout
        package_lines = [line for line in packaged.stdout.splitlines() if line.strip()]
        check_lines = [line for line in checked.stdout.splitlines() if line.strip()]
        assert check_lines[0] == "Checking OldDeps"
        assert check_lines[1:-1] == package_lines[:package_lines.index("Creating package: Tester-OldDeps-1.0.0.zip")]
        assert "Outdated dependencies detected:" in check_lines

    def test_never_prompts_with_a_terminal_attached(self, bt_env, monkeypatch):
        class FakeTerminal(io.StringIO):
            def isatty(self):
                return True

        def questionary_called(*args, **kwargs):
            raise AssertionError("check prompted")

        make_mod(bt_env, "Neighbour", manifest=False)
        releases = make_mod(bt_env, "Ready", deps=["UMM-UMM-0.1.0"])
        edit_manifest(releases, version_number="2.0.0", author="")
        monkeypatch.setattr(sys, "stdin", FakeTerminal())
        for name in ("confirm", "text", "select", "checkbox"):
            monkeypatch.setattr(f"questionary.{name}", questionary_called)

        project = find_project_by_name(str(bt_env.parent), "Ready", repos=["TestRepo"])
        report = check_package(project)
        assert report.failures == [OUTDATED_CHANGELOG_FAILURE, NO_AUTHOR_FAILURE]


class TestJson:
    def test_package_names_each_packaged_project(self, bt_env):
        make_mod(bt_env, "Neighbour", manifest=False)
        releases = make_mod(bt_env, "Ready")
        result = run_bt(["package", "Ready", "-y", "--json"], bt_env, separate_stderr=True)
        assert result.returncode == 0, result.stderr
        zip_path = releases / "Tester-Ready-1.0.0.zip"
        assert json.loads(result.stdout) == {"packages": [
            {"project": "Ready", "version": "1.0.0", "zip": str(zip_path)}]}
        assert zip_path.is_file()
        assert "Package created!" in result.stderr

    def test_passing_check_document(self, bt_env):
        make_mod(bt_env, "Neighbour", manifest=False)
        make_mod(bt_env, "Ready")
        result = run_bt(["package", "Ready", "--check", "--json"], bt_env, separate_stderr=True)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == {"projects": [
            {"project": "Ready", "failures": [], "warnings": ["manifest.json has an empty website_url"]}]}
        assert "Ready: ready to package" in result.stderr

    @pytest.mark.parametrize("name, error", [
        ("Bare", "'Bare' has no Thunderstore metadata (manifest.json)"),
        ("NoSuchMod", "Could not find project 'NoSuchMod'"),
    ])
    def test_check_that_cannot_run_gives_an_error_document(self, bt_env, name, error):
        make_mod(bt_env, "Bare", manifest=False)
        make_mod(bt_env, "Ready")
        result = run_bt(["package", name, "--check", "--json"], bt_env, separate_stderr=True)
        assert result.returncode == 1
        assert json.loads(result.stdout) == {"error": error}


def run_in_process(monkeypatch, capsys, *args):
    """Run bt's real entry with argv patched; returns (exit code, stdout, stderr)."""
    monkeypatch.setattr(sys, "argv", ["bt", *args])
    with pytest.raises(SystemExit) as exit_info:
        cli.run()
    captured = capsys.readouterr()
    return exit_info.value.code, captured.out, captured.err


class TestCheckErrors:
    @pytest.fixture
    def unreadable_manifest(self, bt_env, monkeypatch):
        """Ready and Broken, whose manifest.json can't be read; returns that manifest's path."""
        make_mod(bt_env, "Ready")
        broken = str(make_mod(bt_env, "Broken") / "manifest.json")
        read_json_file = thunderstore.read_json_file

        def deny(path):
            if path == broken:
                raise PermissionError(errno.EACCES, "Permission denied", path)
            return read_json_file(path)

        monkeypatch.setattr(thunderstore, "read_json_file", deny)
        return broken

    def test_file_error_under_all_repos_fails_that_project_and_checks_the_rest(
            self, unreadable_manifest, monkeypatch, capsys):
        code, out, err = run_in_process(monkeypatch, capsys, "package", "--check", "--all-repos", "--json")
        assert code == 1
        projects = {p["project"]: p for p in json.loads(out)["projects"]}
        assert projects["Broken"]["failures"] == [f"{unreadable_manifest}: Permission denied"]
        assert projects["Ready"]["failures"] == []

    def test_file_error_for_a_named_project_gives_an_error_document(self, unreadable_manifest, monkeypatch, capsys):
        code, out, err = run_in_process(monkeypatch, capsys, "package", "Broken", "--check", "--json")
        assert code == 1
        assert json.loads(out) == {"error": f"{unreadable_manifest}: Permission denied"}

    @pytest.fixture
    def no_templates(self, bt_env, monkeypatch):
        make_mod(bt_env, "Ready")

        def missing():
            raise TemplatesDirNotFound("Could not find the Broforce-Templates directory")

        monkeypatch.setattr(thunderstore, "get_templates_dir", missing)
        return bt_env

    def test_missing_templates_dir_is_an_error_line_under_package(self, no_templates):
        result = runner.invoke(app, ["package", "Ready", "-y"])
        assert result.exit_code == 1
        assert "Error: Could not find the Broforce-Templates directory" in result.output
        assert not isinstance(result.exception, TemplatesDirNotFound)
        assert not list((no_templates / "Releases" / "Ready").glob("*.zip"))

    def test_missing_templates_dir_is_a_failure_under_check(self, no_templates, monkeypatch, capsys):
        code, out, err = run_in_process(monkeypatch, capsys, "package", "Ready", "--check", "--json")
        assert code == 1
        assert json.loads(out) == {"projects": [
            {"project": "Ready", "failures": ["Could not find the Broforce-Templates directory"], "warnings": []}]}
