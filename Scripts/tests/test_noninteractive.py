"""bt with stdin an open pipe that is not a terminal, as an agent's shell runs it: nothing waits, failures exit 1."""
import json
import sys

import pytest
import typer
from typer.testing import CliRunner

from broforce_tools import colors
from broforce_tools.cli import _run_batch, app
from broforce_tools.colors import Colors, init_colors
from broforce_tools.project import Project
from conftest import make_mod, run_bt

runner = CliRunner()


@pytest.fixture
def two_mods(bt_env):
    make_mod(bt_env, "AlphaMod")
    make_mod(bt_env, "BetaMod")
    return bt_env


class TestPromptsNameTheirFlag:
    def test_bt_without_a_command_names_the_commands(self, two_mods):
        result = run_bt([], two_mods)
        assert result.returncode == 1
        assert "needs a terminal" in result.stdout
        assert "create" in result.stdout and "package" in result.stdout

    def test_bt_config_without_a_command_names_its_commands(self, two_mods):
        result = run_bt(["config"], two_mods)
        assert result.returncode == 1
        assert "show" in result.stdout and "set" in result.stdout

    @pytest.mark.parametrize("command", ["package", "init-thunderstore"])
    def test_project_selection_names_the_project_argument(self, two_mods, command):
        make_mod(two_mods, "GammaMod", manifest=False)
        make_mod(two_mods, "DeltaMod", manifest=False)
        result = run_bt([command], two_mods)
        assert result.returncode == 1
        assert f'Pass the project name: bt {command} "<name>"' in result.stdout

    def test_changelog_selection_names_the_project_argument(self, two_mods):
        result = run_bt(["changelog", "show"], two_mods)
        assert result.returncode == 1
        assert 'bt changelog show "<project>"' in result.stdout

    def test_unreleased_menu_names_its_flags(self, two_mods):
        result = run_bt(["unreleased"], two_mods)
        assert result.returncode == 1
        assert "--package-all" in result.stdout

    def test_create_names_the_flag_of_its_first_unanswered_prompt(self, two_mods):
        result = run_bt(["create", "-t", "mod", "-n", "PipeMod", "-a", "A", "-o", "TestRepo"], two_mods)
        assert result.returncode == 1
        assert "-r/--with-rocketlib" in result.stdout
        assert not (two_mods / "PipeMod").exists()

    def test_create_asks_about_thunderstore_before_writing_anything(self, two_mods):
        result = run_bt(["create", "-t", "bro", "-n", "PipeBro", "-a", "A", "-o", "TestRepo"], two_mods)
        assert result.returncode == 1
        assert "--no-thunderstore" in result.stdout
        assert not (two_mods / "PipeBro").exists()

    def test_init_thunderstore_names_the_namespace_flag(self, two_mods):
        make_mod(two_mods, "GammaMod", manifest=False)
        result = run_bt(["init-thunderstore", "GammaMod"], two_mods)
        assert result.returncode == 1
        assert "-n/--namespace" in result.stdout

    def test_config_init_names_config_set(self, bt_env, tmp_path, monkeypatch):
        monkeypatch.setenv("BROFORCE_CONFIG_DIR", str(tmp_path / "empty-config"))
        result = run_bt(["config", "init"], bt_env)
        assert result.returncode == 1
        assert "bt config set" in result.stdout

    def test_package_dependency_prompt_names_its_flags(self, bt_env):
        make_mod(bt_env, "Neighbour", manifest=False)
        make_mod(bt_env, "OldDeps", deps=["UMM-UMM-0.1.0"])
        result = run_bt(["package", "OldDeps"], bt_env)
        assert result.returncode == 1
        assert "--update-deps or --no-update-deps" in result.stdout

    def test_flags_answer_the_package_prompts_without_a_terminal(self, bt_env):
        make_mod(bt_env, "Neighbour", manifest=False)
        releases = make_mod(bt_env, "OldDeps", deps=["UMM-UMM-0.1.0"])
        result = run_bt(["package", "OldDeps", "--no-update-deps", "--add-missing-deps"], bt_env)
        assert result.returncode == 0, result.stdout
        assert json.loads((releases / "manifest.json").read_text())["dependencies"] == ["UMM-UMM-0.1.0"]


class TestEditorCommands:
    @pytest.fixture
    def editor(self, tmp_path):
        """An EDITOR that leaves a marker file when it runs."""
        marker = tmp_path / "editor-ran"
        script = tmp_path / "editor.py"
        script.write_text(f"open({str(marker)!r}, 'w').close()\n")
        return {"EDITOR": f"{sys.executable} {script}"}, marker

    def test_changelog_edit_starts_no_editor(self, two_mods, editor):
        env, marker = editor
        result = run_bt(["changelog", "edit", "AlphaMod"], two_mods, env=env)
        assert result.returncode == 1
        assert "bt changelog add" in result.stdout
        assert not marker.exists()

    def test_config_edit_starts_no_editor(self, two_mods, editor):
        env, marker = editor
        result = run_bt(["config", "edit"], two_mods, env=env)
        assert result.returncode == 1
        assert "bt config set" in result.stdout
        assert not marker.exists()


class TestErrorsExitOne:
    def test_selection_with_nothing_to_select_exits_one(self, bt_env):
        make_mod(bt_env, "BareMod", manifest=False)
        result = runner.invoke(app, ["package"])
        assert result.exit_code == 1
        assert "No projects with Thunderstore metadata found" in result.output

    def test_exception_with_empty_message_prints_its_type(self, capsys):
        def action(project):
            raise RuntimeError()

        with pytest.raises(typer.Exit):
            _run_batch([Project("A", "R", "A", "/tmp")], action)
        assert "Error: RuntimeError" in capsys.readouterr().out


class TestLoneCandidate:
    def test_lone_candidate_among_several_projects_is_not_picked(self, bt_env):
        make_mod(bt_env, "Released")
        make_mod(bt_env, "Bare", manifest=False)
        result = runner.invoke(app, ["package"], catch_exceptions=False)
        assert result.exit_code == 1
        assert 'bt package "<name>"' in result.output
        assert not list((bt_env / "Releases" / "Released").glob("*.zip"))

    def test_only_project_of_the_repo_is_picked(self, bt_env):
        make_mod(bt_env, "Released")
        result = runner.invoke(app, ["package", "--overwrite"])
        assert result.exit_code == 0, result.output
        assert "Using project: Released" in result.output


class TestColors:
    def test_no_escape_codes_when_stdout_is_not_a_terminal(self, bt_env):
        result = runner.invoke(app, ["package", "NoSuchMod"])
        assert "Error: Could not find project" in result.output
        assert "\033[" not in result.output

    def test_no_color_blanks_colors_on_a_terminal(self, monkeypatch):
        monkeypatch.setattr(sys, "stdout", type("Tty", (), {"isatty": lambda self: True, "encoding": "utf-8"})())
        monkeypatch.setenv("NO_COLOR", "1")
        init_colors()
        assert Colors.FAIL == ""
        monkeypatch.delenv("NO_COLOR")
        init_colors()
        assert Colors.FAIL == colors._CODES["FAIL"]

    @pytest.fixture(autouse=True)
    def _restore_colors(self):
        yield
        init_colors()


class TestHelp:
    def test_help_to_a_pipe_prints_every_option_name_whole(self, bt_env):
        result = run_bt(["package", "--help"], bt_env)
        assert result.returncode == 0
        for option in ("--allow-outdated-changelog", "--no-add-missing-deps", "--keep-unreleased"):
            assert option in result.stdout
