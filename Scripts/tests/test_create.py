"""Tests for the create command - project creation from templates."""
import json
import os
import re
import shutil
import stat
import subprocess

import pytest
from typer.testing import CliRunner

from broforce_tools.cli import app
from broforce_tools.colors import ARROW
from broforce_tools.config import get_cache_file
from conftest import WINDOWS, shell_quoted

runner = CliRunner()


@pytest.fixture
def create_env(tmp_path, monkeypatch, isolated_home):
    """Set up an environment for create command testing."""
    repos_parent = tmp_path / "repos"
    repo = repos_parent / "TestRepo"
    repo.mkdir(parents=True)

    # Point to the real Broforce-Templates for templates
    # __file__ is Scripts/tests/test_create.py, go up 2 to Scripts/, up 1 more to Broforce-Templates/
    templates_dir = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", templates_dir)
    monkeypatch.setenv("BROFORCE_REPOS_PARENT", str(repos_parent))

    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "config.json").write_text(json.dumps({
        "repos": ["TestRepo"],
        "repos_parent": str(repos_parent),
    }))
    monkeypatch.setenv("BROFORCE_CONFIG_DIR", str(config_dir))

    return {
        "repos_parent": repos_parent,
        "repo": repo,
        "templates_dir": templates_dir,
    }


class TestCreateMod:
    def test_a_repo_registered_by_absolute_path_gets_no_registration_note(self, create_env):
        config = create_env["repos_parent"].parent / "config" / "config.json"
        config.write_text(json.dumps({"repos": [create_env["repo"].as_posix()],
                                      "repos_parent": str(create_env["repos_parent"])}))
        result = runner.invoke(app, [
            "create", "-t", "mod", "-n", "TestMod", "-a", "TestAuthor",
            "-o", "TestRepo", "-y", "--no-thunderstore",
        ])
        assert result.exit_code == 0, result.output
        assert "is not in bt's configured repos" not in result.output

    def test_creates_mod_project(self, create_env):
        result = runner.invoke(app, [
            "create", "-t", "mod", "-n", "TestMod", "-a", "TestAuthor",
            "-o", "TestRepo", "-y", "--no-thunderstore",
        ])
        assert result.exit_code == 0
        project_dir = create_env["repo"] / "TestMod"
        assert project_dir.is_dir()
        # Check renamed files exist
        assert (project_dir / "TestMod" / "TestMod.csproj").exists()
        assert (project_dir / "TestMod" / "Main.cs").exists()

    def test_creates_changelog(self, create_env):
        runner.invoke(app, [
            "create", "-t", "mod", "-n", "TestMod", "-a", "TestAuthor",
            "-o", "TestRepo", "-y", "--no-thunderstore",
        ])
        changelog = create_env["repo"] / "Releases" / "TestMod" / "Changelog.md"
        assert changelog.exists()
        assert "(unreleased)" in changelog.read_text()

    def test_csproj_has_correct_name(self, create_env):
        runner.invoke(app, [
            "create", "-t", "mod", "-n", "My Cool Mod", "-a", "TestAuthor",
            "-o", "TestRepo", "-y", "--no-thunderstore",
        ])
        csproj = create_env["repo"] / "My Cool Mod" / "My Cool Mod" / "My Cool Mod.csproj"
        assert csproj.exists()
        content = csproj.read_text()
        assert "My Cool Mod" in content
        assert "Mod Template" not in content

    def test_copies_build_targets(self, create_env):
        runner.invoke(app, [
            "create", "-t", "mod", "-n", "TestMod", "-a", "TestAuthor",
            "-o", "TestRepo", "-y", "--no-thunderstore",
        ])
        targets = create_env["repo"] / "Scripts" / "BroforceModBuild.targets"
        assert targets.exists()

    def test_differing_build_targets_left_untouched(self, create_env):
        scripts_dir = create_env["repo"] / "Scripts"
        scripts_dir.mkdir()
        targets = scripts_dir / "BroforceModBuild.targets"
        targets.write_text("<Project></Project>")
        result = runner.invoke(app, [
            "create", "-t", "mod", "-n", "TestMod", "-a", "TestAuthor",
            "-o", "TestRepo", "-y", "--no-thunderstore",
        ])
        assert result.exit_code == 0
        assert targets.read_text() == "<Project></Project>"
        assert "differs" in result.output
        assert "bt update-build-files" in result.output
        assert "sync.py" not in result.output

    def test_duplicate_name_fails(self, create_env):
        runner.invoke(app, [
            "create", "-t", "mod", "-n", "TestMod", "-a", "TestAuthor",
            "-o", "TestRepo", "-y", "--no-thunderstore",
        ])
        result = runner.invoke(app, [
            "create", "-t", "mod", "-n", "TestMod", "-a", "TestAuthor",
            "-o", "TestRepo", "-y", "--no-thunderstore",
        ])
        assert result.exit_code == 1

    def test_duplicate_fails_before_creating_scripts_dir(self, create_env):
        # Pre-create the release folder to simulate a prior run
        (create_env["repo"] / "Releases" / "TestMod").mkdir(parents=True)
        assert not (create_env["repo"] / "Scripts").exists()
        result = runner.invoke(app, [
            "create", "-t", "mod", "-n", "TestMod", "-a", "TestAuthor",
            "-o", "TestRepo", "-y", "--no-thunderstore",
        ])
        assert result.exit_code == 1
        # Scripts dir must not have been created before the duplicate check failed
        assert not (create_env["repo"] / "Scripts").exists()

    def test_invalid_type_fails(self, create_env):
        result = runner.invoke(app, [
            "create", "-t", "invalid", "-n", "TestMod", "-a", "TestAuthor",
            "-o", "TestRepo", "-y", "--no-thunderstore",
        ])
        assert result.exit_code == 1

    def test_uses_defaults_namespace_as_author(self, create_env, tmp_path):
        config_dir = tmp_path / "config"
        (config_dir / "config.json").write_text(json.dumps({
            "repos": ["TestRepo"],
            "repos_parent": str(create_env["repos_parent"]),
            "defaults": {"namespace": "ConfigAuthor"},
        }))
        result = runner.invoke(app, [
            "create", "-t", "mod", "-n", "DefaultAuthorMod",
            "-o", "TestRepo", "-y", "--no-thunderstore",
        ])
        assert result.exit_code == 0
        info = create_env["repo"] / "DefaultAuthorMod" / "DefaultAuthorMod" / "_ModContent" / "Info.json"
        assert info.exists()
        assert "ConfigAuthor" in info.read_text()
        assert "AUTHOR_NAME" not in info.read_text()


