"""Shared test fixtures for broforce-tools."""
import json
import os
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from broforce_tools import r2modman, thunderstore

SRC_DIR = Path(__file__).parent.parent / "src"
FIXTURES_DIR = Path(__file__).parent.parent / "test-fixtures"
FIXTURES_REPOS = FIXTURES_DIR / "repos"

STUB_DEPENDENCY_VERSIONS = {
    "UMM": "1.0.0",
    "RocketLib": "2.0.0",
    "BroMaker": "3.0.0",
    "DresserMod": "4.0.0",
}


WINDOWS = sys.platform == "win32"


RUNNING_AS_ROOT = hasattr(os, "geteuid") and os.geteuid() == 0
READ_ONLY_FOLDERS_UNSUPPORTED = "Windows ignores a folder's read-only attribute"
NO_FOLDER_PERMISSIONS = pytest.mark.skipif(WINDOWS, reason=READ_ONLY_FOLDERS_UNSUPPORTED)


def shell_quoted(arg, windows: bool = WINDOWS) -> str:
    """arg as bt quotes it in a command line it prints on Windows, or elsewhere."""
    return subprocess.list2cmdline([str(arg)]) if windows else shlex.quote(str(arg))


def fake_platform(monkeypatch, windows: bool) -> None:
    """The platform bt's commands, and the command lines they print, take for Windows or not."""
    monkeypatch.setattr("broforce_tools.paths.is_windows", lambda: windows)
    monkeypatch.setattr("broforce_tools.cli.is_windows", lambda: windows)


TEMPLATE_FOLDERS = ("Mod Template", "Bro Template", "Wardrobe Template", "JSON Bro Template", "ThunderstorePackage")


def templates_checkout(path: Path, main: Path = None, template_folders: bool = False) -> Path:
    """Make path a Broforce-Templates checkout as bt tells one from a bundle: a `.git` folder, or with main a linked
    worktree's `.git` file pointing into main's, and `Mod Template/`, with template_folders the real template folders."""
    path.mkdir(parents=True, exist_ok=True)
    if main is None:
        (path / ".git").mkdir(exist_ok=True)
    else:
        (path / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / path.name}\n")
    if template_folders:
        real = Path(__file__).parent.parent.parent
        for folder in TEMPLATE_FOLDERS:
            shutil.copytree(real / folder, path / folder, ignore=shutil.ignore_patterns("bin", "obj"))
    else:
        (path / "Mod Template").mkdir(exist_ok=True)
    return path


def game_libs(repo: Path) -> Path:
    """repo's own libs folder holding the game's Assembly-CSharp.dll, which a build there takes as LibPath."""
    libs = repo / "libs"
    libs.mkdir(parents=True, exist_ok=True)
    (libs / "Assembly-CSharp.dll").write_bytes(b"")
    return libs


def png_bytes(width: int = 256, height: int = 256) -> bytes:
    """A PNG header with the given size: what bt reads of an icon."""
    ihdr = struct.pack(">II", width, height) + b"\x08\x06\x00\x00\x00"
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + b"\x00\x00\x00\x00"


@pytest.fixture
def umask_022():
    if sys.platform == "win32":
        pytest.skip("POSIX file modes")
    old = os.umask(0o022)
    try:
        yield
    finally:
        os.umask(old)


def _refuse_network(*args, **kwargs):
    raise OSError("tests never reach the network")


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    """Keep every test off the network and out of the real dependency cache.

    Seeds a fresh cache so commands that need dependency versions can run
    offline; tests that exercise fetching write or remove the cache themselves.
    """
    cache_dir = tmp_path / "cache"
    monkeypatch.setenv("BROFORCE_CACHE_DIR", str(cache_dir))
    monkeypatch.setattr(thunderstore, "fetch_thunderstore_version", lambda ns, pkg: None)
    monkeypatch.setattr("urllib.request.urlopen", _refuse_network)

    cache_dir.mkdir(parents=True, exist_ok=True)
    (cache_dir / "dependency_cache.json").write_text(json.dumps({
        "schema": thunderstore.CACHE_SCHEMA,
        "timestamp": time.time(),
        "versions": STUB_DEPENDENCY_VERSIONS,
        "fallbacks": [],
    }), encoding="utf-8")
    return cache_dir


@pytest.fixture(scope="session")
def no_interop(tmp_path_factory):
    """A plain Linux /proc/version, and a folder holding a cmd.exe that fails as cmd.exe does without WSL interop."""
    folder = tmp_path_factory.mktemp("no-interop")
    (folder / "proc_version").write_text("Linux version 6.18.59 (nixbld@localhost)\n")
    cmd = folder / "bin" / "cmd.exe"
    cmd.parent.mkdir()
    cmd.write_text("#!/bin/sh\nexit 1\n")
    cmd.chmod(0o755)
    return folder


@pytest.fixture(autouse=True)
def plain_linux(no_interop, monkeypatch):
    """bt in process sees plain Linux, and bt in a subprocess on a WSL host reads no %APPDATA% from Windows.

    Tests that fake WSL patch PROC_VERSION themselves.
    """
    if not WINDOWS:
        monkeypatch.setattr("broforce_tools.paths.PROC_VERSION", str(no_interop / "proc_version"))
        monkeypatch.setattr(r2modman, "WSL_CMD", str(no_interop / "bin" / "cmd.exe"))
        monkeypatch.setenv("PATH", f"{no_interop / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}")
    r2modman.wsl_windows_env.cache_clear()
    yield
    r2modman.wsl_windows_env.cache_clear()


