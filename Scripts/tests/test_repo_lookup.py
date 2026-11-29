"""Repos outside repos_parent, the repos_parent fallback, and the messages that name the next step."""
import json
import os
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from broforce_tools.cli import app
from broforce_tools.config import load_config
from broforce_tools import paths
from broforce_tools.paths import get_repos_parent
from broforce_tools.project import detect_current_repo, find_project_by_name
from conftest import fake_platform, make_mod, shell_quoted

runner = CliRunner()


@pytest.fixture
def outside_repo(bt_env, tmp_path):
    repo = tmp_path / "elsewhere" / "Outside"
    make_mod(repo, "FarMod")
    return repo


class TestAbsoluteRepos:
    def test_add_repo_stores_the_absolute_path_of_a_repo_outside_repos_parent(self, outside_repo):
        result = runner.invoke(app, ["config", "add-repo", str(outside_repo)])
        assert result.exit_code == 0, result.output
        assert str(outside_repo).replace("\\", "/") in load_config()["repos"]

    def test_add_repo_stores_a_name_for_a_repo_under_repos_parent(self, bt_env):
        other = bt_env.parent / "Sibling"
        other.mkdir()
        result = runner.invoke(app, ["config", "add-repo", str(other)])
        assert result.exit_code == 0, result.output
        assert load_config()["repos"] == ["TestRepo", "Sibling"]

    def test_absolute_repo_is_detected_and_searched(self, outside_repo, monkeypatch):
        runner.invoke(app, ["config", "add-repo", str(outside_repo)])
        monkeypatch.chdir(outside_repo / "FarMod")
        repos_parent = str(outside_repo.parent.parent / "repos")
        entry = str(outside_repo).replace("\\", "/")
        assert detect_current_repo(repos_parent) == entry
        project = find_project_by_name(repos_parent, "FarMod")
        assert project.project_dir == os.path.join(entry, "FarMod")

    def test_create_into_an_unregistered_repo_path_prints_the_add_repo_step(self, bt_env, tmp_path):
        target = tmp_path / "elsewhere" / "NewRepo"
        target.mkdir(parents=True)
        result = runner.invoke(app, ["create", "-t", "wardrobe", "-n", "Outfit", "-a", "A", "-o", str(target), "-y"])
        assert result.exit_code == 0, result.output
        assert (target / "Outfit").is_dir()
        assert f"bt config add-repo {shell_quoted(target)}" in result.output


class TestUnregisteredCheckout:
    @pytest.fixture
    def registered_and_clone(self, bt_env, tmp_path, monkeypatch):
        monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
        make_mod(bt_env, "FarMod")
        clone = tmp_path / "elsewhere" / "Clone"
        make_mod(clone, "FarMod")
        return bt_env, clone

    def test_a_named_project_is_found_in_the_clone_bt_runs_from_first(self, registered_and_clone, monkeypatch):
        registered, clone = registered_and_clone
        subprocess.run(["git", "init", "-q", str(clone)], check=True)
        monkeypatch.chdir(clone / "FarMod" / "_ModContent")
        project = find_project_by_name(str(registered.parent), "FarMod")
        assert os.path.normcase(project.project_dir) == os.path.normcase(str(clone / "FarMod"))
        result = runner.invoke(app, ["package", "NoSuchMod", "-y"])
        assert f"Searched: {str(clone).replace(os.sep, '/')}, TestRepo" in result.output

    def test_outside_any_checkout_the_registered_repos_are_searched(self, registered_and_clone, monkeypatch):
        registered, clone = registered_and_clone
        monkeypatch.chdir(clone / "FarMod")
        project = find_project_by_name(str(registered.parent), "FarMod")
        assert project.project_dir == str(registered / "FarMod")
        result = runner.invoke(app, ["package", "NoSuchMod", "-y"])
        assert "Searched: TestRepo\n" in result.output


