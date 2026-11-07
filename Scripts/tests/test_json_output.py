"""--json: one JSON document on stdout, every other line on stderr, colors off, exit codes kept."""
import errno
import io
import json
import sys

import pytest
import typer

from broforce_tools import cli, output, prompts
from broforce_tools.colors import init_colors
from conftest import STUB_DEPENDENCY_VERSIONS, make_mod, run_bt


class FakeTerminal(io.StringIO):
    def isatty(self):
        return True


@pytest.fixture(autouse=True)
def _restore_colors():
    yield
    init_colors()


def run_in_process(monkeypatch, capsys, *args):
    """Run bt's real entry with argv patched; returns (exit code, stdout, stderr)."""
    monkeypatch.setattr(sys, "argv", ["bt", *args])
    with pytest.raises(SystemExit) as exit_info:
        cli.run()
    captured = capsys.readouterr()
    return exit_info.value.code, captured.out, captured.err


class TestDocuments:
    def test_deps_prints_one_document_and_its_lines_on_stderr(self, tmp_path):
        result = run_bt(["deps", "--json"], tmp_path, separate_stderr=True)
        assert result.returncode == 0, result.stderr
        document = json.loads(result.stdout)
        assert [(d["name"], d["version"], d["fetched"]) for d in document["dependencies"]] == [
            (name, version, True) for name, version in sorted(STUB_DEPENDENCY_VERSIONS.items())]
        assert document["last_fetch_attempt"] and document["next_fetch"]
        assert document["cache_expired"] is False
        assert "Dependency versions:" in result.stderr
        assert "\033[" not in result.stdout + result.stderr

    def test_unreleased_lists_without_prompting(self, bt_env):
        make_mod(bt_env, "AlphaMod", changelog="## v1.2.0 (unreleased)\n- Faster\n- Smaller\n")
        make_mod(bt_env, "BetaMod", changelog="## v1.0.0\n- Released\n")
        result = run_bt(["unreleased", "--json"], bt_env, separate_stderr=True)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == {"projects": [
            {"name": "AlphaMod", "repo": "TestRepo", "version": "1.2.0", "entries": ["- Faster", "- Smaller"]}]}
        assert "Projects with unreleased changes:" in result.stderr
        assert "\033[" not in result.stdout + result.stderr
        assert not list((bt_env / "Releases").rglob("*.zip"))

    def test_unreleased_with_nothing_unreleased_prints_an_empty_list(self, bt_env):
        make_mod(bt_env, "BetaMod", changelog="## v1.0.0\n- Released\n")
        result = run_bt(["unreleased", "--json"], bt_env, separate_stderr=True)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == {"projects": []}

    def test_colors_stay_off_with_a_terminal_attached(self, bt_env, monkeypatch, capsys):
        monkeypatch.setattr(sys, "stdout", FakeTerminal())
        init_colors()
        cli.deps(refresh=False, json_output=False)
        assert "\033[" in sys.stdout.getvalue()

        terminal_out, terminal_err = FakeTerminal(), FakeTerminal()
        monkeypatch.setattr(sys, "stdout", terminal_out)
        monkeypatch.setattr(sys, "stderr", terminal_err)
        monkeypatch.setattr(sys, "argv", ["bt", "deps", "--json"])
        with pytest.raises(SystemExit) as exit_info:
            cli.run()
        assert exit_info.value.code == 0
        json.loads(terminal_out.getvalue())
        assert "Dependency versions:" in terminal_err.getvalue()
        assert "\033[" not in terminal_out.getvalue() + terminal_err.getvalue()


