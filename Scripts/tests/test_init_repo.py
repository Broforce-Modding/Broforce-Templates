"""bt init-repo, and create seeding a repo new to the build system through the same path."""
import json
import os
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from broforce_tools import sync
from broforce_tools.cli import app
from broforce_tools.templates import resolve_build_props
from conftest import run_bt

runner = CliRunner()

TEMPLATES = Path(__file__).parent.parent.parent
NS = {"m": "http://schemas.microsoft.com/developer/msbuild/2003"}
SEEDED = [f.consumer for f in sync.SYNCED_FILES] + ["Makefile", ".gitignore"]
BRO0003_FIX = "Clone BroforceMods beside this repo, or set LibPath in LocalBroforcePath.props"


@pytest.fixture
def env(tmp_path, monkeypatch, isolated_home):
    """An empty repos folder, an empty bt config with no repos_parent, and the real templates."""
    repos = tmp_path / "repos"
    repos.mkdir()
    config = tmp_path / "config"
    config.mkdir()
    monkeypatch.setenv("BROFORCE_CONFIG_DIR", str(config))
    monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(TEMPLATES))
    monkeypatch.delenv("BROFORCE_REPOS_PARENT", raising=False)
    monkeypatch.setenv("NO_COLOR", "1")
    return SimpleNamespace(tmp=tmp_path, repos=repos, config=config, home=isolated_home, repo=repos / "NewRepo")


def make_profile(config_home: Path) -> Path:
    umm = config_home / "r2modmanPlus-local" / "Broforce" / "profiles" / "Default" / "UMM"
    umm.mkdir(parents=True)
    return umm


def props_value(repo: Path, name: str):
    root = ET.parse(repo / "LocalBroforcePath.props").getroot()
    element = root.find(f"m:PropertyGroup/m:{name}", NS)
    return None if element is None else element.text


def user_config(env) -> dict:
    return json.loads((env.config / "config.json").read_text())


def init_repo(*args):
    return runner.invoke(app, ["init-repo", *args])


@pytest.fixture(params=["unset", "set"])
def xdg(request, env, monkeypatch):
    """XDG_CONFIG_HOME unset or set; returns the folder r2modman's root sits under."""
    if request.param == "unset":
        return env.home / ".config"
    xdg_home = env.tmp / "xdg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg_home))
    return xdg_home


class TestFiles:
    def test_game_path_writes_every_file_into_a_new_folder(self, env, xdg):
        game = env.tmp / "game" / "UMM"
        result = init_repo(str(env.repo), "--game-path", f"{game}/")
        assert result.exit_code == 0, result.output
        for rel in SEEDED + ["LocalBroforcePath.props"]:
            assert (env.repo / rel).is_file(), rel
        assert props_value(env.repo, "BroforcePath") == game.as_posix()
        assert "Wrote:" in result.output

    def test_the_default_profile_is_found(self, env, xdg):
        umm = make_profile(xdg)
        result = init_repo(str(env.repo))
        assert result.exit_code == 0, result.output
        for rel in SEEDED + ["LocalBroforcePath.props"]:
            assert (env.repo / rel).is_file(), rel
        assert props_value(env.repo, "BroforcePath") == umm.as_posix()

    def test_game_path_wins_over_the_default_profile(self, env):
        make_profile(env.home / ".config")
        game = env.tmp / "game"
        init_repo(str(env.repo), "--game-path", str(game))
        assert props_value(env.repo, "BroforcePath") == game.as_posix()

    def test_the_current_folder_is_the_default(self, env, monkeypatch):
        env.repo.mkdir()
        monkeypatch.chdir(env.repo)
        result = init_repo("--game-path", str(env.tmp / "game"))
        assert result.exit_code == 0, result.output
        assert (env.repo / "LocalBroforcePath.props").is_file()
        assert (env.repo / "Scripts" / "BroforceModBuild.targets").is_file()

    def test_the_props_parse_as_the_build_reads_them(self, env):
        game = env.tmp / "game"
        (env.repos / "BroforceMods" / "libs").mkdir(parents=True)
        init_repo(str(env.repo), "--game-path", str(game))
        props = resolve_build_props(str(env.repo / "Scripts"))
        assert props.is_set_by_props("BroforcePath") and props.is_set_by_props("LibPath")
        assert props.get("BroforcePath") == game.as_posix()
        assert os.path.samefile(props.get("LibPath"), env.repos / "BroforceMods" / "libs")


