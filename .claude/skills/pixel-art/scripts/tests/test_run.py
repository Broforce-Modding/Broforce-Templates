"""run.py's drawing-run launch: command, environment, MCP config, run files and the auth-failure report."""
import json
import os
import struct
import subprocess
import sys
import zlib

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import run  # noqa: E402

TAIL = ["--mcp-config", "M", "--strict-mcp-config", "--setting-sources", "", "--permission-mode", "acceptEdits",
        "--output-format", "json", "--allowedTools", "mcp__aseprite", "--disallowedTools", "Bash", "PowerShell",
        "Skill", "--", "PROMPT"]
OK_RESULT = {"type": "result", "is_error": False, "session_id": "s-new", "total_cost_usd": 3.5, "duration_ms": 125000}
AUTH_RESULT = {"type": "result", "is_error": True, "api_error_status": 401, "terminal_reason": "api_error",
               "result": "Invalid API key · Fix external API key", "session_id": "s", "total_cost_usd": 0, "duration_ms": 208}


def test_fresh_command():
    assert run.claude_command("claude", "M", "PROMPT") == [
        "claude", "-p", "--model", "claude-opus-5-5", "--effort", "xhigh"] + TAIL


def test_feedback_command_forks_the_session():
    assert run.claude_command("claude", "M", "PROMPT", session="s-old") == [
        "claude", "-p", "--model", "claude-opus-5-5", "--effort", "xhigh",
        "--resume", "s-old", "--fork-session"] + TAIL


def test_child_env_unsets_effort_and_thinking_variables():
    environ = {"CLAUDE_CODE_EFFORT_LEVEL": "low", "MAX_THINKING_TOKENS": "0", "CLAUDE_CODE_DISABLE_THINKING": "1",
               "ANTHROPIC_API_KEY": "k", "PATH": "/bin"}
    assert run.child_env(environ) == {"ANTHROPIC_API_KEY": "k", "PATH": "/bin"}


def test_mcp_config_linux():
    assert run.mcp_config("/src/aseprite-mcp", "/opt/aseprite", "linux") == {"mcpServers": {"aseprite": {
        "command": "/src/aseprite-mcp/.venv/bin/python", "args": ["-m", "aseprite_mcp"],
        "env": {"PYTHONPATH": "/src/aseprite-mcp", "ASEPRITE_PATH": "/opt/aseprite"}}}}


def test_mcp_config_windows():
    server = run.mcp_config("C:\\src\\aseprite-mcp", "C:\\Program Files\\Aseprite\\Aseprite.exe", "win32")["mcpServers"]["aseprite"]
    assert server["command"] == "C:\\src\\aseprite-mcp\\.venv\\Scripts\\python.exe"
    assert server["env"] == {"PYTHONPATH": "C:\\src\\aseprite-mcp",
                             "ASEPRITE_PATH": "C:\\Program Files\\Aseprite\\Aseprite.exe", "PYTHONUTF8": "1"}


def test_gitignore_written_in_runs_dir(tmp_path):
    case = tmp_path / "pixel-art-runs" / "jump"
    case.mkdir(parents=True)
    ignore = run.ensure_runs_gitignore(case)
    assert ignore == tmp_path / "pixel-art-runs" / ".gitignore"
    assert ignore.read_text() == "*\n"


def test_gitignore_refused_outside_runs_dir(tmp_path):
    case = tmp_path / "elsewhere" / "jump"
    case.mkdir(parents=True)
    with pytest.raises(run.Missing):
        run.ensure_runs_gitignore(case)
    assert not (tmp_path / "elsewhere" / ".gitignore").exists()


def test_auth_failure_from_401():
    assert run.auth_failure(json.dumps(AUTH_RESULT), "") == "Invalid API key · Fix external API key"


def test_auth_failure_not_logged_in_text():
    result = {"is_error": True, "result": "Not logged in · Please run /login"}
    assert run.auth_failure(json.dumps(result), "") == "Not logged in · Please run /login"


def test_auth_failure_from_stderr_when_no_json():
    assert run.auth_failure("", "Error: Invalid API key\n") == "Error: Invalid API key"


def test_other_errors_are_not_auth_failures():
    assert run.auth_failure(json.dumps(OK_RESULT), "") is None
    assert run.auth_failure(json.dumps({"is_error": True, "api_error_status": 529, "result": "Overloaded"}), "") is None
    assert run.auth_failure("", "something else broke") is None


