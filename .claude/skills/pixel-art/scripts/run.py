"""Launches one drawing run: a headless `claude -p` session whose only tools are the aseprite-mcp server's.

run.py CASE_DIR [--prompt FILE]
    A fresh run from CASE_DIR, the prompt read from FILE (default CASE_DIR/prompt.md).
    Writes run.start, run.json (the session's JSON result), run.err and run.exit in CASE_DIR.
run.py CASE_DIR --feedback MESSAGE_FILE --session ID [--tag TAG]
    Resumes session ID as a fork with MESSAGE_FILE's text verbatim (the critique and the new output path).
    Writes run-TAG.start, run-TAG.json, run-TAG.err and run-TAG.exit; TAG defaults to the next unused feedback-N.

CASE_DIR sits in a pixel-art-runs/ directory. Exits with the session's exit code,
or 2 when a requirement or argument is missing. A run with an exit file, or one still running (the pid in its
start file), is not launched again; a run that failed to authenticate leaves no files.
Once the session exits, on any exit code, the PNGs under the round's output folder (CASE_DIR/out, or
CASE_DIR/out/TAG for a feedback round) are rewritten with the sRGB, gAMA, iCCP and cHRM chunks that CASE_DIR's
case.json records from the image file it replaces, in that file's order, and with none when it records none or
the image had no file, because the game's image loader darkens a PNG carrying an sRGB chunk.
"""
import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config  # noqa: E402
import requirements  # noqa: E402

MODEL = "claude-opus-5-5"
EFFORT = "xhigh"
RUNS_DIR = "pixel-art-runs"
UNSET_ENV = ("CLAUDE_CODE_EFFORT_LEVEL", "MAX_THINKING_TOKENS", "CLAUDE_CODE_DISABLE_THINKING")
COLOR_CHUNKS = (b"sRGB", b"gAMA", b"iCCP", b"cHRM")
AUTH_TEXT = re.compile(r"api key|not logged in|/login|log in|authenticat|unauthori[sz]ed|oauth|credential", re.I)

AUTH_HELP = """\
run.py: the drawing run failed to authenticate: {reason}
Drawing runs load no settings files (--setting-sources is empty), so an apiKeyHelper or an env block in
settings.json never reaches them. Authenticate from the environment run.py starts in: sign in with `claude`
and `/login`, or export the provider's credentials (ANTHROPIC_API_KEY, or the Bedrock or Vertex variables)
before launching run.py."""


class Missing(Exception):
    pass


def mcp_config(server, aseprite, platform=None):
    platform = sys.platform if platform is None else platform
    env = {"PYTHONPATH": server, "ASEPRITE_PATH": aseprite}
    if platform == "win32":
        env["PYTHONUTF8"] = "1"
    return {"mcpServers": {"aseprite": {
        "command": requirements.venv_python(server, platform), "args": ["-m", "aseprite_mcp"], "env": env}}}


def claude_command(claude, mcp_path, prompt, session=None):
    cmd = [claude, "-p", "--model", MODEL, "--effort", EFFORT]
    if session:
        cmd += ["--resume", session, "--fork-session"]
    cmd += ["--mcp-config", str(mcp_path), "--strict-mcp-config", "--setting-sources", "",
            "--permission-mode", "acceptEdits", "--output-format", "json",
            "--allowedTools", "mcp__aseprite", "--disallowedTools", "Bash", "PowerShell", "Skill",
            "--", prompt]
    return cmd


def child_env(environ=None):
    env = dict(os.environ if environ is None else environ)
    for k in UNSET_ENV:
        env.pop(k, None)
    return env


def ensure_runs_gitignore(case_dir):
    runs = Path(case_dir).parent
    if runs.name != RUNS_DIR:
        raise Missing(f"{case_dir} is not inside a {RUNS_DIR}/ directory")
    ignore = runs / ".gitignore"
    if not ignore.is_file() or ignore.read_text(encoding="utf-8") != "*\n":
        ignore.write_text("*\n", encoding="utf-8")
    return ignore