class TestFromTheExample:
    def test_the_props_are_the_example_without_its_revision_line(self, env):
        result = init_repo(str(env.repo), "--game-path", str(env.tmp / "game"))
        assert result.exit_code == 0, result.output
        text = (env.repo / "LocalBroforcePath.props").read_text()
        assert "Revision:" not in text
        assert "<!-- <CloseBroforceOnBuild>true</CloseBroforceOnBuild> -->" in text
        assert props_value(env.repo, "BroforcePath") == (env.tmp / "game").as_posix()

    def test_a_templates_checkout_under_repos_parent_is_the_example_source(self, env):
        scripts = env.repos / "Broforce-Templates" / "Scripts"
        scripts.mkdir(parents=True)
        (scripts / "LocalBroforcePath.example.props").write_text(
            '<?xml version="1.0" encoding="utf-8"?>\n<!-- Revision: 9 -->\n'
            '<Project xmlns="http://schemas.microsoft.com/developer/msbuild/2003">\n  <!-- checkout copy -->\n'
            '  <PropertyGroup>\n    <BroforcePath>C:/x</BroforcePath>\n  </PropertyGroup>\n</Project>\n')
        (env.repos / "BroforceMods" / "libs").mkdir(parents=True)
        result = init_repo(str(env.repo), "--game-path", str(env.tmp / "game"))
        assert result.exit_code == 0, result.output
        text = (env.repo / "LocalBroforcePath.props").read_text()
        assert "<!-- checkout copy -->" in text and "Revision:" not in text
        assert props_value(env.repo, "BroforcePath") == (env.tmp / "game").as_posix()
        assert props_value(env.repo, "LibPath") == "$(MSBuildThisFileDirectory)../BroforceMods/libs"

    def test_an_example_without_a_broforcepath_line_writes_nothing(self, env):
        scripts = env.repos / "Broforce-Templates" / "Scripts"
        scripts.mkdir(parents=True)
        (scripts / "LocalBroforcePath.example.props").write_text("<Project><PropertyGroup/></Project>\n")
        result = init_repo(str(env.repo), "--game-path", str(env.tmp / "game"))
        assert result.exit_code == 1
        assert "has no <BroforcePath> line" in result.output
        assert not env.repo.exists()


class TestLibPath:
    @pytest.mark.parametrize("clones, expected", [
        (["BroforceMods"], "BroforceMods"),
        (["Broforce-Templates"], "Broforce-Templates"),
        (["Broforce-Templates", "BroforceMods"], "BroforceMods"),
    ])
    def test_a_clone_beside_the_repo_sets_libpath(self, env, clones, expected):
        for clone in clones:
            (env.repos / clone / "libs").mkdir(parents=True)
        result = init_repo(str(env.repo), "--game-path", str(env.tmp / "game"))
        assert props_value(env.repo, "LibPath") == f"$(MSBuildThisFileDirectory)../{expected}/libs"
        assert BRO0003_FIX not in result.output

    def test_a_clone_without_libs_does_not_count(self, env):
        (env.repos / "BroforceMods").mkdir()
        result = init_repo(str(env.repo), "--game-path", str(env.tmp / "game"))
        assert props_value(env.repo, "LibPath") is None
        assert BRO0003_FIX in result.output

    def test_libpath_set_by_a_global_props_prints_no_fix(self, env):
        libs = env.tmp / "elsewhere" / "libs"
        libs.mkdir(parents=True)
        (env.repos / "BroforceGlobal.props").write_text(
            f"<Project><PropertyGroup><LibPath>{libs.as_posix()}</LibPath></PropertyGroup></Project>\n")
        result = init_repo(str(env.repo), "--game-path", str(env.tmp / "game"))
        assert result.exit_code == 0, result.output
        assert props_value(env.repo, "LibPath") is None
        assert "BRO0003" not in result.output

    def test_no_clone_prints_the_bro0003_fix(self, env):
        result = init_repo(str(env.repo), "--game-path", str(env.tmp / "game"))
        assert result.exit_code == 0, result.output
        assert props_value(env.repo, "LibPath") is None
        assert "BRO0003" in result.output
        assert BRO0003_FIX in result.output


