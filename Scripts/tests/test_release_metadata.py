"""Where a project's release metadata is looked up and written, as its repo grows."""
import json

from typer.testing import CliRunner

from broforce_tools.cli import app
from broforce_tools.project import Project, find_projects, get_releases_path
from conftest import make_mod

runner = CliRunner()


def _flat_manifest(folder, name):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.json").write_text(json.dumps({"name": name}))


class TestReleaseLookup:
    def test_flat_manifest_belongs_to_the_one_project_without_its_own_folder(self, bt_env):
        make_mod(bt_env, "BroMakerLib", manifest=False)
        make_mod(bt_env, "Helper", manifest=False)
        _flat_manifest(bt_env / "Release", "BroMaker")
        (bt_env / "Release" / "Helper").mkdir()
        repos_parent = str(bt_env.parent)
        assert get_releases_path(repos_parent, "TestRepo", "BroMakerLib") == str(bt_env / "Release")
        assert get_releases_path(repos_parent, "TestRepo", "Helper") is None

    def test_flat_manifest_stays_found_when_a_created_project_joins_the_repo(self, bt_env):
        make_mod(bt_env, "Original", manifest=False)
        _flat_manifest(bt_env / "Release", "Original")
        make_mod(bt_env, "Newcomer", manifest=False)
        (bt_env / "Release" / "Newcomer").mkdir()
        (bt_env / "Release" / "Newcomer" / "Changelog.md").write_text("## v1.0.0 (unreleased)\n")
        assert get_releases_path(str(bt_env.parent), "TestRepo", "Original") == str(bt_env / "Release")

    def test_flat_manifest_belongs_to_none_of_several_projects_without_folders(self, bt_env):
        make_mod(bt_env, "First", manifest=False)
        make_mod(bt_env, "Second", manifest=False)
        _flat_manifest(bt_env / "Releases", "First")
        projects = find_projects(str(bt_env.parent), ["TestRepo"])
        assert [p.has_thunderstore_metadata for p in projects] == [False, False]
        result = runner.invoke(app, ["init-thunderstore", "First", "-y", "-d", "desc"])
        assert result.exit_code == 0, result.output
        assert (bt_env / "Releases" / "First" / "manifest.json").exists()

    def test_own_folder_is_found_in_a_single_project_repo(self, bt_env):
        make_mod(bt_env, "Solo")
        assert get_releases_path(str(bt_env.parent), "TestRepo", "Solo") == str(bt_env / "Releases" / "Solo")


class TestInitWritesToTheProjectFolder:
    def test_single_project_repo_gets_its_own_folder_and_one_changelog(self, bt_env):
        result = runner.invoke(app, ["create", "-t", "wardrobe", "-n", "Outfit", "-a", "A", "-o", "TestRepo", "-y"])
        assert result.exit_code == 0, result.output
        result = runner.invoke(app, ["init-thunderstore", "Outfit", "-y", "-d", "desc"])
        assert result.exit_code == 0, result.output
        assert (bt_env / "Releases" / "Outfit" / "manifest.json").exists()
        assert len(list(bt_env.rglob("Changelog.md"))) == 1

    def test_flat_changelog_moves_into_the_new_folder(self, bt_env):
        make_mod(bt_env, "Solo", manifest=False)
        (bt_env / "Release").mkdir()
        (bt_env / "Release" / "Changelog.md").write_text("## v1.2.0 (unreleased)\n- kept\n")
        result = runner.invoke(app, ["init-thunderstore", "Solo", "-y", "-d", "desc"])
        assert result.exit_code == 0, result.output
        assert "- kept" in (bt_env / "Release" / "Solo" / "Changelog.md").read_text()
        assert not (bt_env / "Release" / "Changelog.md").exists()

    def test_project_with_a_manifest_is_refused(self, bt_env):
        releases = make_mod(bt_env, "Done")
        before = (releases / "manifest.json").read_text()
        result = runner.invoke(app, ["init-thunderstore", "Done", "-y", "-d", "new"])
        assert result.exit_code == 1
        assert str(releases / "manifest.json") in result.output
        assert (releases / "manifest.json").read_text() == before


class TestChangelogWithoutManifest:
    def test_changelog_commands_find_a_changelog_without_a_manifest(self, bt_env):
        make_mod(bt_env, "Fresh", manifest=False)
        make_mod(bt_env, "Other")
        changelog = bt_env / "Releases" / "Fresh" / "Changelog.md"
        changelog.parent.mkdir(parents=True)
        changelog.write_text("## v1.0.0 (unreleased)\n- Initial\n")
        result = runner.invoke(app, ["changelog", "add", "Fresh", "New entry"])
        assert result.exit_code == 0, result.output
        assert "- New entry" in changelog.read_text()
        assert "v1.0.0 (unreleased)" in runner.invoke(app, ["changelog", "show", "Fresh"]).output

    def test_missing_unreleased_header_hint_names_the_next_patch(self, bt_env):
        make_mod(bt_env, "Shipped", changelog="## v1.2.3\n- Released\n\n## v1.2.2\n- Older\n")
        result = runner.invoke(app, ["changelog", "add", "Shipped", "entry"])
        assert result.exit_code == 1
        assert "## v1.2.4 (unreleased)" in result.output

    def test_project_without_changelog_or_metadata_names_init(self, bt_env):
        make_mod(bt_env, "Bare", manifest=False)
        result = runner.invoke(app, ["changelog", "show", "Bare"])
        assert result.exit_code == 1
        assert 'bt init-thunderstore "Bare"' in result.output


def test_project_changelog_path_is_none_without_one(bt_env):
    make_mod(bt_env, "Bare", manifest=False)
    assert Project("Bare", "TestRepo", "Bare", str(bt_env.parent)).get_changelog_path() is None