class TestCreateWithRocketLib:
    def test_rocketlib_flag_adds_reference(self, create_env):
        runner.invoke(app, [
            "create", "-t", "mod", "-n", "RocketMod", "-a", "TestAuthor",
            "-o", "TestRepo", "-y", "--no-thunderstore", "--with-rocketlib",
        ])
        csproj = create_env["repo"] / "RocketMod" / "RocketMod" / "RocketMod.csproj"
        assert csproj.exists()
        content = csproj.read_text()
        assert "RocketLib" in content
        assert "$(RocketLibPath)" in content

    def test_no_rocketlib_by_default(self, create_env):
        runner.invoke(app, [
            "create", "-t", "mod", "-n", "PlainMod", "-a", "TestAuthor",
            "-o", "TestRepo", "-y", "--no-thunderstore",
        ])
        csproj = create_env["repo"] / "PlainMod" / "PlainMod" / "PlainMod.csproj"
        content = csproj.read_text()
        assert "RocketLib" not in content

    def test_rocketlib_flag_ignored_for_wardrobe(self, create_env):
        result = runner.invoke(app, [
            "create", "-t", "wardrobe", "-n", "TestWardrobe", "-a", "TestAuthor",
            "-o", "TestRepo", "-y", "--no-thunderstore", "--with-rocketlib",
        ])
        assert result.exit_code == 0
        # Wardrobes don't have code, so no csproj to check


class TestCreateBro:
    def test_creates_bro_project(self, create_env):
        result = runner.invoke(app, [
            "create", "-t", "bro", "-n", "TestBro", "-a", "TestAuthor",
            "-o", "TestRepo", "-y", "--no-thunderstore",
        ])
        assert result.exit_code == 0
        project_dir = create_env["repo"] / "TestBro"
        assert project_dir.is_dir()
        assert (project_dir / "TestBro" / "TestBro.csproj").exists()


def _create(*args):
    return runner.invoke(app, ["create", *args, "-a", "TestAuthor", "-o", "TestRepo", "-y", "--no-thunderstore"])


@pytest.mark.parametrize("project_type", ["bro", "json-bro"])
def test_bro_is_created_with_no_dependency_versions_and_no_bromaker_version(create_env, project_type):
    get_cache_file().unlink()
    result = _create("-t", project_type, "-n", "OfflineBro")
    assert result.exit_code == 0, result.output
    mod_files = list((create_env["repo"] / "OfflineBro").rglob("OfflineBro.mod.json"))
    assert len(mod_files) == 1
    assert "BroMakerVersion" not in json.loads(mod_files[0].read_text())
    assert not get_cache_file().exists()


# (path in the created repo, canonical path in Broforce-Templates)
SHARED_FILES = [
    ("Scripts/BroforceModBuild.targets", "Scripts/BroforceModBuild.targets"),
    ("Scripts/Makefile.common", "Scripts/Makefile.common"),
    ("Scripts/BroforceMods.DotSettings", "Scripts/BroforceMods.DotSettings"),
    ("LocalBroforcePath.example.props", "Scripts/LocalBroforcePath.example.props"),
    (".editorconfig", ".editorconfig"),
]


@pytest.fixture
def bundle_env(create_env, tmp_path, monkeypatch):
    """Templates read from a read-only bundle copy, as the Nix-installed bt does."""
    bundle = tmp_path / "bundle"
    real = create_env["templates_dir"]
    for d in ("Mod Template", "Bro Template", "Wardrobe Template", "JSON Bro Template", "ThunderstorePackage"):
        shutil.copytree(os.path.join(real, d), bundle / d, ignore=shutil.ignore_patterns("bin", "obj"))
    (bundle / "Scripts").mkdir()
    for _, canonical in SHARED_FILES:
        target = bundle / canonical
        shutil.copyfile(os.path.join(real, canonical), target)
        target.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    (bundle / "ThunderstorePackage" / "icon.png").chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(bundle))
    return {**create_env, "bundle": bundle}