class TestExistingFiles:
    def test_existing_files_are_left_as_they_were(self, env):
        env.repo.mkdir()
        originals = {
            "Makefile": "custom make\n",
            ".editorconfig": "root = true\n",
            "LocalBroforcePath.props": "<Project>mine</Project>\n",
            "Scripts/BroforceModBuild.targets": "<Project>old</Project>\n",
        }
        for rel, text in originals.items():
            (env.repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (env.repo / rel).write_text(text)
        result = init_repo(str(env.repo), "--game-path", str(env.tmp / "game"))
        assert result.exit_code == 0, result.output
        for rel, text in originals.items():
            assert (env.repo / rel).read_text() == text, rel
        left = next(line for line in result.output.splitlines() if "Left as they were:" in line)
        for rel in originals:
            assert rel in left, rel
        assert (env.repo / "Scripts" / "Makefile.common").is_file()

    def test_existing_props_need_no_game_path_and_no_terminal(self, env):
        env.repo.mkdir()
        (env.repo / "LocalBroforcePath.props").write_text("<Project/>\n")
        result = run_bt(["init-repo", str(env.repo)], env.tmp)
        assert result.returncode == 0, result.stdout
        assert (env.repo / "LocalBroforcePath.props").read_text() == "<Project/>\n"
        assert (env.repo / "Makefile").is_file()

    def test_gitignore_gains_only_the_missing_lines(self, env):
        env.repo.mkdir()
        (env.repo / ".gitignore").write_bytes(b"bin/\r\n# mine\nobj/")
        result = init_repo(str(env.repo), "--game-path", str(env.tmp / "game"))
        assert result.exit_code == 0, result.output
        assert (env.repo / ".gitignore").read_bytes() == (
            b"bin/\r\n# mine\nobj/\nLocalBroforcePath.props\n**/_ModContent/*.dll\n")

    def test_complete_gitignore_is_left_as_it_was(self, env):
        env.repo.mkdir()
        text = "**/_ModContent/*.dll\nobj/\nbin/\nLocalBroforcePath.props\n"
        (env.repo / ".gitignore").write_text(text)
        result = init_repo(str(env.repo), "--game-path", str(env.tmp / "game"))
        assert (env.repo / ".gitignore").read_text() == text
        assert ".gitignore" in next(line for line in result.output.splitlines() if "Left as they were:" in line)


class TestConsumerListReminder:
    @pytest.fixture
    def checkout(self, env):
        checkout = env.repos / "Broforce-Templates"
        checkout.mkdir()
        return checkout

    def test_a_new_repo_is_named_for_the_consumer_list(self, env, checkout):
        result = init_repo(str(env.repo), "--game-path", str(env.tmp / "game"))
        assert result.exit_code == 0, result.output
        consumers = checkout / "Scripts" / "src" / "broforce_tools" / "sync.py"
        assert f"Add NewRepo to SYNCED_REPOS in {consumers}" in result.output
        assert f"Run bt doctor in {env.repo} to check that it is set up to build." in result.output

    def test_a_repo_that_already_has_the_targets_is_not(self, env, checkout):
        (env.repo / "Scripts").mkdir(parents=True)
        (env.repo / "Scripts" / "BroforceModBuild.targets").write_text("<Project>old</Project>\n")
        result = init_repo(str(env.repo), "--game-path", str(env.tmp / "game"))
        assert result.exit_code == 0, result.output
        assert "SYNCED_REPOS" not in result.output
        assert "bt doctor" in result.output

    def test_a_repo_already_in_the_consumer_list_is_not(self, env, checkout):
        repo = env.repos / sync.SYNCED_REPOS[0]
        result = init_repo(str(repo), "--game-path", str(env.tmp / "game"))
        assert result.exit_code == 0, result.output
        assert (repo / "Scripts" / "BroforceModBuild.targets").is_file()
        assert "SYNCED_REPOS" not in result.output


class TestConfig:
    def test_unset_repos_parent_is_set_and_the_repo_registered_by_name(self, env):
        result = init_repo(str(env.repo), "--game-path", str(env.tmp / "game"))
        assert result.exit_code == 0, result.output
        config = user_config(env)
        assert config["repos_parent"] == str(env.repos)
        assert config["repos"] == ["NewRepo"]

    def test_a_repo_outside_repos_parent_is_registered_by_path(self, env):
        (env.config / "config.json").write_text(json.dumps({"repos_parent": str(env.repos), "repos": []}))
        elsewhere = env.tmp / "elsewhere" / "Other"
        result = init_repo(str(elsewhere), "--game-path", str(env.tmp / "game"))
        assert result.exit_code == 0, result.output
        config = user_config(env)
        assert config["repos_parent"] == str(env.repos)
        assert config["repos"] == [elsewhere.as_posix()]

    def test_a_registered_repo_is_not_added_twice(self, env):
        (env.config / "config.json").write_text(json.dumps({"repos_parent": str(env.repos), "repos": ["NewRepo"]}))
        result = init_repo(str(env.repo), "--game-path", str(env.tmp / "game"))
        assert result.exit_code == 0, result.output
        assert user_config(env)["repos"] == ["NewRepo"]

    def test_nix_managed_repos_warns_and_still_writes_the_files(self, env):
        (env.config / "config.nix.json").write_text(json.dumps({"repos": ["Other"]}))
        result = init_repo(str(env.repo), "--game-path", str(env.tmp / "game"))
        assert result.exit_code == 0, result.output
        assert "Warning: 'repos' is managed by NixOS option programs.broforce-tools.repos" in result.output
        for rel in SEEDED + ["LocalBroforcePath.props"]:
            assert (env.repo / rel).is_file(), rel
        config = user_config(env)
        assert config["repos_parent"] == str(env.repos)
        assert "repos" not in config


class TestNoTerminal:
    def test_no_profile_and_no_game_path_names_install_and_the_flag(self, env):
        result = run_bt(["init-repo", str(env.repo)], env.tmp)
        assert result.returncode == 1
        assert "Error:" in result.stdout
        assert "bt install UMM-UMM" in result.stdout
        assert "--game-path" in result.stdout
        assert not env.repo.exists()
        assert not (env.config / "config.json").exists()


@pytest.fixture
def create_world(env):
    """TestRepo under a configured repos_parent, with no build files."""
    repo = env.repos / "TestRepo"
    repo.mkdir()
    (env.config / "config.json").write_text(json.dumps({"repos_parent": str(env.repos), "repos": []}))
    return SimpleNamespace(**{**vars(env), "repo": repo})


def create(*args):
    return runner.invoke(app, ["create", "-t", "mod", "-n", "TestMod", "-a", "A", "-o", "TestRepo", "-y",
                               "--no-thunderstore", *args])


class TestCreate:
    def test_game_path_writes_the_props(self, create_world):
        game = create_world.tmp / "game"
        result = create("--game-path", str(game))
        assert result.exit_code == 0, result.output
        assert props_value(create_world.repo, "BroforcePath") == game.as_posix()
        assert "bt init-repo" not in result.output

    def test_a_found_profile_writes_the_props(self, create_world):
        umm = make_profile(create_world.home / ".config")
        result = create()
        assert result.exit_code == 0, result.output
        assert props_value(create_world.repo, "BroforcePath") == umm.as_posix()

    def test_neither_skips_the_props_registers_nothing_and_names_init_repo(self, create_world):
        result = create()
        assert result.exit_code == 0, result.output
        assert not (create_world.repo / "LocalBroforcePath.props").exists()
        for rel in SEEDED:
            assert (create_world.repo / rel).is_file(), rel
        assert user_config(create_world) == {"repos_parent": str(create_world.repos), "repos": []}
        assert f'bt init-repo "{create_world.repo}"' in result.output.split("Next steps:")[1]

    def test_neither_never_prompts_without_a_terminal(self, create_world):
        result = run_bt(["create", "-t", "mod", "-n", "PipeMod", "-a", "A", "-o", "TestRepo", "--no-thunderstore",
                         "-r"], create_world.tmp)
        assert result.returncode == 0, result.stdout
        assert not (create_world.repo / "LocalBroforcePath.props").exists()

    def test_create_does_not_set_repos_parent(self, create_world, monkeypatch):
        (create_world.config / "config.json").write_text(json.dumps({"repos": []}))
        monkeypatch.setenv("BROFORCE_REPOS_PARENT", str(create_world.repos))
        result = create("--game-path", str(create_world.tmp / "game"))
        assert result.exit_code == 0, result.output
        assert user_config(create_world) == {"repos": []}

    @pytest.mark.parametrize("with_props", [False, True])
    def test_game_path_into_a_repo_with_targets_is_noted_as_unused(self, create_world, with_props):
        (create_world.repo / "Scripts").mkdir()
        (create_world.repo / "Scripts" / "BroforceModBuild.targets").write_text("<Project/>")
        if with_props:
            (create_world.repo / "LocalBroforcePath.props").write_text("<Project/>")
        result = create("--game-path", str(create_world.tmp / "game"))
        assert result.exit_code == 0, result.output
        assert "--game-path applies only to a repo new to the build system" in result.output
        assert ("bt init-repo" in result.output) is not with_props
        assert (create_world.repo / "LocalBroforcePath.props").exists() is with_props
