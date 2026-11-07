"""The build files Broforce-Templates syncs into consumer repos: the file and consumer lists, revisions, and the sync.

Run as a script (python3 Scripts/src/broforce_tools/sync.py), it syncs the Templates checkout holding it into every
consumer repo.
"""
# Run with a bare python3: standard library only, no package-relative imports.
import argparse
import difflib
import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Mapping, NamedTuple, Optional, Tuple, Union


class SyncedFile(NamedTuple):
    templates: str
    consumer: str


SYNCED_FILES = (
    SyncedFile('Scripts/BroforceModBuild.targets', 'Scripts/BroforceModBuild.targets'),
    SyncedFile('Scripts/Makefile.common', 'Scripts/Makefile.common'),
    SyncedFile('Scripts/BroforceMods.DotSettings', 'Scripts/BroforceMods.DotSettings'),
    SyncedFile('Scripts/LocalBroforcePath.example.props', 'LocalBroforcePath.example.props'),
    SyncedFile('.editorconfig', '.editorconfig'),
)

# Directory names, under the repos root, of the repos that carry synced copies of the build files.
SYNCED_REPOS = (
    'BroforceMods',
    'Bro-Maker',
    'RocketLib',
    'Rogueforce',
    'Mods-Broforce',
    'VojkanBroforceMods',
    'CustomBros',
)

REVISION_RECORD = 'Scripts/build-file-revisions.txt'

_REVISION_RE = re.compile(r'^\s*(?:#|<!--)\s*Revision:\s*(\d+)\b')


def read_revision(path: Union[str, Path]) -> int:
    """The number in the file's first `Revision:` comment line, or 0 when it has none."""
    with open(path, encoding='utf-8-sig', errors='replace') as f:
        for line in f:
            match = _REVISION_RE.match(line)
            if match:
                return int(match.group(1))
    return 0


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def revision_record_problems(templates_root: Union[str, Path]) -> List[str]:
    """Every way the revision record disagrees with itself or with the synced files; empty when it is sound."""
    root = Path(templates_root)
    record = root / REVISION_RECORD
    try:
        lines = record.read_text(encoding='utf-8').splitlines()
    except OSError as e:
        return [f"{REVISION_RECORD}: cannot be read ({e.strerror or e})"]

    known = {f.templates for f in SYNCED_FILES}
    entries = {name: [] for name in known}
    problems = []
    for number, line in enumerate(lines, 1):
        text = line.strip()
        if not text or text.startswith('#'):
            continue
        fields = text.split()
        if len(fields) != 3 or not fields[1].isdigit() or not re.fullmatch(r'[0-9a-f]{64}', fields[2]):
            problems.append(f"{REVISION_RECORD} line {number}: not '<file> <revision> <sha256>': {text}")
            continue
        name, revision, digest = fields[0], int(fields[1]), fields[2]
        if name not in known:
            problems.append(f"{REVISION_RECORD} line {number}: {name} is not a synced file")
            continue
        entries[name].append((number, revision, digest))

    for f in SYNCED_FILES:
        rows = entries[f.templates]
        if not rows:
            problems.append(f"{f.templates}: has no entry in {REVISION_RECORD}")
            continue
        for (prev_line, prev_rev, _), (line_no, rev, _) in zip(rows, rows[1:]):
            if rev <= prev_rev:
                problems.append(f"{f.templates}: revision {rev} on line {line_no} of {REVISION_RECORD} "
                                f"is not above revision {prev_rev} on line {prev_line}")
        path = root / f.templates
        try:
            current = read_revision(path)
            digest = _sha256(path)
        except OSError as e:
            problems.append(f"{f.templates}: cannot be read ({e.strerror or e})")
            continue
        last_line, last_rev, last_digest = rows[-1]
        if last_rev != current:
            problems.append(f"{f.templates}: carries revision {current}, but its last entry in {REVISION_RECORD} "
                            f"(line {last_line}) is revision {last_rev}")
        elif last_digest != digest:
            problems.append(f"{f.templates}: content differs from the hash recorded for revision {last_rev} "
                            f"(line {last_line} of {REVISION_RECORD}); raise its Revision: comment and append an entry")
    return problems