class TestCreateSeedsBuildSystem:
    def test_new_repo_gets_every_shared_file_and_a_makefile(self, bundle_env):
        result = _create("-t", "mod", "-n", "TestMod")
        assert result.exit_code == 0
        repo = bundle_env["repo"]
        for rel, _ in SHARED_FILES:
            assert (repo / rel).is_file(), rel
        makefile = (repo / "Makefile").read_text()
        assert "PROJECT_NAME := TestRepo" in makefile
        assert "AUTO_DISCOVER := 1" in makefile
        assert "include Scripts/Makefile.common" in makefile
        assert f"Run bt doctor in {repo} to check that it is set up to build." in result.output
        assert "SYNCED_REPOS" not in result.output

    def test_a_templates_checkout_under_repos_parent_adds_no_consumer_list_line(self, bundle_env):
        (bundle_env["repos_parent"] / "Broforce-Templates").mkdir()
        result = _create("-t", "mod", "-n", "TestMod")
        assert result.exit_code == 0, result.output
        assert "SYNCED_REPOS" not in result.output
        assert "bt doctor" in result.output

    def test_copies_are_user_writable_from_a_read_only_bundle(self, bundle_env):
        _create("-t", "mod", "-n", "TestMod")
        result = runner.invoke(app, ["init-thunderstore", "TestMod", "-y", "-n", "TestAuthor", "-d", "d"])
        assert result.exit_code == 0, result.output
        for rel, _ in SHARED_FILES + [("Releases/TestMod/icon.png", None), ("LICENSE", None)]:
            assert (bundle_env["repo"] / rel).stat().st_mode & stat.S_IWUSR, rel

    def test_existing_makefile_and_files_are_kept(self, bundle_env):
        repo = bundle_env["repo"]
        (repo / "Makefile").write_text("custom\n")
        (repo / ".editorconfig").write_text("root = true\n")
        _create("-t", "mod", "-n", "TestMod")
        assert (repo / "Makefile").read_text() == "custom\n"
        assert (repo / ".editorconfig").read_text() == "root = true\n"

    def test_repo_with_targets_gets_nothing_else(self, bundle_env):
        scripts = bundle_env["repo"] / "Scripts"
        scripts.mkdir()
        shutil.copyfile(bundle_env["bundle"] / "Scripts" / "BroforceModBuild.targets", scripts / "BroforceModBuild.targets")
        result = _create("-t", "mod", "-n", "TestMod")
        assert "already up-to-date" in result.output
        assert not (scripts / "Makefile.common").exists()
        assert not (bundle_env["repo"] / "Makefile").exists()

    def test_prefers_the_canonical_checkout_over_the_bundle(self, bundle_env):
        live = bundle_env["repos_parent"] / "Broforce-Templates" / "Scripts"
        live.mkdir(parents=True)
        (live / "BroforceModBuild.targets").write_text("<Project>live</Project>")
        _create("-t", "mod", "-n", "TestMod")
        assert (bundle_env["repo"] / "Scripts" / "BroforceModBuild.targets").read_text() == "<Project>live</Project>"

    def test_copy_matching_the_canonical_checkout_is_up_to_date(self, bundle_env):
        live = bundle_env["repos_parent"] / "Broforce-Templates" / "Scripts"
        live.mkdir(parents=True)
        (live / "BroforceModBuild.targets").write_text("<Project>live</Project>")
        scripts = bundle_env["repo"] / "Scripts"
        scripts.mkdir()
        (scripts / "BroforceModBuild.targets").write_text("<Project>live</Project>")
        result = _create("-t", "mod", "-n", "TestMod")
        assert "already up-to-date" in result.output
        assert "differs" not in result.output

    def test_template_build_outputs_are_not_copied(self, bundle_env):
        mod_content = bundle_env["bundle"] / "Mod Template" / "Mod Template" / "_ModContent"
        (mod_content / "Mod Template.dll").write_bytes(b"stale")
        _create("-t", "mod", "-n", "TestMod")
        assert not list((bundle_env["repo"] / "TestMod").rglob("*.dll"))


SOURCE_REVISION = 5


def _with_revision(text, revision):
    """text with its Revision: comment set to revision, or without that line when revision is None."""
    if revision is None:
        return re.sub(r"^.*Revision: \d+.*\n", "", text, count=1, flags=re.M)
    return re.sub(r"Revision: \d+", f"Revision: {revision}", text, count=1)


@pytest.fixture
def synced_repo(bundle_env):
    """The bundle's shared files at SOURCE_REVISION, and TestRepo holding a matching copy of each."""
    repo, bundle = bundle_env["repo"], bundle_env["bundle"]
    for rel, canonical in SHARED_FILES:
        source = bundle / canonical
        source.chmod(stat.S_IRUSR | stat.S_IWUSR)
        source.write_text(_with_revision(source.read_text(), SOURCE_REVISION))
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, repo / rel)
    return bundle_env


def _write_copy(env, rel, revision, extra="consumer edit\n"):
    canonical = dict(SHARED_FILES)[rel]
    (env["repo"] / rel).write_text(_with_revision((env["bundle"] / canonical).read_text(), revision) + extra)


def _warnings(output):
    return [line for line in output.splitlines() if line.startswith("Warning:")]


def _fix_line(fix):
    return f"    {ARROW} {fix}"


