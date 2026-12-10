"""Reports whether each requirement of the pixel-art skill is found, and where it looked. Always exits 0.

Run with plain python3: uv is one of the requirements it checks.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import PurePosixPath, PureWindowsPath

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config  # noqa: E402

SERVER_COMMIT = "a89b205"
CLAUDE_MIN_VERSION = (2, 1, 302)
GAME_DATA_MARKER = ("StreamingAssets", "sharedtextures.assetbundle")


class Item:
    def __init__(self, name, found, detail):
        self.name = name
        self.found = found
        self.detail = detail

    def line(self):
        return f"{self.name}: {'found' if self.found else 'not found'} ({self.detail})"


def venv_python(server, platform=None):
    platform = sys.platform if platform is None else platform
    if platform == "win32":
        return str(PureWindowsPath(server, ".venv", "Scripts", "python.exe"))
    return str(PurePosixPath(server, ".venv", "bin", "python"))


def find_aseprite(cfg, environ=None):
    """(path or None, where it looked): the config, then ASEPRITE_PATH, then PATH."""
    environ = os.environ if environ is None else environ
    looked = []
    for label, value in (("config aseprite", cfg.get("aseprite")), ("ASEPRITE_PATH", environ.get("ASEPRITE_PATH"))):
        if not value:
            looked.append(f"{label} unset")
        elif os.path.isfile(value):
            return value, f"{label}: {value}"
        else:
            looked.append(f"{label} {value} missing")
    on_path = shutil.which("aseprite")
    if on_path:
        return on_path, f"PATH: {on_path}"
    looked.append("not on PATH")
    return None, "; ".join(looked)


def check_aseprite(cfg, environ):
    path, where = find_aseprite(cfg, environ)
    return Item("aseprite", path is not None, where)


def claude_error(text):
    # A Node or Bun crash prints a source excerpt ending in a caret line, then the message, then `at` frames.
    lines = text.splitlines()
    end = next((i for i, line in enumerate(lines) if re.match(r"\s+at \S", line)), len(lines))
    start = next((i + 1 for i in range(end - 1, -1, -1) if re.fullmatch(r"\s*\^+\s*", lines[i])), 0)
    return " ".join(" ".join(lines[start:end]).split())


def server_commit(server):
    git = shutil.which("git")
    if not git:
        return None, "git not on PATH"
    try:
        out = subprocess.run([git, "-C", server, "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"git rev-parse failed: {e}"
    if out.returncode != 0:
        said = " ".join((out.stderr or "").split() or (out.stdout or "").split())
        return None, said or f"git rev-parse HEAD exited {out.returncode}"
    return out.stdout.strip(), None


def check_server(cfg):
    server = cfg.get("server")
    name = "aseprite-mcp server"
    if not server:
        return Item(name, False, "config server unset")
    if not os.path.isdir(os.path.join(server, "aseprite_mcp")):
        return Item(name, False, f"{server} holds no aseprite_mcp package")
    commit, problem = server_commit(server)
    if commit is None:
        return Item(name, False, f"{server}: {problem}")
    if not commit.startswith(SERVER_COMMIT):
        return Item(name, False, f"{server} at {commit[:7]}, needs {SERVER_COMMIT}")
    return Item(name, True, f"{server} at {SERVER_COMMIT}")


def check_venv(cfg, platform):
    server = cfg.get("server")
    name = "aseprite-mcp venv"
    if not server:
        return Item(name, False, "config server unset")
    python = venv_python(server, platform)
    if not os.path.isfile(python):
        return Item(name, False, f"{python} missing; run `uv sync` in {server}")
    lib = os.path.join(server, ".venv", "Lib" if platform == "win32" else "lib")
    roots = [os.path.join(lib, "site-packages")] if platform == "win32" else [
        os.path.join(lib, d, "site-packages") for d in (os.listdir(lib) if os.path.isdir(lib) else [])]
    if not any(os.path.isdir(os.path.join(r, "mcp")) for r in roots):
        return Item(name, False, f"{python} present but the mcp package isn't installed; run `uv sync` in {server}")
    return Item(name, True, python)


def check_uv():
    path = shutil.which("uv")
    return Item("uv", path is not None, path or "not on PATH")


def check_game_data(cfg):
    folder = cfg.get("game_data")
    name = "game data folder"
    if not folder:
        return Item(name, False, "config game_data unset")
    marker = os.path.join(folder, *GAME_DATA_MARKER)
    if not os.path.isfile(marker):
        return Item(name, False, f"{marker} missing")
    return Item(name, True, folder)


def parse_version(text):
    head = text.strip().split()[0] if text.strip() else ""
    try:
        return tuple(int(p) for p in head.split("."))
    except ValueError:
        return None


def check_claude():
    name = "claude code"
    path = shutil.which("claude")
    if not path:
        return Item(name, False, "not on PATH")
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        return Item(name, False, f"{path}: 'claude --version' failed: {e}")
    version = parse_version(out.stdout)
    wanted = ".".join(map(str, CLAUDE_MIN_VERSION))
    if out.returncode != 0:
        reason = claude_error(out.stderr or "") or claude_error(out.stdout or "")
        return Item(name, False, f"{path}: 'claude --version' gave no version, exit {out.returncode}"
                    + (f": {reason}" if reason else ""))
    if version is None:
        return Item(name, False, f"{path}: 'claude --version' gave no version")
    shown = ".".join(map(str, version))
    if version < CLAUDE_MIN_VERSION:
        return Item(name, False, f"{path} {shown}, needs {wanted} or later")
    return Item(name, True, f"{path} {shown}")


def check(environ=None, platform=None):
    """The config file's path, a problem reading it or None, and the six items."""
    environ = os.environ if environ is None else environ
    platform = sys.platform if platform is None else platform
    path = config.config_path(platform, environ)
    try:
        cfg, problem = config.load(path), None
    except config.ConfigError as e:
        cfg, problem = {}, str(e)
    items = [check_aseprite(cfg, environ), check_server(cfg), check_venv(cfg, platform), check_uv(),
             check_game_data(cfg), check_claude()]
    return path, problem, items


def report(path, problem, items):
    found = sum(i.found for i in items)
    state = problem or (f"{path}" if os.path.isfile(str(path)) else f"{path}, absent")
    lines = [f"pixel-art: {found} of {len(items)} requirements found (config {state})"]
    lines += [f"pixel-art {i.line()}" for i in items]
    return "\n".join(lines)


def main(argv):
    if any(a in ("-h", "--help") for a in argv):
        print(__doc__.strip())
    else:
        print(report(*check()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
