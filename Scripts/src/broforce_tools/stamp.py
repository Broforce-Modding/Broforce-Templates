"""Resolve and rewrite the commits that installed build stamps name."""
import json
import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

try:
    import fcntl
except ImportError:
    fcntl = None

from .paths import get_repos_parent
from .sync import SYNCED_FILES

STAMP_NAMES = ('.build-stamp.json', '.build-stamp.replaced.json')
LOCK_NAME = '.install.lock'
LOCK_TIMEOUT = 120.0
LOCK_POLL = 0.1
lock_wait = time.sleep


class StampError(Exception):
    pass


@dataclass
class Resolution:
    commit: str
    stamp_commit: str


@dataclass
class Remap:
    path: Path
    old_commit: str
    new_commit: str
    added: list[str]


def _run(repo: Path, args: tuple, input: Optional[bytes], check: bool) -> subprocess.CompletedProcess:
    try:
        result = subprocess.run(['git', '-C', str(repo), *args], input=input, capture_output=True)
    except OSError as e:
        raise StampError(f"cannot run git: {e.strerror or e}")
    if check and result.returncode != 0:
        raise StampError(f"git {args[0]} failed in {repo}: {result.stderr.decode('utf-8', 'replace').strip()}")
    return result


def _git(repo: Path, *args: str, input: Optional[str] = None, check: bool = True) -> subprocess.CompletedProcess:
    result = _run(repo, args, input.encode('utf-8') if input is not None else None, check)
    result.stdout = result.stdout.decode('utf-8', 'replace')
    return result


def _patch_ids(repo: Path, log_args: list[str]) -> list[tuple[str, str]]:
    log = _git(repo, 'log', '-p', '--diff-merges=first-parent', '--no-color', '--format=commit %H', *log_args)
    out = _git(repo, 'patch-id', '--stable', input=log.stdout).stdout
    return [tuple(line.split()) for line in out.splitlines() if line.strip()]


SOURCE_HASH_EXCLUDED = frozenset(f.consumer.encode('utf-8') for f in SYNCED_FILES)


def source_hash(repo: Path, commit: str) -> str:
    tree = _run(repo, ('-c', 'core.quotePath=true', 'ls-tree', '-r', '--full-tree', commit), None, True).stdout
    kept = b''.join(line + b'\n' for line in tree.split(b'\n')
                    if line and line.split(b'\t', 1)[-1] not in SOURCE_HASH_EXCLUDED)
    return _run(repo, ('hash-object', '--stdin'), kept, True).stdout.decode('ascii').strip()


def patch_id(repo: Path, commit: str) -> Optional[str]:
    ids = _patch_ids(repo, ['-1', commit])
    return ids[0][0] if ids else None


def parse_stamp(data: bytes) -> Optional[dict]:
    try:
        stamp = json.loads(data.decode('utf-8'))
    except (UnicodeDecodeError, ValueError) as e:
        raise StampError(f"not valid JSON: {e}")
    if stamp is None:
        return None
    if not isinstance(stamp, dict):
        raise StampError("not a build stamp: the JSON is not an object")
    commit = stamp.get('commit')
    if commit is None:
        return None
    if not isinstance(commit, str) or not commit:
        raise StampError("malformed stamp: 'commit' is not a string")
    return stamp


def read_stamp_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as e:
        raise StampError(f"cannot read: {e.strerror or e}")


class Resolver:

    def __init__(self, repos_parent: Optional[Path] = None):
        self.repos_parent = repos_parent if repos_parent is not None else get_repos_parent()
        self._indexes: dict[Path, dict[str, list[str]]] = {}

    def repo_path(self, stamp: dict) -> Path:
        name = stamp.get('repo')
        if not isinstance(name, str) or not name:
            raise StampError("names no repo")
        repo = self.repos_parent / name
        if not repo.is_dir() or _git(repo, 'rev-parse', '--git-dir', check=False).returncode != 0:
            raise StampError(f"repo {name} is not a git checkout in {self.repos_parent}")
        return repo

    def index(self, repo: Path) -> dict[str, list[str]]:
        if repo not in self._indexes:
            index: dict[str, list[str]] = {}
            for pid, commit in _patch_ids(repo, ['--branches', '--remotes']):
                index.setdefault(pid, []).append(commit)
            self._indexes[repo] = index
        return self._indexes[repo]

    def present(self, repo: Path, commit: str) -> Optional[str]:
        result = _git(repo, 'rev-parse', '--verify', '--quiet', f"{commit}^{{commit}}", check=False)
        return result.stdout.strip() if result.returncode == 0 else None

    def resolve(self, stamp: dict) -> Resolution:
        commit = stamp['commit']
        repo = self.repo_path(stamp)
        full = self.present(repo, commit)
        if full:
            return Resolution(full, commit)

        missing = [key for key in ('patchId', 'sourceHash') if not stamp.get(key)]
        if missing:
            raise StampError(f"commit {commit} is not in the repo and the stamp has no {' or '.join(missing)}")
        pid, want = stamp['patchId'], stamp['sourceHash']
        candidates = self.index(repo).get(pid, [])
        matching = [c for c in candidates if source_hash(repo, c) == want]
        if not matching:
            if not candidates:
                raise StampError(f"commit {commit} is not in the repo and no branch holds a commit with patch-id {pid}")
            raise StampError(f"commit {commit} is not in the repo and the {len(candidates)} commit(s) on a branch "
                             f"with patch-id {pid} all differ from its sourceHash {want}: {', '.join(candidates)}")
        return Resolution(self._prefer(repo, stamp, matching), commit)

    def _prefer(self, repo: Path, stamp: dict, candidates: list[str]) -> str:
        if len(candidates) == 1:
            return candidates[0]
        refs = {c: _containing_refs(repo, c) for c in candidates}
        branch = stamp.get('branch')
        scopes: list[Callable[[str], bool]] = []
        if isinstance(branch, str) and branch and branch != 'HEAD':
            scopes.append(lambda ref: ref == f"refs/heads/{branch}"
                          or (ref.startswith('refs/remotes/') and ref.split('/', 3)[3:] == [branch]))
        defaults = _default_branch_refs(repo)
        scopes.append(lambda ref: ref in defaults)
        for matches in scopes:
            chosen = sorted(c for c in candidates if any(matches(ref) for ref in refs[c]))
            if chosen:
                return chosen[0]
        return sorted(candidates)[0]