class TestCreateDriftWarning:
    @pytest.mark.parametrize("rel", [rel for rel, _ in SHARED_FILES])
    @pytest.mark.parametrize("revision", [SOURCE_REVISION - 2, None], ids=["older", "revision-less"])
    def test_any_behind_shared_file_names_update_build_files(self, synced_repo, rel, revision):
        repo = synced_repo["repo"]
        _write_copy(synced_repo, rel, revision)
        before = (repo / rel).read_bytes()
        result = _create("-t", "mod", "-n", "TestMod")
        assert result.exit_code == 0, result.output
        own = f"revision {revision}" if revision else "no Revision: comment"
        source = synced_repo["bundle"] / dict(SHARED_FILES)[rel]
        assert _warnings(result.output) == [
            f"Warning: {repo / rel} differs and was left unchanged: {own}, behind {source} at revision {SOURCE_REVISION}"]
        assert _fix_line(f"bt update-build-files (run in {repo})") in result.output.splitlines()
        assert "sync.py" not in result.output
        assert "already up-to-date" not in result.output
        assert (repo / rel).read_bytes() == before

    def test_an_edited_copy_names_overwrite(self, synced_repo):
        repo = synced_repo["repo"]
        _write_copy(synced_repo, "Scripts/Makefile.common", SOURCE_REVISION)
        result = _create("-t", "mod", "-n", "TestMod")
        assert result.exit_code == 0, result.output
        assert _warnings(result.output) == [
            f"Warning: {repo / 'Scripts/Makefile.common'} differs and was left unchanged: revision {SOURCE_REVISION}, "
            f"as {synced_repo['bundle'] / 'Scripts/Makefile.common'} has, with other content"]
        assert _fix_line(f"bt update-build-files --overwrite (run in {repo})") in result.output.splitlines()

    def test_a_higher_revision_copy_than_the_bundle_names_reinstalling_bt(self, synced_repo):
        repo = synced_repo["repo"]
        _write_copy(synced_repo, ".editorconfig", SOURCE_REVISION + 2)
        result = _create("-t", "mod", "-n", "TestMod")
        assert result.exit_code == 0, result.output
        assert _warnings(result.output) == [
            f"Warning: {repo / '.editorconfig'} differs and was left unchanged: revision {SOURCE_REVISION + 2}, "
            f"above {synced_repo['bundle'] / '.editorconfig'} at revision {SOURCE_REVISION}"]
        assert _fix_line("reinstall bt") in result.output.splitlines()
        assert "bt update-build-files" not in result.output

    def test_a_higher_revision_copy_than_the_checkout_names_updating_it(self, synced_repo):
        checkout = synced_repo["repos_parent"] / "Broforce-Templates"
        for _, canonical in SHARED_FILES:
            (checkout / canonical).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(synced_repo["bundle"] / canonical, checkout / canonical)
        _write_copy(synced_repo, "LocalBroforcePath.example.props", SOURCE_REVISION + 1)
        result = _create("-t", "mod", "-n", "TestMod")
        assert result.exit_code == 0, result.output
        warnings = _warnings(result.output)
        assert len(warnings) == 1
        assert f"above {checkout / 'Scripts/LocalBroforcePath.example.props'} at revision" in warnings[0]
        assert _fix_line(f"update the Broforce-Templates checkout at {checkout}") in result.output.splitlines()

    def test_matching_copies_are_up_to_date(self, synced_repo):
        result = _create("-t", "mod", "-n", "TestMod")
        assert result.exit_code == 0, result.output
        assert _warnings(result.output) == []
        assert "Shared build files already up-to-date" in result.output

    def test_the_template_directory_as_output_repo_is_not_compared(self, create_env, monkeypatch):
        templates = create_env["repos_parent"] / "Broforce-Templates"
        shutil.copytree(os.path.join(create_env["templates_dir"], "Mod Template"), templates / "Mod Template",
                        ignore=shutil.ignore_patterns("bin", "obj"))
        (templates / "Scripts").mkdir()
        (templates / "Scripts" / "BroforceModBuild.targets").write_text("<Project/>")
        shutil.copyfile(os.path.join(create_env["templates_dir"], "LICENSE"), templates / "LICENSE")
        monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(templates))
        result = runner.invoke(app, ["create", "-t", "mod", "-n", "TestMod", "-a", "TestAuthor",
                                     "-o", "Broforce-Templates", "-y", "--no-thunderstore"])
        assert result.exit_code == 0, result.output
        assert _warnings(result.output) == []
        assert "already up-to-date" not in result.output
        assert not (templates / "Makefile").exists()


def _git_init(repo):
    subprocess.run(["git", "init", "-q", str(repo)], check=True)


def _add_targets(env):
    scripts = env["repo"] / "Scripts"
    scripts.mkdir()
    shutil.copyfile(env["bundle"] / "Scripts" / "BroforceModBuild.targets", scripts / "BroforceModBuild.targets")


def _check_ignore(repo):
    return subprocess.run(
        ["git", "check-ignore", "-q", "--no-index", "LocalBroforcePath.props"], cwd=repo,
    ).returncode == 0


