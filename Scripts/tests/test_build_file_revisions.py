"""The build-file revision record and the Revision: comments it checks."""
import hashlib
import shutil
import subprocess
from pathlib import Path
from typing import Optional

import pytest

from broforce_tools.sync import REVISION_RECORD, SYNCED_FILES, read_revision, revision_record_problems

REPO_ROOT = Path(__file__).parent.parent.parent

TARGETS = 'Scripts/BroforceModBuild.targets'


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def templates(tmp_path):
    """A copy of the five synced files and the revision record; returns its root."""
    root = tmp_path / "templates"
    for f in SYNCED_FILES:
        (root / f.templates).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO_ROOT / f.templates, root / f.templates)
    shutil.copyfile(REPO_ROOT / REVISION_RECORD, root / REVISION_RECORD)
    return root


def _append_record(root: Path, line: str) -> None:
    with open(root / REVISION_RECORD, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def _only_problem_naming(problems, name):
    assert len(problems) == 1, problems
    assert name in problems[0]
    return problems[0]


def test_the_repo_record_matches_the_synced_files():
    assert revision_record_problems(REPO_ROOT) == []


def test_the_copied_record_passes(templates):
    assert revision_record_problems(templates) == []


def test_content_edited_without_a_new_revision_fails(templates):
    with open(templates / TARGETS, 'a', encoding='utf-8') as f:
        f.write('<!-- an edit -->\n')
    problem = _only_problem_naming(revision_record_problems(templates), TARGETS)
    assert 'hash' in problem


def test_a_raised_revision_without_an_entry_fails(templates):
    path = templates / '.editorconfig'
    path.write_text(path.read_text().replace('# Revision: 1', '# Revision: 2', 1))
    problem = _only_problem_naming(revision_record_problems(templates), '.editorconfig')
    assert 'revision 2' in problem


def test_a_raised_revision_with_its_entry_passes(templates):
    path = templates / '.editorconfig'
    path.write_text(path.read_text().replace('# Revision: 1', '# Revision: 2', 1))
    _append_record(templates, f".editorconfig 2 {_sha256(path)}")
    assert revision_record_problems(templates) == []


def test_a_revision_not_above_the_previous_entry_fails(templates):
    _append_record(templates, f".editorconfig 1 {_sha256(templates / '.editorconfig')}")
    problem = _only_problem_naming(revision_record_problems(templates), '.editorconfig')
    assert 'not above' in problem


def test_a_file_with_no_entry_fails(templates):
    record = templates / REVISION_RECORD
    lines = record.read_text().splitlines(keepends=True)
    record.write_text(''.join(line for line in lines if not line.startswith('Scripts/Makefile.common ')))
    _only_problem_naming(revision_record_problems(templates), 'Scripts/Makefile.common')


def test_an_entry_for_an_unknown_file_fails(templates):
    _append_record(templates, f"Scripts/Other.targets 1 {'0' * 64}")
    _only_problem_naming(revision_record_problems(templates), 'Scripts/Other.targets')


@pytest.mark.parametrize('content, revision', [
    ('<Project>\n</Project>\n', 0),
    ('<?xml version="1.0" encoding="utf-8"?>\n<!-- Revision: 7 -->\n<Project />\n', 7),
    ('# Makefile.common\n# Revision: 12\n', 12),
    ('  <!--Revision:3-->\n# Revision: 4\n', 3),
])
def test_read_revision(tmp_path, content, revision):
    path = tmp_path / 'file'
    path.write_text(content)
    assert read_revision(path) == revision


def test_read_revision_skips_a_byte_order_mark(tmp_path):
    path = tmp_path / 'file'
    path.write_bytes(b'\xef\xbb\xbf<!-- Revision: 5 -->\n<Project />\n')
    assert read_revision(path) == 5


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True)


def _entries(text: str) -> list:
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith('#')]


def _landing_ref(repo_root: Path) -> Optional[str]:
    for ref in ('master', 'origin/master'):
        if _git(repo_root, 'rev-parse', '--verify', '--quiet', f'{ref}^{{commit}}').returncode == 0:
            return ref
    return None