def resolve_tools(environ=None, platform=None):
    """(claude, server, aseprite) from PATH and the config file, or Missing naming every gap."""
    platform = sys.platform if platform is None else platform
    path = config.config_path(platform, environ)
    try:
        cfg = config.load(path)
    except config.ConfigError as e:
        raise Missing(str(e))
    gaps = []
    aseprite, where = requirements.find_aseprite(cfg, environ)
    if not aseprite:
        gaps.append(f"Aseprite ({where})")
    server = cfg.get("server")
    if not server:
        gaps.append(f"the aseprite-mcp server checkout (server unset in {path})")
    elif not os.path.isfile(requirements.venv_python(server, platform)):
        gaps.append(f"the server's venv ({requirements.venv_python(server, platform)} missing; run `uv sync` in {server})")
    claude = shutil.which("claude")
    if not claude:
        gaps.append("claude (not on PATH)")
    if gaps:
        raise Missing("missing " + "; ".join(gaps))
    return claude, server, aseprite


def next_feedback_tag(case_dir):
    n = 1
    while (Path(case_dir) / f"run-feedback-{n}.start").exists():
        n += 1
    return f"feedback-{n}"


def auth_failure(result_text, err_text):
    """The reason a finished run failed to authenticate, or None when it didn't."""
    try:
        result = json.loads(result_text)
    except ValueError:
        result = None
    if isinstance(result, dict):
        if not result.get("is_error"):
            return None
        reason = str(result.get("result") or "")
        if result.get("api_error_status") in (401, 403) or AUTH_TEXT.search(reason):
            return reason or f"API error {result.get('api_error_status')}"
        return None
    match = AUTH_TEXT.search(err_text)
    if match:
        return next(line.strip() for line in err_text.splitlines() if AUTH_TEXT.search(line))
    return None


def summary(result_text):
    try:
        r = json.loads(result_text)
        secs = int(r["duration_ms"] / 1000)
        return f"session {r['session_id']}, ${r['total_cost_usd']:.2f}, {secs // 60}m{secs % 60:02d}s"
    except (ValueError, KeyError, TypeError):
        return "no JSON result"


def pid_alive(pid, platform=None):
    platform = sys.platform if platform is None else platform
    if platform == "win32":
        import ctypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED: the process exists
        code = ctypes.c_ulong()
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel32.CloseHandle(handle)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def started_pid(start_file):
    lines = Path(start_file).read_text().split()
    try:
        return int(lines[1])
    except (IndexError, ValueError):
        return None


def relaunch_refusal(case_dir, stem):
    """Why stem can't be launched in case_dir, or None: a finished run or a live one keeps its files."""
    case_dir = Path(case_dir)
    start = case_dir / f"{stem}.start"
    if not start.exists():
        return None
    if (case_dir / f"{stem}.exit").exists():
        return f"{case_dir / stem} already finished ({stem}.exit exists)"
    pid = started_pid(start)
    if pid is not None and pid_alive(pid):
        return f"{case_dir / stem} is still running (pid {pid})"
    return None