class FakeClaude:
    """Stands in for subprocess.Popen: records each launch and writes the next canned result to stdout."""

    def __init__(self, *results, code=0, writes=(), err=""):
        self.results = list(results)
        self.code = code
        self.writes = writes
        self.err = err
        self.launches = []

    def __call__(self, args, cwd=None, env=None, stdin=None, stdout=None, stderr=None):
        self.launches.append({"args": args, "cwd": cwd, "env": env, "stdin": stdin})
        result = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if result is not None:
            stdout.write(json.dumps(result).encode())
        stderr.write(self.err.encode())
        for path, data in self.writes:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        code = 1 if result and result.get("is_error") else self.code
        return FakeProcess(4242, code)


class FakeProcess:
    def __init__(self, pid, code):
        self.pid = pid
        self.code = code

    def wait(self):
        return self.code


@pytest.fixture
def setup(tmp_path, monkeypatch):
    server = tmp_path / "aseprite-mcp"
    (server / ".venv" / "bin").mkdir(parents=True)
    (server / ".venv" / "bin" / "python").write_text("")
    aseprite = tmp_path / "aseprite"
    aseprite.write_text("")
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"aseprite": str(aseprite), "server": str(server)}))
    monkeypatch.setenv("BROFORCE_PIXEL_ART_CONFIG", str(cfg))
    monkeypatch.setenv("CLAUDE_CODE_EFFORT_LEVEL", "low")
    monkeypatch.setattr(run.shutil, "which", lambda name: "/usr/bin/claude" if name == "claude" else None)
    case = tmp_path / "project" / "pixel-art-runs" / "jump"
    case.mkdir(parents=True)
    (case / "prompt.md").write_text("Draw the jump.\n")
    return {"case": case, "server": server, "aseprite": aseprite}


def test_fresh_run_end_to_end(setup, monkeypatch, capsys):
    fake = FakeClaude(OK_RESULT)
    monkeypatch.setattr(run.subprocess, "Popen", fake)
    case = setup["case"]
    assert run.main([str(case)]) == 0
    (launch,) = fake.launches
    assert launch["cwd"] == str(case.resolve())
    assert launch["stdin"] is subprocess.DEVNULL
    assert "CLAUDE_CODE_EFFORT_LEVEL" not in launch["env"]
    assert launch["args"][-1] == "Draw the jump.\n"
    assert "--resume" not in launch["args"]
    mcp_path = launch["args"][launch["args"].index("--mcp-config") + 1]
    assert mcp_path == str(case.resolve() / "run.mcp.json")
    mcp = json.loads(open(mcp_path).read())["mcpServers"]["aseprite"]
    assert mcp["env"]["ASEPRITE_PATH"] == str(setup["aseprite"])
    for name in ("run.start", "run.json", "run.err", "run.exit"):
        assert (case / name).is_file(), name
    assert (case / "run.exit").read_text() == "0\n"
    assert json.loads((case / "run.json").read_text())["session_id"] == "s-new"
    assert (case.parent / ".gitignore").read_text() == "*\n"
    assert "session s-new, $3.50, 2m05s" in capsys.readouterr().out


def test_feedback_run_end_to_end(setup, monkeypatch):
    fake = FakeClaude(OK_RESULT)
    monkeypatch.setattr(run.subprocess, "Popen", fake)
    case = setup["case"]
    message = case / "feedback-1.md"
    message.write_text("Closer to Broforce's style. Save under out/round2/.\n")
    assert run.main([str(case), "--feedback", str(message), "--session", "s-old"]) == 0
    assert run.main([str(case), "--feedback", str(message), "--session", "s-new"]) == 0
    first, second = fake.launches
    assert first["args"][first["args"].index("--resume"):][:3] == ["--resume", "s-old", "--fork-session"]
    assert first["args"][-1] == message.read_text()
    assert second["args"][second["args"].index("--resume") + 1] == "s-new"
    for tag in ("feedback-1", "feedback-2"):
        for ext in ("start", "json", "err", "exit"):
            assert (case / f"run-{tag}.{ext}").is_file()
    assert not (case / "run.json").exists()


def test_feedback_needs_session(setup):
    with pytest.raises(SystemExit):
        run.main([str(setup["case"]), "--feedback", str(setup["case"] / "prompt.md")])


def test_auth_failure_is_reported_with_the_fix(setup, monkeypatch, capsys):
    monkeypatch.setattr(run.subprocess, "Popen", FakeClaude(AUTH_RESULT))
    assert run.main([str(setup["case"])]) == 1
    err = capsys.readouterr().err
    assert "failed to authenticate: Invalid API key" in err
    assert "--setting-sources is empty" in err
    assert "apiKeyHelper" in err
    assert "/login" in err and "ANTHROPIC_API_KEY" in err


