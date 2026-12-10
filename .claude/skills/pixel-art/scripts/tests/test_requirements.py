"""The pixel-art skill's requirement check: six items, each found or not, and no `claude -p`."""
import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import requirements  # noqa: E402

NAMES = ["aseprite", "aseprite-mcp server", "aseprite-mcp venv", "uv", "game data folder", "claude code"]


class FakeTools:
    """Stands in for PATH lookups and subprocess.run, recording every command."""

    def __init__(self, on_path=None, commit="a89b205bed31930ee141edf319e78c71ef16bba6", claude_version="2.1.302 (Claude Code)",
                 git_stderr="", claude_exit=0, claude_stderr=""):
        self.on_path = on_path or {}
        self.commit = commit
        self.claude_version = claude_version
        self.git_stderr = git_stderr
        self.claude_exit = claude_exit
        self.claude_stderr = claude_stderr
        self.calls = []

    def which(self, name):
        return self.on_path.get(name)

    def run(self, args, **kwargs):
        self.calls.append(list(args))
        if "rev-parse" in args:
            ok = self.commit is not None
            return subprocess.CompletedProcess(args, 0 if ok else 128, (self.commit or "") + "\n", self.git_stderr)
        if args[1:] == ["--version"]:
            return subprocess.CompletedProcess(args, self.claude_exit, self.claude_version + "\n", self.claude_stderr)
        raise AssertionError(f"unexpected command {args}")