# The revision rule's verdicts on a target's copy of a synced file.
MISSING = 'missing'      # the target has no copy, and none is created
UNCHANGED = 'unchanged'  # the copy matches the source
BEHIND = 'behind'        # the source's revision is higher: the copy is written
NEWER = 'newer'          # the copy's revision is higher: it is left
EDITED = 'edited'        # same revision, other content: it is left unless overwriting
# The verdicts on a copy needing a sync: --check fails on them, and the worktree report lists them.
NEEDS_SYNC = (BEHIND, EDITED)


class FileResult(NamedTuple):
    file: SyncedFile
    source: Path
    target: Path
    status: str
    source_revision: int
    target_revision: int
    wanted: bool  # the revision rule writes this copy; a refusal can still stop it

    @property
    def needs_sync(self) -> bool:
        return self.status in NEEDS_SYNC

    @property
    def differs(self) -> bool:
        return self.status in (BEHIND, NEWER, EDITED)


class SyncResult(NamedTuple):
    target: Path
    files: List[FileResult]
    refusal: str  # why the target is refused, '' when it isn't
    forced: bool  # a refusal was overridden
    other_worktrees: List[Tuple[str, List[str]]]  # each other worktree of the target and its copies needing a sync

    @property
    def refused(self) -> bool:
        return bool(self.refusal) and not self.forced

    @property
    def written(self) -> List[FileResult]:
        """The copies written, or in a dry run the ones that would be."""
        return [] if self.refused else [r for r in self.files if r.wanted]


def canonical_sources(templates_root: Union[str, Path]) -> Dict[SyncedFile, Path]:
    """Each synced file's copy in a Broforce-Templates checkout."""
    root = Path(templates_root)
    return {f: root / f.templates for f in SYNCED_FILES}


def compare(source: Union[str, Path], target: Union[str, Path]) -> Tuple[str, int, int]:
    """The revision rule's verdict on target's copy of source, with the source's and the target's revisions."""
    source, target = Path(source), Path(target)
    source_revision = read_revision(source)
    if not target.is_file():
        return MISSING, source_revision, 0
    target_revision = read_revision(target)
    if source.read_bytes() == target.read_bytes():
        status = UNCHANGED
    elif source_revision > target_revision:
        status = BEHIND
    elif target_revision > source_revision:
        status = NEWER
    else:
        status = EDITED
    return status, source_revision, target_revision


def _git_out(directory: Union[str, Path], *args: str) -> str:
    """git's stdout, or '' when it fails or isn't on PATH."""
    try:
        result = subprocess.run(['git', '-C', str(directory), *args], capture_output=True, text=True,
                                encoding='utf-8', errors='replace')
    except OSError:
        return ''
    return result.stdout if result.returncode == 0 else ''


def is_git_work_tree(directory: Union[str, Path]) -> bool:
    """Whether directory is inside a git work tree; False when git isn't on PATH."""
    return _git_out(directory, 'rev-parse', '--is-inside-work-tree').strip() == 'true'


def guard_refusal(target: Union[str, Path], paths: List[str], check_branch: bool) -> str:
    """Why target must not be written: uncommitted edits to any of paths, and with check_branch a checkout off
    origin/HEAD's branch. '' when nothing refuses it."""
    reasons = []
    dirty = [line[3:] for line in _git_out(target, 'status', '--porcelain', '--', *paths).splitlines() if line]
    if dirty:
        reasons.append(f"uncommitted changes to {' '.join(dirty)}")
    if check_branch:
        default = _git_out(target, 'symbolic-ref', '-q', '--short', 'refs/remotes/origin/HEAD').strip()
        if default.startswith('origin/'):
            default = default[len('origin/'):]
        branch = _git_out(target, 'symbolic-ref', '-q', '--short', 'HEAD').strip() or 'a detached HEAD'
        if default and branch != default:
            reasons.append(f"on {branch}, not the default branch {default} "
                           f"(sync a worktree cut from {default} with --repo-path)")
    return '; '.join(reasons)