class TestReposParentFallback:
    @pytest.fixture
    def no_repos_parent(self, isolated_config, monkeypatch):
        monkeypatch.delenv("BROFORCE_REPOS_PARENT", raising=False)

    def _templates(self, path: Path, checkout: bool) -> Path:
        (path / "Mod Template").mkdir(parents=True)
        if checkout:
            (path / ".git").mkdir()
        return path

    def test_bundle_that_is_not_a_checkout_is_not_used(self, tmp_path, monkeypatch, no_repos_parent):
        monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(self._templates(tmp_path / "site" / "templates", False)))
        with pytest.raises(paths.TemplatesDirNotFound, match="bt config set repos_parent"):
            get_repos_parent()

    def test_checkout_gives_its_parent(self, tmp_path, monkeypatch, no_repos_parent):
        monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(self._templates(tmp_path / "Broforce-Templates", True)))
        assert get_repos_parent() == tmp_path

    def test_worktree_of_a_checkout_gives_the_main_checkout_parent(self, tmp_path, monkeypatch, no_repos_parent):
        worktree = self._templates(tmp_path / "Broforce-Templates" / ".worktrees" / "wt", True)
        monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(worktree))
        assert get_repos_parent() == tmp_path

    def test_command_exits_one_naming_config_set(self, tmp_path, monkeypatch, no_repos_parent):
        monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(self._templates(tmp_path / "bundle", False)))
        result = runner.invoke(app, ["package", "Anything", "-y"])
        assert result.exit_code == 1
        assert "bt config set repos_parent <path>" in result.output


class TestMessages:
    def test_project_not_found_lists_the_repos_searched_and_add_repo(self, bt_env):
        result = runner.invoke(app, ["package", "NoSuchMod", "-y"])
        assert result.exit_code == 1
        assert "Searched: TestRepo" in result.output
        assert "bt config add-repo <path>" in result.output

    def test_config_show_without_config_names_config_set(self, tmp_path, monkeypatch):
        monkeypatch.setenv("BROFORCE_CONFIG_DIR", str(tmp_path / "none"))
        result = runner.invoke(app, ["config", "show"])
        assert "bt config init" in result.output
        assert "bt config set <key> <value>" in result.output