def executable(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")
    return str(path)


def server_checkout(root, synced=True):
    server = root / "aseprite-mcp"
    (server / "aseprite_mcp").mkdir(parents=True)
    executable(server / ".venv" / "bin" / "python")
    if synced:
        (server / ".venv" / "lib" / "python3.13" / "site-packages" / "mcp").mkdir(parents=True)
    return server


def game_data(root):
    folder = root / "Broforce_Data"
    executable(folder / "StreamingAssets" / "sharedtextures.assetbundle")
    return folder


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    monkeypatch.setenv("BROFORCE_PIXEL_ART_CONFIG", str(path))
    monkeypatch.delenv("ASEPRITE_PATH", raising=False)
    return path


def install(monkeypatch, tools):
    monkeypatch.setattr(requirements.shutil, "which", tools.which)
    monkeypatch.setattr(requirements.subprocess, "run", tools.run)


def everything(tmp_path, scratch):
    aseprite = executable(tmp_path / "bin" / "aseprite")
    scratch.write_text(json.dumps({"aseprite": aseprite, "server": str(server_checkout(tmp_path)),
                                   "game_data": str(game_data(tmp_path))}))
    return FakeTools(on_path={"git": "/usr/bin/git", "uv": "/usr/bin/uv", "claude": "/usr/bin/claude"})


def items(platform="linux"):
    path, problem, found = requirements.check(platform=platform)
    return {i.name: i for i in found}


def test_all_six_found(tmp_path, scratch, monkeypatch):
    tools = everything(tmp_path, scratch)
    install(monkeypatch, tools)
    result = items()
    assert list(result) == NAMES
    assert all(i.found for i in result.values()), [i.line() for i in result.values()]
    assert "2.1.302" in result["claude code"].detail
    assert "a89b205" in result["aseprite-mcp server"].detail


def test_never_starts_claude_p(tmp_path, scratch, monkeypatch):
    tools = everything(tmp_path, scratch)
    install(monkeypatch, tools)
    requirements.check(platform="linux")
    claude_calls = [c for c in tools.calls if c[0] == "/usr/bin/claude"]
    assert claude_calls == [["/usr/bin/claude", "--version"]]
    assert not any("-p" in c or "--print" in c for c in tools.calls)


def test_empty_config_reports_all_six_not_found(scratch, monkeypatch):
    install(monkeypatch, FakeTools())
    result = items()
    assert list(result) == NAMES
    assert not any(i.found for i in result.values())
    assert "config aseprite unset" in result["aseprite"].detail
    assert "ASEPRITE_PATH unset" in result["aseprite"].detail
    assert "not on PATH" in result["aseprite"].detail
    assert result["aseprite-mcp server"].detail == "config server unset"
    assert result["aseprite-mcp venv"].detail == "config server unset"
    assert result["uv"].detail == "not on PATH"
    assert result["game data folder"].detail == "config game_data unset"
    assert result["claude code"].detail == "not on PATH"


def test_aseprite_from_env_then_path(tmp_path, scratch, monkeypatch):
    install(monkeypatch, FakeTools(on_path={"aseprite": "/usr/bin/aseprite"}))
    assert items()["aseprite"].detail == "PATH: /usr/bin/aseprite"
    env_binary = executable(tmp_path / "env" / "aseprite")
    monkeypatch.setenv("ASEPRITE_PATH", env_binary)
    assert items()["aseprite"].detail == f"ASEPRITE_PATH: {env_binary}"


def test_aseprite_config_outranks_env(tmp_path, scratch, monkeypatch):
    config_binary = executable(tmp_path / "cfg" / "aseprite")
    monkeypatch.setenv("ASEPRITE_PATH", executable(tmp_path / "env" / "aseprite"))
    scratch.write_text(json.dumps({"aseprite": config_binary}))
    install(monkeypatch, FakeTools())
    assert items()["aseprite"].detail == f"config aseprite: {config_binary}"


def test_aseprite_config_path_missing(tmp_path, scratch, monkeypatch):
    scratch.write_text(json.dumps({"aseprite": str(tmp_path / "gone")}))
    install(monkeypatch, FakeTools())
    item = items()["aseprite"]
    assert not item.found
    assert f"config aseprite {tmp_path / 'gone'} missing" in item.detail


def test_server_at_wrong_commit(tmp_path, scratch, monkeypatch):
    scratch.write_text(json.dumps({"server": str(server_checkout(tmp_path))}))
    install(monkeypatch, FakeTools(on_path={"git": "/usr/bin/git"}, commit="0123456789abcdef"))
    item = items()["aseprite-mcp server"]
    assert not item.found
    assert "at 0123456, needs a89b205" in item.detail


def test_server_not_a_checkout(tmp_path, scratch, monkeypatch):
    (tmp_path / "elsewhere").mkdir()
    scratch.write_text(json.dumps({"server": str(tmp_path / "elsewhere")}))
    install(monkeypatch, FakeTools(on_path={"git": "/usr/bin/git"}))
    item = items()["aseprite-mcp server"]
    assert not item.found
    assert "holds no aseprite_mcp package" in item.detail


DUBIOUS = ("fatal: detected dubious ownership in repository at '{0}'\n"
           "To add an exception for this directory, call:\n\n\tgit config --global --add safe.directory {0}\n")


def test_server_git_refusal_gives_gits_reason(tmp_path, scratch, monkeypatch):
    server = server_checkout(tmp_path)
    scratch.write_text(json.dumps({"server": str(server)}))
    install(monkeypatch, FakeTools(on_path={"git": "/usr/bin/git"}, commit=None, git_stderr=DUBIOUS.format(server)))
    line = items()["aseprite-mcp server"].line()
    assert line == (f"aseprite-mcp server: not found ({server}: fatal: detected dubious ownership in repository at "
                    f"'{server}' To add an exception for this directory, call: "
                    f"git config --global --add safe.directory {server})")


WINDOWS_SERVER = "C:/Users/Jane Doe/Documents/aseprite-mcp"
WINDOWS_DUBIOUS = (f"fatal: detected dubious ownership in repository at '{WINDOWS_SERVER}'\n"
                   f"'{WINDOWS_SERVER}' is owned by:\n\tBUILTIN/Administrators (S-1-5-32-544)\n"
                   "but the current user is:\n\tDESKTOP-4F2K9QD/Jane Doe (S-1-5-21-3623811015-3361044348-30300820-1001)\n"
                   "To add an exception for this directory, call:\n\n"
                   f"\tgit config --global --add safe.directory '{WINDOWS_SERVER}'\n")


def test_server_windows_git_refusal_keeps_the_whole_message(scratch, monkeypatch):
    scratch.write_text(json.dumps({"server": WINDOWS_SERVER}))
    monkeypatch.setattr(requirements.os.path, "isdir", lambda path: path == os.path.join(WINDOWS_SERVER, "aseprite_mcp"))
    install(monkeypatch, FakeTools(on_path={"git": "/usr/bin/git"}, commit=None, git_stderr=WINDOWS_DUBIOUS))
    detail = items()["aseprite-mcp server"].detail
    assert len(detail) > 400
    assert detail == f"{WINDOWS_SERVER}: " + " ".join(WINDOWS_DUBIOUS.split())
    assert detail.endswith(f"git config --global --add safe.directory '{WINDOWS_SERVER}'")


def test_server_not_a_repository_says_so(tmp_path, scratch, monkeypatch):
    server = server_checkout(tmp_path)
    scratch.write_text(json.dumps({"server": str(server)}))
    install(monkeypatch, FakeTools(on_path={"git": "/usr/bin/git"}, commit=None,
                                   git_stderr="fatal: not a git repository (or any of the parent directories): .git\n"))
    item = items()["aseprite-mcp server"]
    assert not item.found
    assert item.detail == f"{server}: fatal: not a git repository (or any of the parent directories): .git"


def test_server_git_failure_without_output_gives_exit_code(tmp_path, scratch, monkeypatch):
    server = server_checkout(tmp_path)
    scratch.write_text(json.dumps({"server": str(server)}))
    install(monkeypatch, FakeTools(on_path={"git": "/usr/bin/git"}, commit=None))
    assert items()["aseprite-mcp server"].detail == f"{server}: git rev-parse HEAD exited 128"


def test_venv_not_synced(tmp_path, scratch, monkeypatch):
    server = server_checkout(tmp_path, synced=False)
    scratch.write_text(json.dumps({"server": str(server)}))
    install(monkeypatch, FakeTools(on_path={"git": "/usr/bin/git"}))
    item = items()["aseprite-mcp venv"]
    assert not item.found
    assert "run `uv sync`" in item.detail


def test_venv_python_missing(tmp_path, scratch, monkeypatch):
    server = tmp_path / "aseprite-mcp"
    (server / "aseprite_mcp").mkdir(parents=True)
    scratch.write_text(json.dumps({"server": str(server)}))
    install(monkeypatch, FakeTools(on_path={"git": "/usr/bin/git"}))
    item = items()["aseprite-mcp venv"]
    assert not item.found
    assert f"{server}/.venv/bin/python missing" in item.detail


def test_venv_python_path_per_platform():
    assert requirements.venv_python("/s", "linux") == "/s/.venv/bin/python"
    assert requirements.venv_python("/s", "darwin") == "/s/.venv/bin/python"
    assert requirements.venv_python("C:\\s", "win32") == "C:\\s\\.venv\\Scripts\\python.exe"


def test_game_data_without_bundle(tmp_path, scratch, monkeypatch):
    (tmp_path / "Broforce_Data").mkdir()
    scratch.write_text(json.dumps({"game_data": str(tmp_path / "Broforce_Data")}))
    install(monkeypatch, FakeTools())
    item = items()["game data folder"]
    assert not item.found
    assert "sharedtextures.assetbundle missing" in item.detail


def test_game_data_found(tmp_path, scratch, monkeypatch):
    folder = game_data(tmp_path)
    scratch.write_text(json.dumps({"game_data": str(folder)}))
    install(monkeypatch, FakeTools())
    item = items()["game data folder"]
    assert item.found and item.detail == str(folder)


@pytest.mark.parametrize("version,found", [("2.1.302 (Claude Code)", True), ("2.1.301 (Claude Code)", False),
                                           ("2.2.0 (Claude Code)", True), ("garbage", False)])
def test_claude_version_floor(scratch, monkeypatch, version, found):
    install(monkeypatch, FakeTools(on_path={"claude": "/usr/bin/claude"}, claude_version=version))
    assert items()["claude code"].found is found


def test_claude_version_failure_gives_its_reason(scratch, monkeypatch):
    install(monkeypatch, FakeTools(on_path={"claude": "/usr/bin/claude"}, claude_version="", claude_exit=1,
                                   claude_stderr="Error: Invalid MCP configuration:\nMCP config file not found: /x.json\n"))
    item = items()["claude code"]
    assert not item.found
    assert item.detail == ("/usr/bin/claude: 'claude --version' gave no version, exit 1: "
                           "Error: Invalid MCP configuration: MCP config file not found: /x.json")


BUN_CRASH = """1 | var Q=require("fs");function A(){throw new Error("EACCES: permission denied, open '/home/j/.claude.json'")}
                                ^
error: EACCES: permission denied, open '/home/j/.claude.json'
      at A (/$bunfs/root/claude:1:33)
      at /$bunfs/root/claude:2:1

Bun v1.4.4 (Linux x64)
"""


def test_claude_version_crash_gives_its_message_without_the_trace(scratch, monkeypatch):
    install(monkeypatch, FakeTools(on_path={"claude": "/usr/bin/claude"}, claude_version="", claude_exit=1,
                                   claude_stderr=BUN_CRASH))
    assert items()["claude code"].detail == ("/usr/bin/claude: 'claude --version' gave no version, exit 1: "
                                             "error: EACCES: permission denied, open '/home/j/.claude.json'")


NODE_SYNTAX_ERROR = """/usr/lib/node_modules/@anthropic-ai/claude-code/cli.js:1
const x = foo bar;
              ^^^

SyntaxError: Unexpected identifier 'bar'
    at wrapSafe (node:internal/modules/cjs/loader:1713:18)
    at Module._compile (node:internal/modules/cjs/loader:1755:20)

Node.js v22.23.5
"""


def test_claude_version_syntax_error_keeps_only_the_message(scratch, monkeypatch):
    install(monkeypatch, FakeTools(on_path={"claude": "/usr/bin/claude"}, claude_version="", claude_exit=1,
                                   claude_stderr=NODE_SYNTAX_ERROR))
    assert items()["claude code"].detail == ("/usr/bin/claude: 'claude --version' gave no version, exit 1: "
                                             "SyntaxError: Unexpected identifier 'bar'")


def test_unreadable_config_still_reports(scratch, monkeypatch):
    scratch.write_text("{broken")
    install(monkeypatch, FakeTools())
    path, problem, found = requirements.check(platform="linux")
    assert "unreadable" in problem
    assert len(found) == 6
    assert "unreadable" in requirements.report(path, problem, found).splitlines()[0]


def test_report_lines(tmp_path, scratch, monkeypatch):
    tools = everything(tmp_path, scratch)
    install(monkeypatch, tools)
    lines = requirements.report(*requirements.check(platform="linux")).splitlines()
    assert lines[0] == f"pixel-art: 6 of 6 requirements found (config {scratch})"
    assert [line.split(":")[0] for line in lines[1:]] == [f"pixel-art {n}" for n in NAMES]


def test_script_exits_zero_with_nothing_found(tmp_path):
    script = os.path.join(os.path.dirname(requirements.__file__), "requirements.py")
    env = dict(os.environ, BROFORCE_PIXEL_ART_CONFIG=str(tmp_path / "none.json"), PATH=str(tmp_path))
    env.pop("ASEPRITE_PATH", None)
    out = subprocess.run([sys.executable, script], capture_output=True, text=True, env=env)
    assert out.returncode == 0
    assert out.stdout.startswith("pixel-art: 0 of 6 requirements found")