def other_worktrees(target: Union[str, Path], sources: Mapping[SyncedFile, Path]) -> List[Tuple[str, List[str]]]:
    """target's other git worktrees whose copies need a sync by the revision rule, each with those copies."""
    this = os.path.realpath(target)
    found = []
    for line in _git_out(target, 'worktree', 'list', '--porcelain').splitlines():
        if not line.startswith('worktree '):
            continue
        worktree = line[len('worktree '):]
        if not os.path.isdir(worktree) or os.path.realpath(worktree) == this:
            continue
        stale = [f.consumer for f, source in sources.items()
                 if compare(source, Path(worktree) / f.consumer)[0] in NEEDS_SYNC]
        if stale:
            found.append((worktree, stale))
    return found


def sync_tree(sources: Mapping[SyncedFile, Union[str, Path]], target_root: Union[str, Path], *,
              dry_run: bool = False, overwrite: bool = False, force: bool = False,
              check_branch: bool = False, report_worktrees: bool = False) -> SyncResult:
    """Sync each source into its consumer path under target_root by the revision rule.

    Only copies the target already has are written. When a copy would be written, a git work tree with
    uncommitted edits to such a copy, or with check_branch one off origin/HEAD's branch, is refused and nothing
    is written, unless force. report_worktrees fills other_worktrees. OSError from a copy propagates.
    """
    target_root = Path(target_root)
    files = []
    for synced, source in sources.items():
        source = Path(source)
        target = target_root / synced.consumer
        status, source_revision, target_revision = compare(source, target)
        wanted = status == BEHIND or (status == EDITED and overwrite)
        files.append(FileResult(synced, source, target, status, source_revision, target_revision, wanted))

    git = is_git_work_tree(target_root)
    writing = [r.file.consumer for r in files if r.wanted]
    refusal = guard_refusal(target_root, writing, check_branch) if writing and git else ''
    result = SyncResult(target_root, files, refusal, bool(refusal) and force,
                        other_worktrees(target_root, sources) if git and report_worktrees else [])
    if not dry_run:
        for r in result.written:
            shutil.copyfile(r.source, r.target)
    return result


def result_line(word: str, text: str) -> str:
    return f"  {word:<13} {text}"


def file_line(result: FileResult, *, dry_run: bool, refused: bool, source_label: str = 'the source',
              hint: str = '') -> str:
    """The report line for one file. source_label names the source in the newer and edited texts, and hint
    is appended to the newer text."""
    rel = result.file.consumer
    if result.status in (MISSING, UNCHANGED):
        return result_line(result.status, rel)
    if result.wanted:
        return result_line('differs' if refused else 'would update' if dry_run else 'updated', rel)
    if result.status == NEWER:
        tail = f"; {hint}" if hint else ''
        return result_line(NEWER, f"{rel} (revision {result.target_revision}, above {source_label}'s "
                                  f"{result.source_revision}; left as it is{tail})")
    return result_line(EDITED, f"{rel} (same revision {result.target_revision} as {source_label}, other content; "
                               f"left as it is, --overwrite replaces it)")


def _diff_lines(path: Path) -> List[str]:
    lines = re.findall(r'[^\n]*\n|[^\n]+$', path.read_text(encoding='utf-8', errors='replace'))
    if lines and not lines[-1].endswith('\n'):
        lines[-1] += '\n\\ No newline at end of file\n'
    return lines


def unified_diff(result: FileResult) -> str:
    """What writing the source over the target's copy changes, as a unified diff."""
    return ''.join(difflib.unified_diff(_diff_lines(result.target), _diff_lines(result.source),
                                        fromfile=str(result.target), tofile=str(result.source)))


# ---------------------------------------------------------------- command line

_DESCRIPTION = """\
Propagate the canonical build files in this Broforce-Templates checkout to the
synced repos that carry copies of them."""