class TestCreateIgnoresLocalProps:
    def test_new_repo_gets_a_gitignore_with_the_build_outputs(self, bundle_env):
        repo = bundle_env["repo"]
        _git_init(repo)
        result = _create("-t", "mod", "-n", "TestMod")
        assert result.exit_code == 0
        assert (repo / ".gitignore").read_text().splitlines() == [
            "LocalBroforcePath.props", "bin/", "obj/", "**/_ModContent/*.dll",
        ]
        assert _check_ignore(repo)
        assert "Created .gitignore" in result.output
        assert "Added LocalBroforcePath.props" not in result.output

    def test_new_repo_that_is_not_a_git_checkout_still_gets_the_gitignore(self, bundle_env):
        _create("-t", "bro", "-n", "TestBro")
        assert "LocalBroforcePath.props" in (bundle_env["repo"] / ".gitignore").read_text().splitlines()

    def test_existing_gitignore_without_the_line_gets_it_appended(self, bundle_env):
        repo = bundle_env["repo"]
        _git_init(repo)
        _add_targets(bundle_env)
        original = b"*.vs/\r\nbin/\nlast-line-without-newline"
        (repo / ".gitignore").write_bytes(original)
        result = _create("-t", "mod", "-n", "TestMod")
        data = (repo / ".gitignore").read_bytes()
        assert data.startswith(original)
        assert data[len(original):] == b"\nLocalBroforcePath.props\n"
        assert _check_ignore(repo)
        assert "Added LocalBroforcePath.props" in result.output

    def test_existing_repo_with_targets_gets_the_line_too(self, bundle_env):
        repo = bundle_env["repo"]
        _git_init(repo)
        scripts = repo / "Scripts"
        scripts.mkdir()
        shutil.copyfile(bundle_env["bundle"] / "Scripts" / "BroforceModBuild.targets", scripts / "BroforceModBuild.targets")
        (repo / ".gitignore").write_text("obj/\n")
        _create("-t", "mod", "-n", "TestMod")
        assert (repo / ".gitignore").read_text() == "obj/\nLocalBroforcePath.props\n"

    def test_repo_with_targets_and_no_gitignore_gets_one_with_only_the_line(self, bundle_env):
        repo = bundle_env["repo"]
        _git_init(repo)
        scripts = repo / "Scripts"
        scripts.mkdir()
        shutil.copyfile(bundle_env["bundle"] / "Scripts" / "BroforceModBuild.targets", scripts / "BroforceModBuild.targets")
        _create("-t", "mod", "-n", "TestMod")
        assert (repo / ".gitignore").read_text() == "LocalBroforcePath.props\n"

    def test_repo_already_ignoring_the_file_is_not_written(self, bundle_env):
        repo = bundle_env["repo"]
        _git_init(repo)
        _add_targets(bundle_env)
        original = "# local\n*.props\n"
        (repo / ".gitignore").write_text(original)
        result = _create("-t", "mod", "-n", "TestMod")
        assert (repo / ".gitignore").read_text() == original
        assert "Added LocalBroforcePath.props" not in result.output

    def test_ignore_only_under_a_subdirectory_still_appends_the_root_line(self, bundle_env):
        repo = bundle_env["repo"]
        _git_init(repo)
        _add_targets(bundle_env)
        original = "BroMakerLib/LocalBroforcePath.props\n"
        (repo / ".gitignore").write_text(original)
        result = _create("-t", "mod", "-n", "TestMod")
        assert (repo / ".gitignore").read_text() == original + "LocalBroforcePath.props\n"
        assert _check_ignore(repo)
        assert "Added LocalBroforcePath.props" in result.output

    def test_wardrobe_does_not_touch_the_gitignore(self, bundle_env):
        repo = bundle_env["repo"]
        _git_init(repo)
        _create("-t", "wardrobe", "-n", "TestWardrobe")
        assert not (repo / ".gitignore").exists()


class TestCreateNameRules:
    @pytest.mark.parametrize("name", [
        "Rambro's Mod", "R&D Mod", 'Quote"Mod', "Foo/Bar", "Foo\\Bar", "../Escaped", "..", "Mod.",
        "Cash$(X) Mod", "-Mod", "Tab\tMod",
    ])
    def test_rejects_unusable_names_before_writing(self, create_env, name):
        result = _create("-t", "mod", "-n", name)
        assert result.exit_code == 1
        assert "names may contain only" in result.output
        assert list(create_env["repo"].iterdir()) == []
        assert sorted(p.name for p in create_env["repos_parent"].iterdir()) == ["TestRepo"]

    def test_hyphen_and_leading_digit_give_valid_identifiers(self, create_env):
        result = _create("-t", "mod", "-n", "2Fast-Mod")
        assert result.exit_code == 0
        inner = create_env["repo"] / "2Fast-Mod" / "2Fast-Mod"
        assert "namespace _2Fast_Mod" in (inner / "Main.cs").read_text(encoding="utf-8-sig")
        assert "<RootNamespace>_2Fast_Mod</RootNamespace>" in (inner / "2Fast-Mod.csproj").read_text(encoding="utf-8-sig")
        info = json.loads((inner / "_ModContent" / "Info.json").read_text(encoding="utf-8-sig"))
        assert info["EntryMethod"] == "_2Fast_Mod.Main.Load"
        assert info["Id"] == "2Fast-Mod"

    def test_bro_class_name_drops_non_identifier_characters(self, create_env):
        result = _create("-t", "bro", "-n", "Bro-Man 2")
        assert result.exit_code == 0
        inner = create_env["repo"] / "Bro-Man 2" / "Bro-Man 2"
        assert (inner / "BroMan2.cs").exists()
        assert "public class BroMan2 : CustomHero" in (inner / "BroMan2.cs").read_text(encoding="utf-8-sig")
        assert '<Compile Include="BroMan2.cs"' in (inner / "Bro-Man 2.csproj").read_text(encoding="utf-8-sig")

    @pytest.mark.parametrize("name", ["my cool mod", "My-Cool-Mod", "MY COOL MOD"])
    def test_rejects_a_name_whose_make_target_is_taken(self, create_env, name):
        (create_env["repo"] / "My Cool Mod").mkdir()
        result = _create("-t", "mod", "-n", name)
        assert result.exit_code == 1
        assert "already has the make target 'my-cool-mod'" in result.output

    @pytest.mark.parametrize("name", ["Build", "clean", "Cleanup-Changed", "help", "Compat-Check", "compat check"])
    def test_rejects_makefile_common_target_names(self, create_env, name):
        result = _create("-t", "mod", "-n", name)
        assert result.exit_code == 1
        assert "is a Makefile.common target" in result.output

    def test_author_is_json_escaped(self, create_env):
        result = runner.invoke(app, [
            "create", "-t", "mod", "-n", "TestMod", "-a", 'Al "AJ" \\ N',
            "-o", "TestRepo", "-y", "--no-thunderstore",
        ])
        assert result.exit_code == 0
        info = create_env["repo"] / "TestMod" / "TestMod" / "_ModContent" / "Info.json"
        assert json.loads(info.read_text(encoding="utf-8-sig"))["Author"] == 'Al "AJ" \\ N'


