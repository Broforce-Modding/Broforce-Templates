"""bt log: Unity Mod Manager's Log.txt, printed and followed by name."""
import os
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from broforce_tools import umm_log
from broforce_tools.cli import app
from conftest import run_bt

runner = CliRunner()

UMM_LINES = [
    "[Manager] Version '0.32.4'. Initialize.",
    "plain line",
    "[RocketLib] Loaded.",
    "[Swap Bros Mod] [Error] Something failed",
    "[RocketLibrary] Not RocketLib.",
    "[RocketLib] [Warning] Careful",
]


@pytest.fixture
def env(tmp_path, monkeypatch):
    """An isolated HOME and a cwd under a repo whose LocalBroforcePath.props points BroforcePath at a stand-in."""
    home = tmp_path / "home"
    home.mkdir()
    repo = tmp_path / "repo"
    cwd = repo / "Project"
    cwd.mkdir(parents=True)
    game = tmp_path / "profiles" / "Stand-in" / "UMM"
    (repo / "LocalBroforcePath.props").write_text(
        f"<Project><PropertyGroup><BroforcePath>{game}</BroforcePath></PropertyGroup></Project>", encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("BroforcePath", raising=False)
    monkeypatch.chdir(cwd)

    class Env:
        pass

    e = Env()
    e.tmp, e.home, e.cwd = tmp_path, home, cwd
    e.log = game / "Core" / "Log.txt"
    return e


def write_log(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")


def append(path: Path, text: str) -> None:
    with open(path, "a", encoding="utf-8") as f:
        f.write(text)


def bt_log(*args):
    return runner.invoke(app, ["log", *args])


def step_through(monkeypatch, steps):
    """Run each step at one follow poll, in order, then interrupt the follow as Ctrl-C does."""
    remaining = list(steps)

    def poll_wait(seconds):
        if not remaining:
            raise KeyboardInterrupt
        remaining.pop(0)()

    monkeypatch.setattr(umm_log, "poll_wait", poll_wait)


class TestPrint:
    def test_prints_the_log_under_the_props_broforce_path(self, env):
        write_log(env.log, UMM_LINES)
        result = bt_log()
        assert result.exit_code == 0, result.output
        assert result.stdout.splitlines() == UMM_LINES

    @pytest.mark.parametrize("data_folder", ["Broforce_beta_Data", "Broforce_Data"])
    def test_game_folder_broforce_path_reads_the_log_beside_its_managed_unity_mod_manager(self, env, data_folder):
        game = env.tmp / "steamapps" / "common" / "Broforce"
        (env.cwd.parent / "LocalBroforcePath.props").write_text(
            f"<Project><PropertyGroup><BroforcePath>{game}</BroforcePath></PropertyGroup></Project>", encoding="utf-8")
        umm = game / data_folder / "Managed" / "UnityModManager"
        write_log(umm / "Log.txt", ["[Manager] game folder"])
        (umm / "UnityModManager.dll").write_bytes(b"")
        result = bt_log()
        assert result.exit_code == 0, result.output
        assert result.stdout.splitlines() == ["[Manager] game folder"]

    def test_crlf_lines_print_without_the_carriage_return(self, env):
        env.log.parent.mkdir(parents=True)
        env.log.write_bytes(b"[A] one\r\n[A] two\r\n")
        assert bt_log().stdout.splitlines() == ["[A] one", "[A] two"]

    def test_profile_without_props_reads_that_profiles_log_under_the_standard_root(self, env):
        (env.cwd.parent / "LocalBroforcePath.props").unlink()
        log = env.home / ".config" / "r2modmanPlus-local" / "Broforce" / "profiles" / "Work" / "UMM" / "Core" / "Log.txt"
        write_log(log, ["[Manager] work profile"])
        result = bt_log("--profile", "Work")
        assert result.exit_code == 0, result.output
        assert result.stdout.splitlines() == ["[Manager] work profile"]

    def test_profile_with_props_outside_any_profile_reads_the_standard_root(self, env):
        (env.cwd.parent / "LocalBroforcePath.props").write_text(
            f"<Project><PropertyGroup><BroforcePath>{env.tmp / 'steam' / 'Broforce'}</BroforcePath>"
            "</PropertyGroup></Project>", encoding="utf-8")
        log = env.home / ".config" / "r2modmanPlus-local" / "Broforce" / "profiles" / "Work" / "UMM" / "Core" / "Log.txt"
        write_log(log, ["[Manager] work profile"])
        result = bt_log("--profile", "Work")
        assert result.exit_code == 0, result.output
        assert result.stdout.splitlines() == ["[Manager] work profile"]

    def test_profile_follows_xdg_config_home(self, env, monkeypatch):
        (env.cwd.parent / "LocalBroforcePath.props").unlink()
        xdg = env.tmp / "xdg"
        monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
        log = xdg / "r2modmanPlus-local" / "Broforce" / "profiles" / "Work" / "UMM" / "Core" / "Log.txt"
        write_log(log, ["[Manager] xdg profile"])
        write_log(env.home / ".config" / "r2modmanPlus-local" / "Broforce" / "profiles" / "Work" / "UMM" / "Core"
                  / "Log.txt", ["[Manager] home profile"])
        result = bt_log("--profile", "Work")
        assert result.exit_code == 0, result.output
        assert result.stdout.splitlines() == ["[Manager] xdg profile"]

    def test_profile_under_the_props_profiles_root(self, env):
        other = env.log.parent.parent.parent.parent / "Other" / "UMM" / "Core" / "Log.txt"
        write_log(other, ["[Manager] other profile"])
        write_log(env.log, ["[Manager] props profile"])
        result = bt_log("--profile", "Other")
        assert result.exit_code == 0, result.output
        assert result.stdout.splitlines() == ["[Manager] other profile"]

    def test_a_bad_profile_name_is_an_error(self, env):
        result = bt_log("--profile", "../x")
        assert result.exit_code == 1
        assert "Error: '../x' is not a profile name" in result.stdout

    def test_a_missing_log_in_a_profile_without_umm_names_installing_it(self, env):
        result = bt_log()
        assert result.exit_code == 1
        assert result.stdout.splitlines() == [
            f"Error: no UMM log at {env.log}; that profile has no Unity Mod Manager "
            f"({env.log.parent / 'UnityModManager.dll'} does not exist): bt install UMM-UMM"]

    def test_a_missing_log_in_a_named_profile_without_umm_names_installing_it_there(self, env):
        log = env.log.parent.parent.parent.parent / "Other" / "UMM" / "Core" / "Log.txt"
        log.parent.parent.parent.mkdir(parents=True)
        result = bt_log("--profile", "Other")
        assert result.exit_code == 1
        assert result.stdout.splitlines() == [
            f"Error: no UMM log at {log}; that profile has no Unity Mod Manager "
            f"({log.parent / 'UnityModManager.dll'} does not exist): bt install UMM-UMM --profile Other"]

    def test_a_missing_log_outside_a_profile_names_only_the_path(self, env):
        game = env.tmp / "steam" / "Broforce"
        (env.cwd.parent / "LocalBroforcePath.props").write_text(
            f"<Project><PropertyGroup><BroforcePath>{game}</BroforcePath></PropertyGroup></Project>", encoding="utf-8")
        result = bt_log()
        assert result.exit_code == 1
        assert result.stdout.splitlines() == [f"Error: no UMM log at {game / 'Core' / 'Log.txt'}"]

    def test_a_missing_log_beside_umm_names_only_the_path(self, env):
        env.log.parent.mkdir(parents=True)
        (env.log.parent / "UnityModManager.dll").write_bytes(b"")
        result = bt_log()
        assert result.exit_code == 1
        assert result.stdout.splitlines() == [f"Error: no UMM log at {env.log}"]

    def test_an_unreadable_log_is_an_error_naming_the_file(self, env, monkeypatch):
        write_log(env.log, UMM_LINES)

        def refuse(path):
            raise PermissionError(13, "Permission denied", str(path))

        monkeypatch.setattr(umm_log, "open_shared", refuse)
        result = bt_log()
        assert result.exit_code == 1
        assert result.stdout.splitlines() == [f"Error: {env.log}: Permission denied"]

    @pytest.mark.parametrize("tail, expected", [("2", UMM_LINES[-2:]), ("0", []), ("99", UMM_LINES)])
    def test_tail_prints_the_last_lines(self, env, tail, expected):
        write_log(env.log, UMM_LINES)
        result = bt_log("--tail", tail)
        assert result.exit_code == 0, result.output
        assert result.stdout.splitlines() == expected

    def test_mod_keeps_the_lines_umm_prefixes_with_its_id(self, env):
        write_log(env.log, UMM_LINES)
        result = bt_log("--mod", "RocketLib")
        assert result.exit_code == 0, result.output
        assert result.stdout.splitlines() == ["[RocketLib] Loaded.", "[RocketLib] [Warning] Careful"]

    def test_mod_takes_an_id_with_spaces(self, env):
        write_log(env.log, UMM_LINES)
        assert bt_log("--mod", "Swap Bros Mod").stdout.splitlines() == ["[Swap Bros Mod] [Error] Something failed"]

    def test_mod_keeps_the_continuation_lines_of_its_entries(self, env):
        write_log(env.log, ["[A] [Exception] boom", "  at Foo.Bar()", "  at Baz()", "[B] other", "  at B.Trace()",
                            "[A] after", "[Manager] done", "  manager continuation"])
        result = bt_log("--mod", "A")
        assert result.stdout.splitlines() == ["[A] [Exception] boom", "  at Foo.Bar()", "  at Baz()", "[A] after"]

    def test_no_props_broforce_path_reads_the_default_profile_under_the_standard_root(self, env):
        (env.cwd.parent / "LocalBroforcePath.props").write_text(
            "<Project><PropertyGroup><LibPath>/libs</LibPath></PropertyGroup></Project>", encoding="utf-8")
        log = env.home / ".config" / "r2modmanPlus-local" / "Broforce" / "profiles" / "Default" / "UMM" / "Core" / "Log.txt"
        write_log(log, ["[Manager] default profile"])
        write_log(env.home / ".steam" / "steam" / "steamapps" / "common" / "Broforce" / "Core" / "Log.txt",
                  ["[Manager] steam folder"])
        result = bt_log()
        assert result.exit_code == 0, result.output
        assert result.stdout.splitlines() == ["[Manager] default profile"]

    def test_no_props_and_no_default_profile_log_names_its_path(self, env):
        (env.cwd.parent / "LocalBroforcePath.props").unlink()
        log = env.home / ".config" / "r2modmanPlus-local" / "Broforce" / "profiles" / "Default" / "UMM" / "Core" / "Log.txt"
        result = bt_log()
        assert result.exit_code == 1
        assert result.stdout.splitlines() == [
            f"Error: no UMM log at {log}; that profile has no Unity Mod Manager "
            f"({log.parent / 'UnityModManager.dll'} does not exist): bt install UMM-UMM"]

    def test_tail_counts_the_mods_lines(self, env):
        write_log(env.log, UMM_LINES)
        assert bt_log("--mod", "RocketLib", "--tail", "1").stdout.splitlines() == ["[RocketLib] [Warning] Careful"]

    def test_a_character_the_stdout_encoding_cannot_show_prints_as_a_question_mark(self, env):
        write_log(env.log, ["[A] before", "[A] C:\\Users\\\u7528\u6237 \u2192 mods", "[A] after"])

        result = run_bt(["log"], env.cwd, env={"PYTHONIOENCODING": "cp1252"}, separate_stderr=True)

        assert result.returncode == 0, result.stderr
        assert result.stdout.splitlines() == ["[A] before", "[A] C:\\Users\\?? ? mods", "[A] after"]


class TestPlayerLog:
    @pytest.mark.skipif(sys.platform == "win32", reason="the Linux paths")
    def test_stderr_names_the_native_and_proton_player_logs(self, env):
        write_log(env.log, UMM_LINES)
        result = bt_log()
        assert result.exit_code == 0, result.output
        local_low = (env.home / ".steam" / "steam" / "steamapps" / "compatdata" / "274190" / "pfx" / "drive_c"
                     / "users" / "steamuser" / "AppData" / "LocalLow")
        assert result.stderr.splitlines() == [
            f"Unity player log (native): {env.home / '.config' / 'unity3d' / 'Free Lives' / 'Broforce' / 'Player.log'}",
            f"Unity player log (Proton): {local_low / 'Free Lives' / 'Broforce' / 'output_log.txt'}",
        ]
        assert "player log" not in result.stdout

    def test_windows_names_the_localLow_output_log(self, env, monkeypatch):
        profile = env.tmp / "user"
        monkeypatch.setenv("USERPROFILE", str(profile))
        monkeypatch.setattr(umm_log, "is_windows", lambda: True)
        assert umm_log.player_log_paths() == [
            ("Unity player log", profile / "AppData" / "LocalLow" / "Free Lives" / "Broforce" / "output_log.txt")]

    def test_stderr_names_the_player_log_when_the_umm_log_is_missing(self, env):
        result = bt_log()
        assert result.exit_code == 1
        assert result.stderr.startswith("Unity player log")


class TestFollow:
    def test_prints_appended_lines_and_ctrl_c_exits_quietly(self, env, monkeypatch):
        write_log(env.log, ["[A] one"])
        step_through(monkeypatch, [
            lambda: append(env.log, "[A] two\n"),
            lambda: append(env.log, "[A] th"),
            lambda: append(env.log, "ree\n"),
        ])
        result = bt_log("-f")
        assert result.exit_code == 0, result.output
        assert result.stdout.splitlines() == ["[A] one", "[A] two", "[A] three"]
        assert "Aborted" not in result.output

    def test_after_delete_and_rewrite_as_log_clear_does(self, env, monkeypatch):
        write_log(env.log, ["[A] old one", "[A] old two", "[A] old three"])

        def create_empty():
            env.log.write_bytes(b"")

        step_through(monkeypatch, [
            lambda: env.log.unlink(),
            lambda: None,
            create_empty,
            lambda: append(env.log, "[A] new one\n"),
            lambda: append(env.log, "[A] new two\n"),
        ])
        result = bt_log("--follow")
        assert result.exit_code == 0, result.output
        assert result.stdout.splitlines() == ["[A] old one", "[A] old two", "[A] old three", "[A] new one",
                                              "[A] new two"]

    def test_after_delete_and_rewrite_between_two_polls(self, env, monkeypatch):
        write_log(env.log, ["[A] old one", "[A] old two", "[A] old three"])

        def clear_and_write():
            env.log.unlink()
            env.log.write_bytes(b"")
            append(env.log, "[A] new\n")

        step_through(monkeypatch, [clear_and_write])
        result = bt_log("-f")
        assert result.stdout.splitlines() == ["[A] old one", "[A] old two", "[A] old three", "[A] new"]

    @pytest.mark.parametrize("replacement", [["[B] 1", "[B] 2"], ["[B] 1", "[B] 2", "[B] 3"]],
                             ids=["as-long", "longer"])
    def test_after_replacement_by_a_file_at_least_as_long(self, env, monkeypatch, replacement):
        write_log(env.log, ["[A] 1", "[A] 2"])
        staged = env.log.with_name("Log.new")

        def replace():
            write_log(staged, replacement)
            os.replace(staged, env.log)

        step_through(monkeypatch, [replace])
        result = bt_log("-f")
        assert result.exit_code == 0, result.output
        assert result.stdout.splitlines() == ["[A] 1", "[A] 2", *replacement]

    def test_after_the_file_shrinks(self, env, monkeypatch):
        write_log(env.log, ["[A] a long first line", "[A] a long second line"])
        step_through(monkeypatch, [
            lambda: env.log.write_text("[A] short\n", encoding="utf-8"),
            lambda: append(env.log, "[A] more\n"),
        ])
        result = bt_log("-f")
        assert result.stdout.splitlines() == ["[A] a long first line", "[A] a long second line", "[A] short",
                                              "[A] more"]

    def test_waits_for_a_missing_log(self, env, monkeypatch):
        step_through(monkeypatch, [
            lambda: None,
            lambda: write_log(env.log, ["[A] arrived"]),
        ])
        result = bt_log("-f")
        assert result.exit_code == 0, result.output
        assert result.stdout.splitlines() == ["[A] arrived"]

    def test_tail_with_the_log_missing_prints_a_later_log_from_its_start(self, env, monkeypatch):
        step_through(monkeypatch, [lambda: write_log(env.log, ["[A] 1", "[A] 2"])])
        result = bt_log("-f", "--tail", "0")
        assert result.exit_code == 0, result.output
        assert result.stdout.splitlines() == ["[A] 1", "[A] 2"]

    def test_mod_keeps_continuation_lines_across_polls_until_the_log_restarts(self, env, monkeypatch):
        write_log(env.log, ["[A] start"])
        step_through(monkeypatch, [
            lambda: append(env.log, "[A] [Exception] boom\n  at X()\n"),
            lambda: append(env.log, "  at Y()\n[B] b\n  at B()\n"),
            lambda: append(env.log, "[A] owned again\n"),
            lambda: env.log.unlink(),
            lambda: write_log(env.log, ["  orphan", "[A] new session"]),
        ])
        result = bt_log("-f", "--mod", "A")
        assert result.stdout.splitlines() == ["[A] start", "[A] [Exception] boom", "  at X()", "  at Y()",
                                              "[A] owned again", "[A] new session"]

    def test_tail_prints_the_last_lines_then_follows(self, env, monkeypatch):
        write_log(env.log, ["[A] 1", "[A] 2", "[A] 3"])
        step_through(monkeypatch, [lambda: append(env.log, "[A] 4\n[A] 5\n")])
        result = bt_log("-f", "--tail", "1")
        assert result.stdout.splitlines() == ["[A] 3", "[A] 4", "[A] 5"]

    def test_mod_filters_the_followed_lines(self, env, monkeypatch):
        write_log(env.log, ["[A] 1", "[B] 1"])
        step_through(monkeypatch, [
            lambda: append(env.log, "[B] 2\n[A] 2\n"),
            lambda: env.log.unlink(),
            lambda: write_log(env.log, ["[A] 3", "[B] 3"]),
        ])
        result = bt_log("-f", "--mod", "A", "--tail", "5")
        assert result.stdout.splitlines() == ["[A] 1", "[A] 2", "[A] 3"]

    @pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="needs /proc to list open files")
    def test_holds_no_handle_between_polls(self, env, monkeypatch):
        write_log(env.log, ["[A] 1"])
        open_at_poll = []

        def handles():
            return [fd for fd in os.listdir("/proc/self/fd")
                    if os.path.realpath(f"/proc/self/fd/{fd}") == os.path.realpath(env.log)]

        step_through(monkeypatch, [
            lambda: open_at_poll.append(handles()),
            lambda: (append(env.log, "[A] 2\n"), open_at_poll.append(handles())),
        ])
        result = bt_log("-f")
        assert result.stdout.splitlines() == ["[A] 1", "[A] 2"]
        assert open_at_poll == [[], []]


@pytest.mark.parametrize("script", ["broforce-tools", "broforce-tools-completion.ps1"])
def test_log_and_its_flags_are_in_the_completions(script):
    text = (Path(__file__).parent.parent / "completions" / script).read_text(encoding="utf-8")
    assert all(word in text for word in ("'log'" if script.endswith(".ps1") else " log\"", "--profile", "--tail",
                                          "--mod", "--follow"))