@pytest.fixture
def isolated_home(tmp_path, monkeypatch):
    """HOME and APPDATA under tmp_path and XDG_CONFIG_HOME unset, so bt finds no real r2modman profile."""
    home = tmp_path / "isolated-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    return home


@pytest.fixture
def r2modman_config(tmp_path, isolated_home):
    """The folder that holds r2modmanPlus-local by default under isolated_home: APPDATA on Windows, else ~/.config."""
    return tmp_path / "appdata" if WINDOWS else isolated_home / ".config"


@pytest.fixture
def fixtures_dir():
    """Path to the test-fixtures directory."""
    return FIXTURES_DIR


@pytest.fixture
def fixtures_repos():
    """Path to the test-fixtures/repos directory."""
    return FIXTURES_REPOS


@pytest.fixture
def tmp_changelog(tmp_path):
    """Create a temporary changelog file and return a helper."""
    def _create(content):
        path = tmp_path / "Changelog.md"
        path.write_text(content, encoding="utf-8")
        return str(path)
    return _create


@pytest.fixture
def tmp_mod_project(tmp_path):
    """Create a minimal mod project structure in tmp_path."""
    project = tmp_path / "TestProject"
    modcontent = project / "_ModContent"
    modcontent.mkdir(parents=True)

    info = {"Id": "TestProject", "Version": "1.0.0", "DisplayName": "Test"}
    (modcontent / "Info.json").write_text(json.dumps(info), encoding="utf-8")
    (modcontent / "TestProject.dll").write_bytes(b"")

    return project


@pytest.fixture
def isolated_config(tmp_path, monkeypatch):
    """Isolate config to a temp directory so tests don't touch real config."""
    monkeypatch.setenv("BROFORCE_CONFIG_DIR", str(tmp_path))
    return tmp_path


def run_bt(args: list[str], cwd, timeout: float = 20, env: dict = None,
           separate_stderr: bool = False) -> subprocess.CompletedProcess:
    """Run bt in a subprocess whose stdin is a pipe held open and never written, as an agent's shell holds it.

    stderr joins stdout unless separate_stderr. Fails the test when bt is still running after timeout,
    i.e. when it waits on stdin.
    """
    run_env = dict(os.environ, PYTHONPATH=str(SRC_DIR), COLUMNS="80", **(env or {}))
    with tempfile.TemporaryFile(mode="w+") as out, tempfile.TemporaryFile(mode="w+") as err:
        proc = subprocess.Popen([sys.executable, "-m", "broforce_tools", *args], cwd=str(cwd), env=run_env,
                                stdin=subprocess.PIPE, stdout=out,
                                stderr=err if separate_stderr else subprocess.STDOUT, text=True)
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            out.seek(0)
            pytest.fail(f"bt {' '.join(args)} was still waiting after {timeout}s:\n{out.read()}")
        finally:
            proc.stdin.close()
        out.seek(0)
        err.seek(0)
        return subprocess.CompletedProcess(proc.args, proc.returncode, out.read(),
                                           err.read() if separate_stderr else None)


def make_release(releases: Path, package_name: str, changelog: str = "## v1.0.0 (unreleased)\n- Initial\n",
                 deps: list = None) -> Path:
    """Thunderstore metadata in releases: manifest.json, README.md, a 256x256 icon.png and Changelog.md."""
    releases.mkdir(parents=True)
    (releases / "manifest.json").write_text(json.dumps({
        "name": package_name, "author": "Tester", "version_number": "1.0.0", "website_url": "",
        "description": "d", "dependencies": deps if deps is not None else [f"UMM-UMM-{STUB_DEPENDENCY_VERSIONS['UMM']}"],
    }))
    (releases / "README.md").write_text("r")
    (releases / "icon.png").write_bytes(png_bytes())
    (releases / "Changelog.md").write_text(changelog)
    return releases


def make_mod(repo: Path, name: str, changelog: str = "## v1.0.0 (unreleased)\n- Initial\n", manifest: bool = True,
             release_folder: str = "Releases", deps: list = None) -> Path:
    """A built mod project in repo, with Thunderstore metadata in <release_folder>/<name>/ unless manifest is False."""
    modcontent = repo / name / "_ModContent"
    modcontent.mkdir(parents=True)
    (modcontent / "Info.json").write_text(json.dumps({"Id": name, "Version": "1.0.0"}))
    (modcontent / f"{name}.dll").write_bytes(b"")
    releases = repo / release_folder / name
    if manifest:
        make_release(releases, name.replace(" ", "_"), changelog, deps)
    return releases


@pytest.fixture
def bt_env(tmp_path, monkeypatch, isolated_home):
    """repos_parent/TestRepo with no projects yet, configured as bt's only repo, run from tmp_path outside any
    checkout; returns the repo path."""
    monkeypatch.chdir(tmp_path)
    repos_parent = tmp_path / "repos"
    repo = repos_parent / "TestRepo"
    repo.mkdir(parents=True)
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "config.json").write_text(json.dumps({"repos": ["TestRepo"], "defaults": {"namespace": "Tester"}}))
    monkeypatch.setenv("BROFORCE_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("BROFORCE_REPOS_PARENT", str(repos_parent))
    monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(Path(__file__).parent.parent.parent))
    monkeypatch.delenv("NO_COLOR", raising=False)
    return repo