class TestCreateIntoProjectsListRepo:
    @pytest.fixture
    def projects_repo(self, create_env):
        (create_env["repo"] / "Makefile").write_text(
            "PROJECT_NAME := TestRepo\n\nPROJECTS := \\\n  one=One/src/One.csproj\n\ninclude Scripts/Makefile.common\n"
        )
        return create_env

    def test_rejects_names_with_spaces(self, projects_repo):
        result = _create("-t", "mod", "-n", "New Thing")
        assert result.exit_code == 1
        assert "PROJECTS" in result.output
        assert not (projects_repo["repo"] / "New Thing").exists()

    def test_prints_the_projects_entry_to_add(self, projects_repo):
        result = _create("-t", "mod", "-n", "NewThing")
        assert result.exit_code == 0
        assert "newthing=NewThing/NewThing/NewThing.csproj" in result.output


class TestCreateGuids:
    TEMPLATE_GUIDS = {"52724136-162b-41e7-94f7-ea1e65b59a0c", "f637a9e4-6c18-40e6-834a-0a75c00103c5"}

    def _guids(self, project_dir, name):
        csproj = (project_dir / name / f"{name}.csproj").read_text(encoding="utf-8-sig")
        sln = (project_dir / f"{name}.sln").read_text(encoding="utf-8-sig")
        info = (project_dir / name / "Properties" / "AssemblyInfo.cs").read_text(encoding="utf-8-sig")
        project_guid = re.search(r"<ProjectGuid>\{(.*?)\}</ProjectGuid>", csproj).group(1)
        solution_guid = re.search(r"SolutionGuid = \{(.*?)\}", sln).group(1)
        return project_guid, solution_guid, sln, info

    @pytest.mark.parametrize("project_type", ["mod", "bro"])
    def test_each_project_gets_fresh_consistent_guids(self, create_env, project_type):
        _create("-t", project_type, "-n", "First")
        _create("-t", project_type, "-n", "Second")
        first = self._guids(create_env["repo"] / "First", "First")
        second = self._guids(create_env["repo"] / "Second", "Second")
        assert first[0] != second[0] and first[1] != second[1]
        for project_guid, solution_guid, sln, info in (first, second):
            assert project_guid.lower() not in self.TEMPLATE_GUIDS
            assert sln.count(project_guid) == 5
            assert re.search(rf'Guid\( ?"{project_guid.lower()}" ?\)', info)


class TestCreateFromWorktree:
    def test_creates_in_the_worktree_holding_cwd(self, create_env, monkeypatch):
        worktree = create_env["repo"] / ".worktrees" / "wt"
        (worktree / "Scripts").mkdir(parents=True)
        monkeypatch.chdir(worktree)
        result = runner.invoke(app, ["create", "-t", "mod", "-n", "WtMod", "-a", "A", "-y", "--no-thunderstore"])
        assert result.exit_code == 0
        assert (worktree / "WtMod" / "WtMod" / "WtMod.csproj").exists()
        assert (worktree / "Releases" / "WtMod" / "Changelog.md").exists()
        assert not (create_env["repo"] / "WtMod").exists()


class TestCreateMissingPrerequisites:
    def test_output_repo_path_outside_repos_parent_names_init_repo_with_that_path(self, create_env, tmp_path):
        missing = tmp_path / "elsewhere" / "NoRepo"
        result = runner.invoke(app, ["create", "-y", "-t", "mod", "-n", "X", "-a", "Y", "-o", str(missing)])
        entry = missing.as_posix()
        assert result.exit_code == 1
        assert f"Error: Output repository does not exist: {entry}" in result.output
        assert f"bt init-repo {shell_quoted(entry)}," in result.output
        assert "exists in:" not in result.output

    def test_output_repo_name_names_init_repo_under_repos_parent(self, create_env):
        result = runner.invoke(app, ["create", "-y", "-t", "mod", "-n", "X", "-a", "Y", "-o", "NoSuchRepo"])
        expected = os.path.join(create_env["repos_parent"], "NoSuchRepo")
        assert result.exit_code == 1
        assert f"Error: Output repository does not exist: {expected}" in result.output
        assert f"bt init-repo {shell_quoted(expected)}," in result.output
        assert "exists in:" not in result.output

    def test_templates_dir_lacking_the_template_names_the_checkout(self, create_env, tmp_path, monkeypatch):
        templates = tmp_path / "partial-templates"
        (templates / "Mod Template").mkdir(parents=True)
        monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(templates))
        result = runner.invoke(app, ["create", "-y", "-t", "wardrobe", "-n", "X", "-a", "Y", "-o", "TestRepo"])
        assert result.exit_code == 1
        assert "Error: Template directory not found:" in result.output
        assert f"Update the Broforce-Templates checkout at {templates}, or reinstall bt." in result.output
        assert "in your repository" not in result.output


