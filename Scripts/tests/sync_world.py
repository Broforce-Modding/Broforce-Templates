"""A repos root holding a minimal Broforce-Templates checkout and one consumer repo, for the shared sync's tests.

The checkout's synced files carry SOURCE_REVISION and bt's bundle one less. Each consumer copy is written as one
of the KINDS against its source, and the sync runs through the checkout's sync.py or through
bt update-build-files run in the consumer.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, Optional

from broforce_tools.sync import SYNCED_FILES, read_revision

from conftest import run_bt

SCRIPTS = Path(__file__).parent.parent
SOURCE_REVISION = 5
CONSUMER = "RocketLib"

# Consumer copy kinds, each the copy's revision relative to its source's, or None for no Revision: comment.
KINDS = {
    "older": -2,     # lower revision: written
    "newer": 2,      # higher revision: left
    "edited": 0,     # same revision, other content: left unless --overwrite
    "plain": None,   # revision 0: written
}


def source_text(consumer: str, revision: int = SOURCE_REVISION) -> str:
    return f"# Revision: {revision}\nsource of {consumer}\n"


class World:
    def __init__(self, tmp: Path, checkout: bool = True):
        self.tmp = tmp
        self.root = tmp / "repos"
        self.templates = self.root / "Broforce-Templates"
        self.repo = self.root / CONSUMER
        self.bundle = tmp / "bundle"
        self.config = tmp / "config"
        self.env = {
            "PATH": os.environ["PATH"],
            "HOME": str(tmp / "home"),
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "LC_ALL": "C",
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
        }
        (tmp / "home").mkdir()
        self.config.mkdir()
        (self.config / "config.json").write_text(json.dumps({"repos": [CONSUMER]}))
        self.repo.mkdir(parents=True)
        (self.repo / "README.md").write_text("readme\n")

        # The bundle bt falls back to; the checkout's revision is above it, so a test can tell which was used.
        for f in SYNCED_FILES:
            target = self.bundle / f.templates
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(source_text(f.consumer, SOURCE_REVISION - 1))
        if checkout:
            scripts = self.templates / "Scripts"
            (scripts / "src" / "broforce_tools").mkdir(parents=True)
            shutil.copy2(SCRIPTS / "src" / "broforce_tools" / "sync.py", scripts / "src" / "broforce_tools" / "sync.py")
            for f in SYNCED_FILES:
                (self.templates / f.templates).write_text(source_text(f.consumer))

    def source(self, consumer: str) -> Path:
        synced = next(f for f in SYNCED_FILES if f.consumer == consumer)
        return (self.templates if self.templates.is_dir() else self.bundle) / synced.templates

    def write(self, kinds: Dict[str, str], default: str = "same") -> None:
        """Write each consumer copy as the kind kinds names for it, else default; kind None removes the copy."""
        for f in SYNCED_FILES:
            kind = kinds.get(f.consumer, default)
            path = self.repo / f.consumer
            if kind is None:
                path.unlink(missing_ok=True)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            source = self.source(f.consumer)
            if kind == "same":
                shutil.copy2(source, path)
                continue
            offset = KINDS[kind]
            header = "" if offset is None else f"# Revision: {read_revision(source) + offset}\n"
            body = source.read_text().split("\n", 1)[1]
            path.write_text(f"{header}{body}consumer {kind} edit\n")

    def git(self, *args, cwd: Optional[Path] = None) -> str:
        result = subprocess.run(
            ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-C", str(cwd or self.repo), *args],
            env=self.env, capture_output=True, text=True)
        assert result.returncode == 0, f"git {args}: {result.stderr}"
        return result.stdout

    def init_git(self, branch: str = "main") -> None:
        self.git("init", "-q", "-b", branch)
        self.commit()
        self.git("update-ref", f"refs/remotes/origin/{branch}", "HEAD")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", f"refs/remotes/origin/{branch}")

    def commit(self) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "state")

    def snapshot(self, directory: Optional[Path] = None) -> Dict[str, bytes]:
        directory = Path(directory or self.repo)
        return {str(p.relative_to(directory)): p.read_bytes() for p in sorted(directory.rglob("*"))
                if p.is_file() and ".git" not in p.relative_to(directory).parts}

    def run_script(self, *args, env: Optional[Dict[str, str]] = None) -> subprocess.CompletedProcess:
        result = subprocess.run([sys.executable, str(self.templates / "Scripts" / "src" / "broforce_tools" / "sync.py"), "--repo", CONSUMER, *args],
                                cwd=str(self.tmp), env=env or self.env, capture_output=True, text=True)
        result.all = result.stdout + result.stderr
        return result

    def run_bt(self, *args, cwd: Optional[Path] = None, templates: Optional[Path] = None) -> subprocess.CompletedProcess:
        """bt update-build-files run with its templates in templates, else the bundle."""
        env = dict(self.env, BROFORCE_CONFIG_DIR=str(self.config), BROFORCE_REPOS_PARENT=str(self.root),
                   BROFORCE_TEMPLATES_DIR=str(templates or self.bundle), NO_COLOR="1")
        result = run_bt(["update-build-files", *args], cwd or self.repo, env=env)
        result.all = result.stdout
        return result

    def run(self, entry: str, *args) -> subprocess.CompletedProcess:
        return self.run_script(*args) if entry == "script" else self.run_bt(*args)