def test_a_failed_run_without_json_gives_its_stderr(setup, monkeypatch, capsys):
    missing = "No conversation found with session ID: 00000000-0000-0000-0000-000000000000"
    monkeypatch.setattr(run.subprocess, "Popen", FakeClaude(None, code=1, err=missing + "\n"))
    case = setup["case"]
    message = case / "feedback-1.md"
    message.write_text("Closer.\n")
    assert run.main([str(case), "--feedback", str(message), "--session", "00000000-0000-0000-0000-000000000000"]) == 1
    assert capsys.readouterr().out.splitlines()[-1] == f"run.py: jump/run-feedback-1 exit 1, no JSON result: {missing}"
    assert (case / "run-feedback-1.exit").read_text() == "1\n"


NODE_CRASH = """file:///usr/lib/node_modules/@anthropic-ai/claude-code/cli.js:4012
var Q=require("fs");function A(){throw new Error("ENOSPC: no space left on device, write")}
                                ^

Error: ENOSPC: no space left on device, write
    at A (file:///usr/lib/node_modules/@anthropic-ai/claude-code/cli.js:4012:33)
    at Object.<anonymous> (file:///usr/lib/node_modules/@anthropic-ai/claude-code/cli.js:4013:1)

Node.js v24.22.3
"""


def test_a_crashed_run_gives_the_message_without_the_trace(setup, monkeypatch, capsys):
    monkeypatch.setattr(run.subprocess, "Popen", FakeClaude(None, code=1, err=NODE_CRASH))
    assert run.main([str(setup["case"])]) == 1
    assert capsys.readouterr().out.splitlines()[-1] == (
        "run.py: jump/run exit 1, no JSON result: Error: ENOSPC: no space left on device, write")


def test_an_error_result_gives_its_reason(setup, monkeypatch, capsys):
    limit = dict(OK_RESULT, is_error=True, result="Claude AI usage limit reached.\nTry again later.")
    monkeypatch.setattr(run.subprocess, "Popen", FakeClaude(limit, err="ignored\n"))
    assert run.main([str(setup["case"])]) == 1
    assert capsys.readouterr().out.splitlines()[-1] == (
        "run.py: jump/run exit 1, session s-new, $3.50, 2m05s: Claude AI usage limit reached. Try again later.")


def test_missing_requirements_stop_before_launch(setup, monkeypatch, capsys):
    fake = FakeClaude(OK_RESULT)
    monkeypatch.setattr(run.subprocess, "Popen", fake)
    (setup["server"] / ".venv" / "bin" / "python").unlink()
    monkeypatch.setattr(run.shutil, "which", lambda name: None)
    assert run.main([str(setup["case"])]) == 2
    err = capsys.readouterr().err
    assert "uv sync" in err and "claude (not on PATH)" in err
    assert fake.launches == []
    assert not (setup["case"] / "run.start").exists()


def test_auth_failure_leaves_no_run_files_and_relaunch_succeeds(setup, monkeypatch, capsys):
    fake = FakeClaude(AUTH_RESULT, OK_RESULT)
    monkeypatch.setattr(run.subprocess, "Popen", fake)
    case = setup["case"]
    assert run.main([str(case)]) == 1
    assert sorted(p.name for p in case.iterdir()) == ["prompt.md"]
    assert run.main([str(case)]) == 0
    assert len(fake.launches) == 2
    assert json.loads((case / "run.json").read_text())["session_id"] == "s-new"


def test_start_file_records_the_child_pid(setup, monkeypatch):
    monkeypatch.setattr(run.subprocess, "Popen", FakeClaude(OK_RESULT))
    assert run.main([str(setup["case"])]) == 0
    assert run.started_pid(setup["case"] / "run.start") == 4242


def dead_pid():
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def test_dead_run_relaunches(setup, monkeypatch):
    case = setup["case"]
    (case / "run.start").write_text(f"2026-11-07T10:00:00\n{dead_pid()}\n")
    fake = FakeClaude(OK_RESULT)
    monkeypatch.setattr(run.subprocess, "Popen", fake)
    assert run.main([str(case)]) == 0
    assert len(fake.launches) == 1
    assert (case / "run.exit").read_text() == "0\n"


def test_live_run_is_refused(setup, monkeypatch, capsys):
    fake = FakeClaude(OK_RESULT)
    monkeypatch.setattr(run.subprocess, "Popen", fake)
    case = setup["case"]
    (case / "run.start").write_text(f"2026-11-07T10:00:00\n{os.getpid()}\n")
    with pytest.raises(SystemExit):
        run.main([str(case)])
    assert f"still running (pid {os.getpid()})" in capsys.readouterr().err
    assert fake.launches == []