_EPILOG = """\
Synced files, each at a fixed location in every synced repo; the canonical copy
is at the same path in Broforce-Templates, except LocalBroforcePath.example.props,
which is canonical in Scripts/:
{files}

Synced repos, under the repos root holding Broforce-Templates:
  {repos}

Revisions: each synced file carries a "Revision: <n>" comment, 0 when it has
none. A copy at a lower revision than canonical is written. One at a higher
revision is reported and left. One at the same revision with other content is
reported and left unless --overwrite.

A file that does not exist in a synced repo is reported as "missing" and is never
created. A synced repo that is not checked out is reported as "absent" and skipped.

Guard: when the run would write a copy into a git checkout, the checkout is
refused, and nothing is written to it, when such a copy has uncommitted changes,
or when it is the repo's shared checkout (no --repo-path) and is on a branch
other than origin/HEAD's. A refused repo makes the run exit 1; --dry-run and
--check report "would refuse". The repo's other git worktrees are never written;
those holding copies that need a sync are listed. Neither affects the --check
exit status."""


def _parse_args(argv: Optional[List[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog='sync.py', description=_DESCRIPTION, formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=_EPILOG.format(files='\n'.join(f"  {f.consumer}" for f in SYNCED_FILES),
                              repos=' '.join(SYNCED_REPOS)))
    parser.add_argument('-n', '--dry-run', action='store_true',
                        help="report what would change and print a unified diff for each differing file; "
                             "writes nothing and exits 0")
    parser.add_argument('--check', action='store_true',
                        help="like --dry-run without diffs; exits 1 if any existing copy is at a lower revision "
                             "than canonical, or at the same revision with other content")
    parser.add_argument('-f', '--force', action='store_true', help="write into a checkout the guard would refuse")
    parser.add_argument('--overwrite', action='store_true',
                        help="also write copies at canonical's revision whose content differs")
    parser.add_argument('-r', '--repo', dest='picks', action='append', type=lambda v: ('repo', v), metavar='NAME',
                        help="restrict the sync to synced repo NAME; repeatable")
    parser.add_argument('-p', '--repo-path', dest='picks', action='append', type=lambda v: ('path', v),
                        metavar='NAME=PATH',
                        help="sync repo NAME at directory PATH instead of its usual location, and select it as "
                             "--repo NAME does; repeatable, once per repo. Use it to sync into a git worktree of "
                             "a synced repo whose shared checkout is on another branch")
    return parser.parse_args(argv)


def _die(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
    sys.exit(1)


def _require_synced_repo(repo: str) -> None:
    if repo not in SYNCED_REPOS:
        print(f"error: unknown repo: {repo}", file=sys.stderr)
        print(f"known synced repos: {' '.join(SYNCED_REPOS)}", file=sys.stderr)
        sys.exit(1)


def _script_path() -> str:
    """This script's path with symlinks unresolved: a relative argv[0] joins onto $PWD, the logical cwd, not getcwd()."""
    script = sys.argv[0]
    pwd = os.environ.get('PWD')
    if not os.path.isabs(script) and pwd and os.path.isabs(pwd):
        try:
            if os.path.samefile(pwd, os.getcwd()):
                return os.path.normpath(os.path.join(pwd, script))
        except OSError:
            pass
    return os.path.abspath(__file__)


def main(argv: Optional[List[str]] = None) -> int:
    args = _parse_args(argv)
    scripts_dir = os.path.dirname(os.path.dirname(os.path.dirname(_script_path())))
    templates_root = os.path.dirname(scripts_dir)
    repos_dir = os.path.dirname(templates_root)
    if os.path.basename(repos_dir) == '.worktrees':
        repos_dir = os.path.dirname(os.path.dirname(repos_dir))

    selected: List[str] = []
    overrides: Dict[str, str] = {}
    for kind, value in args.picks or []:
        if kind == 'path':
            name, sep, path = value.partition('=')
            if not sep or not name or not path:
                _die(f"--repo-path expects NAME=PATH, got: {value}")
            _require_synced_repo(name)
            if name in overrides:
                _die(f"--repo-path given twice for {name}")
            if not os.path.isdir(path):
                _die(f"--repo-path directory does not exist: {path}")
            overrides[name] = path
            value = name
        if value not in selected:
            selected.append(value)
    for repo in selected:
        _require_synced_repo(repo)

    dry_run = args.dry_run or args.check
    show_diff = args.dry_run and not args.check
    sources = canonical_sources(templates_root)
    for path in sources.values():
        if not path.is_file():
            _die(f"canonical file missing: {path}")

    def label_for(repo: str) -> str:
        return f"{repo} ({overrides[repo]})" if repo in overrides else repo

    targets = selected or list(SYNCED_REPOS)
    print("Syncing build files from Broforce-Templates...")
    print(f"  canonical: {scripts_dir}")
    print(f"  repos:     {repos_dir}")
    if selected:
        print(f"  limited to: {' '.join(selected)}")
    for repo in targets:
        if repo in overrides:
            print(f"  path override: {repo} -> {overrides[repo]}")
    if args.check:
        print("  (check mode - nothing will be written)")
    elif dry_run:
        print("  (dry run - nothing will be written)")
    print()

    present: List[Tuple[str, str, SyncResult]] = []
    absent: List[str] = []
    refused: List[str] = []
    stale_worktrees = 0
    for repo in targets:
        repo_dir = overrides.get(repo, os.path.join(repos_dir, repo))
        print(label_for(repo))
        if not os.path.isdir(repo_dir):
            print(result_line('absent', f"no such directory: {repo_dir}"))
            print()
            absent.append(repo)
            continue
        try:
            result = sync_tree(sources, repo_dir, dry_run=dry_run, overwrite=args.overwrite, force=args.force,
                               check_branch=repo not in overrides, report_worktrees=True)
        except OSError as e:
            _die(f"failed to sync {repo_dir}: {e}")
        present.append((repo, repo_dir, result))

        if result.forced:
            print(result_line('forced', result.refusal))
        elif result.refused:
            refused.append(repo)
            if dry_run:
                print(result_line('would refuse', result.refusal))
            else:
                print(result_line('refused', f"{result.refusal}; nothing written (--force overrides)"))
        for r in result.files:
            print(file_line(r, dry_run=dry_run, refused=result.refused, source_label='canonical'))
            if show_diff and r.differs:
                sys.stdout.write(unified_diff(r))
        for worktree, stale in result.other_worktrees:
            print(result_line('worktree', f"{worktree} differs: {' '.join(stale)} (not synced)"))
        stale_worktrees += len(result.other_worktrees)
        print()

    print("Summary:")
    for repo, repo_dir, result in present:
        written = result.written
        tally = {status: sum(1 for r in result.files if r.status == status and not r.wanted)
                 for status in (UNCHANGED, MISSING, NEWER, EDITED)}
        line = f"  {label_for(repo)}: {len(written)} {'would update' if dry_run else 'updated'}, " \
               f"{tally[UNCHANGED]} unchanged"
        for status in (MISSING, NEWER, EDITED):
            if tally[status]:
                line += f", {tally[status]} {status}"
        print(line)
        if not dry_run and written:
            if is_git_work_tree(repo_dir):
                status_out = _git_out(repo_dir, 'status', '--short', '--', *[r.file.consumer for r in written])
                for status_line in status_out.rstrip('\n').splitlines() or ['(git reports no changes)']:
                    print(f"    {status_line}")
            else:
                print("    (not a git repository)")
    for repo in absent:
        print(f"  {repo}: absent")
    for repo in refused:
        print(f"  {label_for(repo)}: {'would refuse' if dry_run else 'refused'}, nothing written")
    if stale_worktrees:
        print(f"  {stale_worktrees} other worktree(s) differ from canonical (listed above, not synced)")

    print()
    if not dry_run and refused:
        print(f"Sync incomplete: {len(refused)} repo(s) refused.")
        return 1
    if args.check:
        files = [r for _, _, result in present for r in result.files]
        if any(r.needs_sync for r in files):
            print("Check failed: copies differ from canonical.")
            return 1
        if any(r.status == NEWER for r in files):
            print("Check passed: every existing copy matches canonical or carries a higher revision.")
        else:
            print("Check passed: all existing copies match canonical.")
        return 0
    print("Done.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