def png_chunks(data):
    """([(type, whole chunk bytes)] through IEND, the bytes after IEND) for PNG data, or None when it is not a
    PNG chunk list ending in IEND."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    chunks, pos = [], 8
    while True:
        length = int.from_bytes(data[pos:pos + 4], "big")
        end = pos + 12 + length
        kind = data[pos + 4:pos + 8]
        if len(kind) < 4 or end > len(data):
            return None
        chunks.append((kind, data[pos:end]))
        pos = end
        if kind == b"IEND":
            return chunks, data[pos:]


def set_color_chunks(path, color=()):
    """Rewrites the PNG at path with the whole chunks `color` as its only color chunks, right after IHDR; a file
    already so, or one that is not a PNG chunk list ending in IEND, is left as it is."""
    try:
        data = Path(path).read_bytes()
        parsed = png_chunks(data)
        if not parsed:
            return
        chunks, tail = parsed
        head, *rest = [raw for kind, raw in chunks if kind not in COLOR_CHUNKS]
        rewritten = b"".join([data[:8], head, *color, *rest, tail])
        if rewritten == data:
            return
        tmp = Path(str(path) + ".tmp")
        tmp.write_bytes(rewritten)
        os.replace(tmp, path)
    except OSError:
        pass


def launch(case_dir, prompt, stem, session=None, environ=None, platform=None):
    """Runs the session from case_dir and returns its exit code; output files are named stem.*."""
    case_dir = Path(case_dir).resolve()
    ensure_runs_gitignore(case_dir)
    claude, server, aseprite = resolve_tools(environ, platform)
    mcp_path = case_dir / f"{stem}.mcp.json"
    mcp_path.write_text(json.dumps(mcp_config(server, aseprite, platform), indent=2) + "\n", encoding="utf-8")
    out, err, exit_file = (case_dir / f"{stem}.{ext}" for ext in ("json", "err", "exit"))
    with open(out, "wb") as stdout, open(err, "wb") as stderr:
        proc = subprocess.Popen(claude_command(claude, mcp_path, prompt, session), cwd=str(case_dir),
                                env=child_env(environ), stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr)
        (case_dir / f"{stem}.start").write_text(f"{datetime.datetime.now().isoformat(timespec='seconds')}\n{proc.pid}\n")
        code = proc.wait()
    round_dir = case_dir / "out" / stem[len("run-"):] if stem != "run" else case_dir / "out"
    try:
        record = json.loads((case_dir / "case.json").read_text(encoding="utf-8"))
        color = [bytes.fromhex(c) for c in record.get("color_chunks", ())]
    except (OSError, ValueError, AttributeError, TypeError):
        color = []
    for folder, _, files in os.walk(round_dir):
        for name in files:
            if name.lower().endswith(".png"):
                set_color_chunks(Path(folder) / name, color)
    exit_file.write_text(f"{code}\n")
    result_text = out.read_text(encoding="utf-8", errors="replace")
    err_text = err.read_text(encoding="utf-8", errors="replace")
    reason = auth_failure(result_text, err_text) if code else None
    if reason:
        for ext in ("start", "json", "err", "exit", "mcp.json"):
            (case_dir / f"{stem}.{ext}").unlink()
        print(AUTH_HELP.format(reason=reason), file=sys.stderr)
        return code
    cause = ""
    if code:
        try:
            result = json.loads(result_text)
        except ValueError:
            result = None
        failed = isinstance(result, dict) and result.get("is_error")
        cause = " ".join(str(result.get("result") or "").split()) if failed else ""
        cause = cause or requirements.claude_error(err_text)
    print(f"run.py: {case_dir.name}/{stem} exit {code}, {summary(result_text)}" + (f": {cause}" if cause else ""))
    return code


def main(argv=None):
    p = argparse.ArgumentParser(prog="run.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("case_dir")
    p.add_argument("--prompt")
    p.add_argument("--feedback", metavar="MESSAGE_FILE")
    p.add_argument("--session")
    p.add_argument("--tag")
    a = p.parse_args(argv)
    case_dir = Path(a.case_dir)
    if not case_dir.is_dir():
        p.error(f"{case_dir} is not a directory")
    if a.feedback:
        if not a.session:
            p.error("--feedback needs --session, the id of the run to resume")
        stem = f"run-{a.tag or next_feedback_tag(case_dir)}"
        text_file, session = Path(a.feedback), a.session
    else:
        if a.session or a.tag:
            p.error("--session and --tag go with --feedback")
        stem, session = "run", None
        text_file = Path(a.prompt) if a.prompt else case_dir / "prompt.md"
    refusal = relaunch_refusal(case_dir, stem)
    if refusal:
        p.error(refusal)
    if not text_file.is_file():
        p.error(f"{text_file} is not a file")
    try:
        return launch(case_dir, text_file.read_text(encoding="utf-8"), stem, session)
    except Missing as e:
        print(f"run.py: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