def _containing_refs(repo: Path, commit: str) -> list[str]:
    out = _git(repo, 'for-each-ref', '--format=%(refname)', '--contains', commit, 'refs/heads', 'refs/remotes').stdout
    return [ref for ref in out.splitlines() if ref and not ref.endswith('/HEAD')]


def _default_branch_refs(repo: Path) -> set[str]:
    out = _git(repo, 'for-each-ref', '--format=%(refname) %(symref)', 'refs/remotes').stdout
    defaults = {symref for ref, _, symref in (line.partition(' ') for line in out.splitlines())
                if ref.endswith('/HEAD') and symref}
    if defaults:
        return defaults
    out = _git(repo, 'for-each-ref', '--format=%(refname)', 'refs/heads/main', 'refs/heads/master').stdout
    return set(out.split())


def resolve_stamp_file(path: Path, resolver: Resolver) -> Resolution:
    stamp = parse_stamp(read_stamp_bytes(path))
    if stamp is None:
        raise StampError("names no commit")
    return resolver.resolve(stamp)


def _value(data: bytes, key: str, value: bytes) -> re.Match:
    matches = list(re.finditer(b'"' + key.encode('ascii') + rb'"\s*:\s*' + value, data))
    if len(matches) != 1:
        raise StampError(f"cannot find the {key} value to rewrite")
    return matches[0]


def remapped_bytes(data: bytes, path: Path, resolver: Resolver) -> Optional[tuple[bytes, Remap]]:
    stamp = parse_stamp(data)
    if stamp is None:
        return None
    resolution = resolver.resolve(stamp)
    commit = _value(data, 'commit', rb'"([^"\\]*)"')
    if commit.group(1).decode('utf-8') != stamp['commit']:
        raise StampError("cannot find the commit value to rewrite")

    expected = dict(stamp, commit=resolution.commit)
    if resolution.commit != stamp['commit']:
        new = data[:commit.start(1)] + resolution.commit.encode('ascii') + data[commit.end(1):]
        added = []
    else:
        added = [key for key in ('patchId', 'sourceHash') if key not in stamp]
        if not added:
            return None
        repo = resolver.repo_path(stamp)
        computed = {'patchId': lambda: patch_id(repo, resolution.commit),
                    'sourceHash': lambda: source_hash(repo, resolution.commit)}
        inserted = ''.join(f', "{key}": {json.dumps(expected.setdefault(key, computed[key]()))}' for key in added)
        after = commit if added[0] == 'patchId' else _value(data, 'patchId', rb'("[^"\\]*"|null)')
        new = data[:after.end()] + inserted.encode('ascii') + data[after.end():]
    if json.loads(new.decode('utf-8')) != expected:
        raise StampError("rewriting the stamp would change other fields")
    return new, Remap(path, stamp['commit'], resolution.commit, added)


def install_lock_path(stamp_path: Path) -> Path:
    return stamp_path.absolute().parent.parent.parent / LOCK_NAME


def _locked(lock_path: Path):
    if fcntl is None:
        return None
    try:
        fd = os.open(lock_path, os.O_RDWR)
    except FileNotFoundError:
        return None
    deadline = time.monotonic() + LOCK_TIMEOUT
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            if time.monotonic() >= deadline:
                os.close(fd)
                raise StampError(f"timed out after {LOCK_TIMEOUT:.0f}s waiting for {lock_path}")
            lock_wait(LOCK_POLL)


def remap_stamp_file(path: Path, resolver: Resolver) -> Optional[Remap]:
    data = read_stamp_bytes(path)
    if remapped_bytes(data, path, resolver) is None:
        return None
    try:
        fd = _locked(install_lock_path(path))
    except OSError as e:
        raise StampError(f"cannot open {install_lock_path(path)}: {e.strerror or e}")
    try:
        try:
            times = os.stat(path)
        except OSError as e:
            raise StampError(f"cannot read: {e.strerror or e}")
        data = read_stamp_bytes(path)
        result = remapped_bytes(data, path, resolver)
        if result is None:
            return None
        new, remap = result
        try:
            with open(path, 'r+b') as f:
                f.write(new)
                f.truncate()
            # The install keeps only game-written files newer than .build-stamp.json, so the stamp's mtime must not move.
            os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns))
        except OSError as e:
            raise StampError(f"cannot write: {e.strerror or e}")
        return remap
    finally:
        if fd is not None:
            os.close(fd)


def find_stamps(paths: list[Path]) -> list[tuple[Path, Optional[str]]]:
    found: list[tuple[Path, Optional[str]]] = []
    for path in paths:
        if path.is_file():
            found.append((path, None))
        elif path.is_dir():
            for root, dirs, files in os.walk(path):
                dirs.sort()
                found.extend((Path(root) / name, None) for name in sorted(files) if name in STAMP_NAMES)
        else:
            found.append((path, "no such file or directory"))
    return found