def landed_entry_violations(repo_root: Path, ref: str) -> list:
    """One message per entry recorded at or before HEAD's merge base with ref that the working copy's record lacks."""
    merge_base = _git(repo_root, 'merge-base', 'HEAD', ref)
    if merge_base.returncode != 0:
        pytest.skip(f"HEAD has no merge base with {ref}")
    base = merge_base.stdout.strip()
    log = _git(repo_root, 'log', '--reverse', '--format=%H', base, '--', REVISION_RECORD)
    assert log.returncode == 0, log.stderr
    landed = {}
    for commit in log.stdout.split():
        shown = _git(repo_root, 'show', f'{commit}:{REVISION_RECORD}')
        if shown.returncode == 0:
            for entry in _entries(shown.stdout):
                landed.setdefault(entry, commit)
    record = repo_root / REVISION_RECORD
    current = set(_entries(record.read_text(encoding='utf-8'))) if record.is_file() else set()
    return [f"{REVISION_RECORD} lacks {entry!r}, landed on {ref} in commit {commit} (merge base {base})"
            for entry, commit in landed.items() if entry not in current]


def test_landed_entries_are_kept():
    if shutil.which('git') is None:
        pytest.skip('git is not on PATH')
    if _git(REPO_ROOT, 'rev-parse', '--is-inside-work-tree').stdout.strip() != 'true':
        pytest.skip(f"{REPO_ROOT} is not a git work tree")
    ref = _landing_ref(REPO_ROOT)
    if ref is None:
        pytest.skip('neither master nor origin/master exists')
    assert landed_entry_violations(REPO_ROOT, ref) == []


ENTRY_1 = f".editorconfig 1 {'a' * 64}"
ENTRY_2 = f".editorconfig 2 {'b' * 64}"