class TestCreateNextSteps:
    def _create(self, *args):
        return runner.invoke(app, ["create", "-a", "A", "-o", "TestRepo", "-y", *args])

    def test_non_interactive_create_prints_next_steps_with_the_make_target(self, bt_env, monkeypatch):
        fake_platform(monkeypatch, windows=False)
        result = self._create("-t", "mod", "-n", "Step Mod")
        assert result.exit_code == 0, result.output
        assert "Next steps:" in result.output
        assert f"make step-mod in {bt_env}" in result.output
        assert f"bt init-repo {shell_quoted(bt_env, windows=False)} --game-path" in result.output.split("Next steps:")[1]
        assert "bt init-thunderstore 'Step Mod' when" in result.output

    def test_windows_quotes_the_names_in_its_steps_for_cmd_and_powershell(self, bt_env, monkeypatch):
        fake_platform(monkeypatch, windows=True)
        result = self._create("-t", "mod", "-n", "Step Mod")
        assert result.exit_code == 0, result.output
        steps = result.output.split("Next steps:")[1]
        assert f"bt init-repo {shell_quoted(bt_env, windows=True)} --game-path" in steps
        assert 'bt init-thunderstore "Step Mod" when' in steps

    def test_windows_names_visual_studio_msbuild_and_make_from_git_bash(self, bt_env, monkeypatch):
        fake_platform(monkeypatch, windows=True)
        result = self._create("-t", "mod", "-n", "Win Mod")
        steps = result.output.split("Next steps:")[1]
        assert (f'Build it in {bt_env}: open Win Mod/Win Mod.sln in Visual Studio, build with msbuild -restore '
                f'"Win Mod/Win Mod/Win Mod.csproj" from a Developer PowerShell for VS, or from Git Bash run make '
                f'win-mod with msbuild on PATH\n') in steps

    def test_windows_names_the_sdk_only_route(self, bt_env, monkeypatch):
        fake_platform(monkeypatch, windows=True)
        result = self._create("-t", "mod", "-n", "WinMod")
        steps = result.output.split("Next steps:")[1]
        assert (f'With only the .NET SDK, build it in {bt_env} with dotnet build WinMod/WinMod/WinMod.csproj, '
                f'or from Git Bash with make winmod MSBUILD="dotnet msbuild -restore"\n') in steps

    def test_windows_without_a_makefile_names_no_make_route(self, bt_env, monkeypatch):
        fake_platform(monkeypatch, windows=True)
        (bt_env / "Scripts").mkdir()
        (bt_env / "Scripts" / "BroforceModBuild.targets").write_text("<Project/>")
        result = self._create("-t", "mod", "-n", "BareMod")
        steps = result.output.split("Next steps:")[1]
        assert (f'Build it in {bt_env}: open BareMod/BareMod.sln in Visual Studio, or build with msbuild -restore '
                f'BareMod/BareMod/BareMod.csproj from a Developer PowerShell for VS\n') in steps
        assert (f'With only the .NET SDK, build it in {bt_env} with dotnet build '
                f'BareMod/BareMod/BareMod.csproj\n') in steps
        assert "make " not in steps and "MSBUILD=" not in steps

    def test_linux_does_not_name_the_sdk_only_route(self, bt_env, monkeypatch):
        fake_platform(monkeypatch, windows=False)
        result = self._create("-t", "mod", "-n", "LinMod")
        assert "dotnet" not in result.output.split("Next steps:")[1]

    def test_linux_repo_without_a_makefile_names_msbuild(self, bt_env, monkeypatch):
        fake_platform(monkeypatch, windows=False)
        (bt_env / "Scripts").mkdir()
        (bt_env / "Scripts" / "BroforceModBuild.targets").write_text("<Project/>")
        result = self._create("-t", "mod", "-n", "Bare Mod")
        assert "msbuild 'Bare Mod/Bare Mod/Bare Mod.csproj' in" in result.output

    def test_props_found_above_the_repo_drop_the_props_step(self, bt_env):
        (bt_env.parent / "BroforceGlobal.props").write_text("<Project/>")
        result = self._create("-t", "mod", "-n", "PropsMod")
        steps = result.output.split("Next steps:")[1]
        assert "LocalBroforcePath.props" not in steps
        assert "bt init-repo" not in steps

    def test_local_props_in_the_repo_drop_the_props_step(self, bt_env):
        (bt_env / "LocalBroforcePath.props").write_text(
            "<Project><PropertyGroup><BroforcePath>/game</BroforcePath></PropertyGroup></Project>")
        result = self._create("-t", "mod", "-n", "LocalMod")
        assert result.exit_code == 0, result.output
        steps = result.output.split("Next steps:")[1]
        assert "LocalBroforcePath.props" not in steps
        assert "bt init-repo" not in steps

    def test_global_props_holding_only_a_target_drop_the_props_step(self, bt_env):
        (bt_env.parent / "BroforceGlobal.props").write_text('<Project><Target Name="Guard" /></Project>')
        result = self._create("-t", "mod", "-n", "TargetMod")
        steps = result.output.split("Next steps:")[1]
        assert "LocalBroforcePath.props" not in steps
        assert "bt init-repo" not in steps

    def test_bro_names_the_bromakerlib_install(self, bt_env):
        result = self._create("-t", "bro", "-n", "StepBro")
        steps = result.output.split("Next steps:")[1]
        assert "Install BroMakerLib 2.7.0 or later, which the bro builds against: bt install BroMaker-BroMaker" in steps
        assert "BroMakerLibPath" not in steps

    def test_mod_does_not_name_the_bromakerlib_install(self, bt_env):
        result = self._create("-t", "mod", "-n", "StepMod")
        assert "BroMaker" not in result.output.split("Next steps:")[1]