class TestErrors:
    @pytest.mark.parametrize("flags", [["--package", "AlphaMod"], ["--package-all"]])
    def test_unreleased_refuses_to_package(self, bt_env, flags):
        make_mod(bt_env, "AlphaMod")
        result = run_bt(["unreleased", "--json", *flags], bt_env, separate_stderr=True)
        assert result.returncode == 1
        assert "--package" in json.loads(result.stdout)["error"]
        assert "Error: --json only lists" in result.stderr
        assert not list((bt_env / "Releases").rglob("*.zip"))

    def test_usage_error_keeps_clicks_exit_code(self, tmp_path):
        plain = run_bt(["deps", "--bogus"], tmp_path)
        result = run_bt(["deps", "--json", "--bogus"], tmp_path, separate_stderr=True)
        assert plain.returncode == 2
        assert result.returncode == plain.returncode
        assert json.loads(result.stdout) == {"error": "No such option: --bogus"}
        assert "Usage: bt deps" in result.stderr

    def test_usage_error_in_process_gives_the_error_document(self, tmp_path, monkeypatch, capsys):
        code, out, err = run_in_process(monkeypatch, capsys, "list", "--json", "--bogus-flag")
        assert code == 2
        assert json.loads(out) == {"error": "No such option: --bogus-flag"}
        assert "Traceback" not in err

    def test_json_on_a_command_without_it_is_a_usage_error(self, tmp_path):
        result = run_bt(["changelog", "show", "--json"], tmp_path, separate_stderr=True)
        assert result.returncode == 2
        assert json.loads(result.stdout) == {"error": "No such option: --json"}

    def test_file_error_gives_the_error_line(self, bt_env, monkeypatch, capsys):
        unreadable = str(bt_env / "AlphaMod")

        def deny(*args, **kwargs):
            raise PermissionError(errno.EACCES, "Permission denied", unreadable)

        monkeypatch.setattr("broforce_tools.cli.find_projects", deny)
        code, out, err = run_in_process(monkeypatch, capsys, "unreleased", "--json")
        assert code == 1
        assert json.loads(out) == {"error": f"{unreadable}: Permission denied"}
        assert f"Error: {unreadable}: Permission denied" in err

    def test_prompt_with_a_terminal_attached_errors(self, bt_env, monkeypatch, capsys):
        monkeypatch.setattr(sys, "stdin", FakeTerminal())

        def asks(force_refresh=False):
            prompts.confirm("Use the cached versions?", "Pass --refresh.")
            return {}

        def questionary_called(*args, **kwargs):
            raise AssertionError("questionary ran under --json")

        monkeypatch.setattr("broforce_tools.cli.get_dependency_versions", asks)
        monkeypatch.setattr("questionary.confirm", questionary_called)
        assert prompts.has_terminal()
        code, out, err = run_in_process(monkeypatch, capsys, "deps", "--json")
        assert code == 1
        assert json.loads(out) == {"error": 'the prompt "Use the cached versions" needs a terminal. Pass --refresh.'}
        assert not output.json_mode()

    def test_uncaught_exception_exits_one(self, tmp_path, monkeypatch, capsys):
        def broken(force_refresh=False):
            raise RuntimeError("boom")

        monkeypatch.setattr("broforce_tools.cli.get_dependency_versions", broken)
        code, out, err = run_in_process(monkeypatch, capsys, "deps", "--json")
        assert code == 1
        assert json.loads(out) == {"error": "RuntimeError: boom"}
        assert "Traceback" in err


class TestRunJson:
    def run(self, capsys, invoke):
        with pytest.raises(SystemExit) as exit_info:
            output.run_json(invoke)
        captured = capsys.readouterr()
        return exit_info.value.code, captured.out, captured.err

    def test_failure_after_its_document_prints_no_second_document(self, capsys):
        def fails_after_writing():
            output.emit({"ok": False})
            print("Error: one check failed")
            raise SystemExit(1)

        code, out, err = self.run(capsys, fails_after_writing)
        assert code == 1
        assert json.loads(out) == {"ok": False}

    def test_exit_code_returned_by_click_uses_the_last_error_line(self, capsys):
        def fails():
            print("Error: first")
            sys.stderr.write("Error: last")
            return 3

        code, out, err = self.run(capsys, fails)
        assert code == 3
        assert json.loads(out) == {"error": "last"}
        assert "Error: first" in err and "Error: last" in err

    def test_bad_parameter_from_a_command_gives_its_message_and_exit_code(self, capsys):
        app = typer.Typer()

        @app.command()
        def check():
            print("Error: printed before")
            raise typer.BadParameter("not this one")

        code, out, err = self.run(capsys, lambda: app([], prog_name="t", standalone_mode=False))
        assert code == 2
        assert json.loads(out) == {"error": "Invalid value: not this one"}
        assert "Traceback" not in err

    def test_exit_without_an_error_line_names_the_exception(self, capsys):
        def fails():
            print("no error line here")
            raise SystemExit(4)

        code, out, err = self.run(capsys, fails)
        assert code == 4
        assert json.loads(out) == {"error": "SystemExit: 4"}

    def test_success_without_a_document_prints_nothing(self, capsys):
        code, out, err = self.run(capsys, lambda: print("help text"))
        assert code == 0
        assert out == ""
        assert "help text" in err

    @pytest.mark.parametrize("args, expected", [
        (["deps", "--json"], True),
        (["unreleased", "-y", "--json", "--all-repos"], True),
        (["changelog", "add", "Proj", "--", "--json"], False),
        (["deps"], False),
    ])
    def test_json_requested(self, args, expected):
        assert output.json_requested(args) is expected