NO_INFO = object()
NO_VERSION = object()


@pytest.fixture
def game_env(create_env, tmp_path, monkeypatch):
    """TestRepo's LocalBroforcePath.props naming a game folder with no libraries yet; returns an installer of
    <game>/Mods/<folder>/<name>.dll with an Info.json beside it giving version (none when version is NO_INFO, one
    without a Version when NO_VERSION), which returns the DLL's path."""
    for key in list(os.environ):
        if key.lower() in ("broforcepath", "bromakerlibpath", "rocketlibpath"):
            monkeypatch.delenv(key)
    game = tmp_path / "game"
    (game / "Mods").mkdir(parents=True)
    (create_env["repo"] / "LocalBroforcePath.props").write_text(
        f"<Project><PropertyGroup><BroforcePath>{game}</BroforcePath></PropertyGroup></Project>")

    def install(name, version):
        lib_dir = game / "Mods" / {"BroMakerLib": "BroMaker", "RocketLib": "RocketLib"}[name]
        lib_dir.mkdir(parents=True, exist_ok=True)
        (lib_dir / f"{name}.dll").write_bytes(b"")
        if version is not NO_INFO:
            info = {"Id": name} if version is NO_VERSION else {"Id": name, "Version": version}
            (lib_dir / "Info.json").write_text(json.dumps(info))
        return lib_dir / f"{name}.dll"

    return install


def _create_with_libraries(install, args, libraries):
    dlls = {name: install(name, version) for name, version in libraries.items()}
    result = _create(*args)
    assert result.exit_code == 0, result.output
    return result, result.output.split("Next steps:")[1], dlls


def _library_warnings(output, library):
    return [line for line in _warnings(output) if library in line]