def test_finished_run_is_refused(setup, monkeypatch, capsys):
    fake = FakeClaude(OK_RESULT)
    monkeypatch.setattr(run.subprocess, "Popen", fake)
    case = setup["case"]
    assert run.main([str(case)]) == 0
    with pytest.raises(SystemExit):
        run.main([str(case)])
    assert "already finished" in capsys.readouterr().err
    assert len(fake.launches) == 1


def test_pid_alive():
    assert run.pid_alive(os.getpid())
    assert not run.pid_alive(dead_pid())


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def png(*extra):
    ihdr = struct.pack(">IIBBBBB", 2, 1, 8, 6, 0, 0, 0)
    idat = zlib.compress(b"\x00" + bytes([255, 0, 0, 255, 0, 255, 0, 255]))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + b"".join(extra) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def chunk_types(data):
    pos, kinds = 8, []
    while pos < len(data):
        kinds.append(data[pos + 4:pos + 8])
        pos += 12 + struct.unpack(">I", data[pos:pos + 4])[0]
    return kinds


COLORED = png(chunk(b"gAMA", b"\x00\x00\xb1\x8f"), chunk(b"sRGB", b"\x00"), chunk(b"cHRM", b"\x00" * 32),
              chunk(b"iCCP", b"p\x00\x00x"), chunk(b"tEXt", b"k\x00v"))


def test_a_run_saves_its_pngs_without_color_chunks(setup, monkeypatch):
    case = setup["case"]
    frame, notes = case / "out" / "frames" / "jump.png", case / "out" / "notes.md"
    monkeypatch.setattr(run.subprocess, "Popen", FakeClaude(OK_RESULT, writes=[(frame, COLORED), (notes, b"sRGB")]))
    assert run.main([str(case)]) == 0
    assert chunk_types(frame.read_bytes()) == [b"IHDR", b"tEXt", b"IDAT", b"IEND"]
    assert frame.read_bytes() == png(chunk(b"tEXt", b"k\x00v"))
    assert notes.read_bytes() == b"sRGB"
    assert not list(case.rglob("*.tmp"))


def test_a_failed_run_still_saves_its_pngs_without_color_chunks(setup, monkeypatch):
    case = setup["case"]
    frame = case / "out" / "jump.png"
    monkeypatch.setattr(run.subprocess, "Popen", FakeClaude(OK_RESULT, code=3, writes=[(frame, COLORED)]))
    assert run.main([str(case)]) == 3
    assert b"sRGB" not in frame.read_bytes()


def test_a_png_without_color_chunks_is_left_untouched(setup, monkeypatch):
    case = setup["case"]
    frame = case / "out" / "jump.png"
    plain = png(chunk(b"tEXt", b"k\x00v"))
    monkeypatch.setattr(run.subprocess, "Popen", FakeClaude(OK_RESULT, writes=[(frame, plain)]))
    assert run.main([str(case)]) == 0
    assert frame.read_bytes() == plain


def test_a_feedback_round_touches_only_its_own_folder(setup, monkeypatch):
    case = setup["case"]
    first, other, mine = (case / "out" / "jump.png", case / "out" / "feedback-1" / "jump.png",
                          case / "out" / "feedback-2" / "frames" / "jump.png")
    (case / "run-feedback-1.start").write_text("t\n1\n")
    other.parent.mkdir(parents=True)
    for path in (first, other):
        path.write_bytes(COLORED)
    message = case / "feedback-2.md"
    message.write_text("Closer.\n")
    monkeypatch.setattr(run.subprocess, "Popen", FakeClaude(OK_RESULT, writes=[(mine, COLORED)]))
    assert run.main([str(case), "--feedback", str(message), "--session", "s", "--tag", "feedback-2"]) == 0
    assert b"sRGB" not in mine.read_bytes()
    assert first.read_bytes() == other.read_bytes() == COLORED


def test_a_non_png_or_corrupt_png_is_left_alone(setup, monkeypatch):
    case = setup["case"]
    corrupt = COLORED[:-6]
    files = {case / "out" / "fake.png": b"sRGB not a png", case / "out" / "cut.png": corrupt,
             case / "out" / "empty.png": b"", case / "out" / "bad_length.png": COLORED[:8] + b"\xff\xff\xff\xffsRGB"}
    monkeypatch.setattr(run.subprocess, "Popen", FakeClaude(OK_RESULT, writes=list(files.items())))
    assert run.main([str(case)]) == 0
    for path, data in files.items():
        assert path.read_bytes() == data, path.name