def _commit(repo: Path, message: str) -> str:
    _git(repo, 'add', '-A')
    result = _git(repo, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m', message)
    assert result.returncode == 0, result.stderr
    return _git(repo, 'rev-parse', 'HEAD').stdout.strip()


def _write_record(repo: Path, *entries: str) -> None:
    (repo / REVISION_RECORD).write_text('# format\n' + ''.join(e + '\n' for e in entries))


@pytest.fixture
def record_repo(tmp_path):
    """A git repo whose master holds one commit with a two-entry revision record; returns its root."""
    if shutil.which('git') is None:
        pytest.skip('git is not on PATH')
    repo = tmp_path / 'repo'
    (repo / 'Scripts').mkdir(parents=True)
    _write_record(repo, ENTRY_1, ENTRY_2)
    _git(repo, 'init', '-q', '-b', 'master')
    _commit(repo, 'record')
    return repo


def test_the_landing_ref_falls_back_to_origin_master(record_repo):
    _git(record_repo, 'update-ref', 'refs/remotes/origin/master', 'HEAD')
    _git(record_repo, 'branch', '-q', '-m', 'master', 'main')
    assert _landing_ref(record_repo) == 'origin/master'


def test_a_hash_changed_in_place_on_master_fails(record_repo):
    first = _git(record_repo, 'rev-parse', 'HEAD').stdout.strip()
    _write_record(record_repo, f".editorconfig 1 {'d' * 64}", ENTRY_2)
    _commit(record_repo, 'fix a hash in place')
    violations = landed_entry_violations(record_repo, 'master')
    assert len(violations) == 1 and ENTRY_1 in violations[0] and first in violations[0]


def test_a_dropped_landed_entry_fails(record_repo):
    _write_record(record_repo, ENTRY_1)
    violations = landed_entry_violations(record_repo, 'master')
    assert len(violations) == 1 and ENTRY_2 in violations[0]


def test_a_violation_names_the_commit_that_introduced_the_entry(record_repo):
    introduced = _git(record_repo, 'rev-parse', 'HEAD').stdout.strip()
    _write_record(record_repo, ENTRY_1, ENTRY_2, f".editorconfig 3 {'c' * 64}")
    later = _commit(record_repo, 'bump')
    _write_record(record_repo, ENTRY_2, f".editorconfig 3 {'c' * 64}")
    violations = landed_entry_violations(record_repo, 'master')
    assert len(violations) == 1
    assert f"in commit {introduced} " in violations[0] and f"in commit {later} " not in violations[0]


def test_a_branch_may_rewrite_its_own_unlanded_entry(record_repo):
    _git(record_repo, 'checkout', '-q', '-b', 'feature')
    _write_record(record_repo, ENTRY_1, ENTRY_2, f".editorconfig 3 {'c' * 64}")
    _commit(record_repo, 'bump')
    _write_record(record_repo, ENTRY_1, ENTRY_2, f".editorconfig 3 {'e' * 64}")
    _commit(record_repo, 'fix the bump')
    assert landed_entry_violations(record_repo, 'master') == []


LANDED_LATER = f"Scripts/Makefile.common 1 {'f' * 64}"


@pytest.fixture
def stale_branch(record_repo):
    """record_repo checked out on a branch cut before master landed LANDED_LATER."""
    _git(record_repo, 'branch', '-q', 'stale')
    _write_record(record_repo, ENTRY_1, ENTRY_2, LANDED_LATER)
    _commit(record_repo, 'land an entry')
    _git(record_repo, 'checkout', '-q', 'stale')
    return record_repo


def test_a_branch_cut_before_an_entry_landed_passes(stale_branch):
    assert ENTRY_1 in (stale_branch / REVISION_RECORD).read_text()
    assert LANDED_LATER not in (stale_branch / REVISION_RECORD).read_text()
    assert landed_entry_violations(stale_branch, 'master') == []


@pytest.mark.parametrize('entries, lost', [
    ((f".editorconfig 1 {'d' * 64}", ENTRY_2), ENTRY_1),
    ((ENTRY_1,), ENTRY_2),
])
def test_a_stale_branch_still_keeps_the_entries_at_its_fork(stale_branch, entries, lost):
    _write_record(stale_branch, *entries)
    violations = landed_entry_violations(stale_branch, 'master')
    assert len(violations) == 1 and lost in violations[0]


MASTER_ENTRY = f"Scripts/Makefile.common 1 {'1' * 64}"
FEATURE_ENTRY = f"Scripts/BroforceMods.DotSettings 1 {'2' * 64}"


def _merge_master_into_feature(repo: Path, master_first: bool) -> None:
    """master and feature each append an entry; feature merges master, keeping both in the given order."""
    _git(repo, 'checkout', '-q', '-b', 'feature')
    _write_record(repo, ENTRY_1, ENTRY_2, FEATURE_ENTRY)
    _commit(repo, 'append on feature')
    _git(repo, 'checkout', '-q', 'master')
    _write_record(repo, ENTRY_1, ENTRY_2, MASTER_ENTRY)
    _commit(repo, 'append on master')
    _git(repo, 'checkout', '-q', 'feature')
    _git(repo, 'merge', '-q', '--no-edit', 'master')
    _write_record(repo, ENTRY_1, ENTRY_2, *((MASTER_ENTRY, FEATURE_ENTRY) if master_first else (FEATURE_ENTRY, MASTER_ENTRY)))
    _commit(repo, 'merge master')


def _squash_feature_into_master(repo: Path) -> None:
    _git(repo, 'checkout', '-q', 'master')
    squash = _git(repo, 'merge', '--squash', 'feature')
    assert squash.returncode == 0, squash.stderr
    _commit(repo, 'land feature')


@pytest.mark.parametrize('master_first', [True, False], ids=['master-first', 'branch-first'])
def test_concurrent_appends_pass_through_merge_and_squash_land(record_repo, master_first):
    _merge_master_into_feature(record_repo, master_first)
    assert landed_entry_violations(record_repo, 'master') == []
    _squash_feature_into_master(record_repo)
    assert landed_entry_violations(record_repo, 'master') == []


def test_every_synced_file_carries_a_revision():
    for f in SYNCED_FILES:
        assert read_revision(REPO_ROOT / f.templates) >= 1, f.templates