class TestCreateLibraryMinimum:
    @pytest.mark.parametrize("args,libraries,library,version,minimum,kind,package", [
        (["-t", "bro", "-n", "OldBro"], {"BroMakerLib": "2.6.2", "RocketLib": "2.4.3"},
         "BroMakerLib", "2.6.2", "2.7.0", "bro", "BroMaker-BroMaker"),
        (["-t", "mod", "-r", "-n", "OldMod"], {"RocketLib": "2.4.2"},
         "RocketLib", "2.4.2", "2.4.3", "mod", "RocketLib-RocketLib"),
        (["-t", "bro", "-r", "-n", "OldRocketBro"], {"BroMakerLib": "2.7.0", "RocketLib": "2.4.2"},
         "RocketLib", "2.4.2", "2.4.3", "bro", "RocketLib-RocketLib"),
    ], ids=["bro-bromakerlib", "mod-rocketlib", "bro-rocketlib"])
    def test_a_library_below_the_templates_minimum_warns_and_names_its_install(
            self, game_env, args, libraries, library, version, minimum, kind, package):
        result, steps, dlls = _create_with_libraries(game_env, args, libraries)

        warnings = _library_warnings(result.output, library)
        assert len(warnings) == 1, result.output
        for fragment in (version, str(dlls[library]), minimum):
            assert fragment in warnings[0]
        assert (f"Install {library} {minimum} or later, which the {kind} builds against: bt install {package}"
                in steps)
        other = ({"BroMakerLib", "RocketLib"} - {library}).pop()
        assert _library_warnings(result.output, other) == []
        assert other not in steps

    # 2.10.0 is above 2.7.0 by version order though below it as text
    @pytest.mark.parametrize("args,libraries,library,package", [
        (["-t", "bro", "-n", "Bro270"], {"BroMakerLib": "2.7.0"}, "BroMakerLib", "BroMaker-BroMaker"),
        (["-t", "bro", "-n", "Bro271"], {"BroMakerLib": "2.7.1"}, "BroMakerLib", "BroMaker-BroMaker"),
        (["-t", "bro", "-n", "Bro2100"], {"BroMakerLib": "2.10.0"}, "BroMakerLib", "BroMaker-BroMaker"),
        (["-t", "mod", "-r", "-n", "Mod243"], {"RocketLib": "2.4.3"}, "RocketLib", "RocketLib-RocketLib"),
        (["-t", "bro", "-r", "-n", "RocketBro243"], {"BroMakerLib": "2.7.0", "RocketLib": "2.4.3"}, "RocketLib",
         "RocketLib-RocketLib"),
    ], ids=["bro-2.7.0", "bro-2.7.1", "bro-2.10.0", "mod-rocketlib-2.4.3", "bro-rocketlib-2.4.3"])
    def test_a_library_at_or_above_the_minimum_gets_no_warning_or_install_step(
            self, game_env, args, libraries, library, package):
        result, steps, _ = _create_with_libraries(game_env, args, libraries)

        assert _library_warnings(result.output, library) == []
        assert f"bt install {package}" not in steps

    @pytest.mark.parametrize("args,libraries,library,minimum,kind,package", [
        (["-t", "bro", "-n", "NoLibBro"], {}, "BroMakerLib", "2.7.0", "bro", "BroMaker-BroMaker"),
        (["-t", "bro", "-n", "NoInfoBro"], {"BroMakerLib": NO_INFO}, "BroMakerLib", "2.7.0", "bro",
         "BroMaker-BroMaker"),
        (["-t", "bro", "-n", "NoVersionBro"], {"BroMakerLib": NO_VERSION}, "BroMakerLib", "2.7.0", "bro",
         "BroMaker-BroMaker"),
        (["-t", "mod", "-r", "-n", "NoLibMod"], {}, "RocketLib", "2.4.3", "mod", "RocketLib-RocketLib"),
        (["-t", "bro", "-r", "-n", "NoRocketBro"], {"BroMakerLib": "2.7.0"}, "RocketLib", "2.4.3", "bro",
         "RocketLib-RocketLib"),
    ], ids=["bro-no-bromakerlib", "bro-no-info-json", "bro-no-version", "mod-no-rocketlib", "bro-no-rocketlib"])
    def test_a_library_with_no_dll_or_version_names_its_install_without_a_warning(
            self, game_env, args, libraries, library, minimum, kind, package):
        result, steps, _ = _create_with_libraries(game_env, args, libraries)

        assert f"Install {library} {minimum} or later, which the {kind} builds against: bt install {package}" in steps
        assert _library_warnings(result.output, library) == []

    def test_a_library_disabled_in_r2modman_names_enabling_it(self, create_env, tmp_path):
        umm = tmp_path / "r2" / "profiles" / "Work" / "UMM"
        (umm / "Mods" / "BroMaker-BroMaker" / "BroMakerLib").mkdir(parents=True)
        (umm / "Mods" / "BroMaker-BroMaker" / "BroMakerLib" / "BroMakerLib.dll.old").write_bytes(b"")
        (umm.parent / "mods.yml").write_text("- name: BroMaker-BroMaker\n  enabled: false\n")
        (create_env["repo"] / "LocalBroforcePath.props").write_text(
            f"<Project><PropertyGroup><BroforcePath>{umm}</BroforcePath></PropertyGroup></Project>")
        result = _create("-t", "bro", "-n", "OffBro")
        assert result.exit_code == 0, result.output
        steps = result.output.split("Next steps:")[1]
        assert ("Enable BroMaker-BroMaker in r2modman's Work profile: the bro builds against BroMakerLib 2.7.0 or "
                "later") in steps
        assert "bt install BroMaker-BroMaker" not in steps

    @pytest.mark.skipif(WINDOWS, reason="WSL runs Linux Python")
    @pytest.mark.parametrize("version", ["2.6.2", "2.7.0"], ids=["below-minimum", "at-minimum"])
    @pytest.mark.parametrize("prop,value", [
        ("BroforcePath", "C:/Games/UMM"),
        ("BroMakerLibPath", "C:\\Games\\UMM\\Mods\\BroMaker-BroMaker\\BroMakerLib\\BroMakerLib.dll"),
    ], ids=["broforce-path", "bromakerlib-path"])
    def test_a_drive_form_path_on_wsl_is_read_through_the_mount(self, game_env, tmp_path, monkeypatch, create_env,
                                                                 prop, value, version):
        (tmp_path / "proc_version").write_text("Linux version 5.15.167.4-microsoft-standard-WSL2\n")
        monkeypatch.setattr("broforce_tools.paths.PROC_VERSION", str(tmp_path / "proc_version"))
        monkeypatch.setattr("broforce_tools.project.WSL_MOUNT", str(tmp_path / "mnt"))
        lib_dir = tmp_path / "mnt" / "c" / "Games" / "UMM" / "Mods" / "BroMaker-BroMaker" / "BroMakerLib"
        lib_dir.mkdir(parents=True)
        (lib_dir / "BroMakerLib.dll").write_bytes(b"")
        (lib_dir / "Info.json").write_text(json.dumps({"Id": "BroMakerLib", "Version": version}))
        (create_env["repo"] / "LocalBroforcePath.props").write_text(
            f"<Project><PropertyGroup><{prop}>{value}</{prop}></PropertyGroup></Project>")

        result = _create("-t", "bro", "-n", "WslBro")

        assert result.exit_code == 0, result.output
        steps = result.output.split("Next steps:")[1]
        warnings = _library_warnings(result.output, "BroMakerLib")
        if version == "2.6.2":
            assert len(warnings) == 1 and f"2.6.2 at {lib_dir / 'BroMakerLib.dll'}" in warnings[0], result.output
            assert "Install BroMakerLib 2.7.0 or later, which the bro builds against: bt install BroMaker-BroMaker" in steps
        else:
            assert warnings == []
            assert "bt install BroMaker-BroMaker" not in steps

    @pytest.mark.parametrize("libraries", [{"RocketLib": "2.4.2"}, {}], ids=["below-minimum", "absent"])
    def test_a_mod_without_rocketlib_ignores_rocketlib(self, game_env, libraries):
        result, steps, _ = _create_with_libraries(game_env, ["-t", "mod", "-n", "PlainMod"], libraries)

        assert _library_warnings(result.output, "RocketLib") == []
        assert "RocketLib" not in steps

    def test_a_json_bro_keeps_its_install_step_and_gets_no_minimum_warning(self, game_env):
        result, steps, _ = _create_with_libraries(game_env, ["-t", "json-bro", "-n", "JsonBro"],
                                                  {"BroMakerLib": "2.6.2"})

        assert "There is nothing to build. Install BroMakerLib, which loads the bro: bt install BroMaker-BroMaker" in steps
        assert _library_warnings(result.output, "BroMakerLib") == []
