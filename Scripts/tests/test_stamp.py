"""bt stamp resolve, remap and reconcile: finding the copy of the commit an installed build stamp names, with the
same code, and keeping the commits installed stamps name pinned."""
import importlib
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from typer.testing import CliRunner

from broforce_tools import stamp
from broforce_tools.cli import app

runner = CliRunner()
TARGETS = Path(__file__).parent.parent / "BroforceModBuild.targets"

SOURCE_HASH_SHELL = (
    'git -C "$D" rev-parse --verify -q HEAD >/dev/null 2>&1 && '
    'git -C "$D" -c core.quotePath=true ls-tree -r --full-tree HEAD 2>/dev/null | '
    'awk \'BEGIN { FS = sprintf("%c", 9) } $2 != "Scripts/BroforceModBuild.targets" && '
    '$2 != "Scripts/Makefile.common" && $2 != "Scripts/BroforceMods.DotSettings" && '
    '$2 != "LocalBroforcePath.example.props" && $2 != ".editorconfig"\' | '
    'git -C "$D" hash-object --stdin 2>/dev/null'
)


@pytest.fixture
def repos(tmp_path, monkeypatch):
    parent = tmp_path / "repos"
    parent.mkdir()
    monkeypatch.setenv("BROFORCE_REPOS_PARENT", str(parent))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for var in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(var, "Tester")
    for var in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(var, "tester@example.com")
    monkeypatch.setenv("NO_COLOR", "1")
    return parent


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def commit(repo: Path, name: str, content: str, message: str) -> str:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(path.read_text() + content if path.exists() else content)
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def make_repo(repos: Path, name: str = "Mods") -> Path:
    repo = repos / name
    repo.mkdir()
    git(repo, "init", "-q", "-b", "master")
    (repo / "Scripts").mkdir()
    (repo / "Scripts" / "Makefile.common").write_text("# Revision: 1\n")
    (repo / ".editorconfig").write_text("root = true\n")
    commit(repo, "base.txt", "base\n", "Base")
    return repo


def patch_id(repo: Path, rev: str) -> str:
    diff = subprocess.run(["git", "-C", str(repo), "show", "--diff-merges=first-parent", "--format=", rev],
                          check=True, capture_output=True, text=True).stdout
    out = subprocess.run(["git", "patch-id", "--stable"], input=diff, check=True, capture_output=True,
                         text=True).stdout
    return out.split()[0]


def source_hash(repo: Path, rev: str) -> str:
    return stamp.source_hash(repo, git(repo, "rev-parse", rev))


def ids(repo: Path, rev: str) -> dict:
    return {"patchId": patch_id(repo, rev), "sourceHash": source_hash(repo, rev)}


def pick(repo: Path, branch: str, start: str, rev: str, message: str = None) -> str:
    git(repo, "checkout", "-q", "-B", branch, start)
    git(repo, "cherry-pick", "-x", rev)
    if message:
        git(repo, "commit", "-q", "--amend", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def prune(repo: Path, *gone: str) -> None:
    git(repo, "reflog", "expire", "--expire=now", "--all")
    git(repo, "gc", "-q", "--prune=now")
    for rev in gone:
        assert subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{rev}^{{commit}}"]).returncode != 0


@pytest.fixture
def scratch(repos):
    """A repo whose master is Base, and a commit X off Base that no branch holds."""
    repo = make_repo(repos)
    git(repo, "checkout", "-q", "-b", "scratch")
    original = commit(repo, "mod.cs", "x\n", "X")
    git(repo, "checkout", "-q", "master")
    git(repo, "branch", "-q", "-D", "scratch")
    return repo, original


@pytest.fixture
def folded(repos):
    """A feature commit rebased onto a master that changed only a synced build file, the original pruned."""
    repo = make_repo(repos)
    git(repo, "checkout", "-q", "-b", "feature")
    original = commit(repo, "mod.cs", "feature\n", "Feature")
    stored = ids(repo, original)
    git(repo, "checkout", "-q", "master")
    commit(repo, "Scripts/Makefile.common", "# Revision: 2\n", "Sync build files")
    git(repo, "checkout", "-q", "feature")
    git(repo, "rebase", "-q", "master")
    copy = git(repo, "rev-parse", "feature")
    prune(repo, original)
    return repo, original, copy, stored


def stamp_text(repo: str = "Mods", branch="feature", commit=None, **extra) -> str:
    fields = {"buildId": "0b6c4e1a-1111-2222-3333-444455556666", "builtAt": "2026-11-09T10:00:00.0000000Z",
              "session": None, "project": "Some Mod", "installTarget": "stage", "repo": repo, "branch": branch,
              "commit": commit}
    fields.update(extra)
    fields["dirty"] = False
    return json.dumps(fields) + "\n"


def write_stamp(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def resolve(path: Path):
    return runner.invoke(app, ["stamp", "resolve", str(path)])


def assert_error(result, path: Path, *fragments: str):
    assert result.exit_code == 1, result.output
    assert result.stdout == ""
    assert f"Error: {path}: " in result.stderr
    for fragment in fragments:
        assert fragment in result.stderr


class TestSourceHash:
    def test_the_targets_run_the_pipeline_these_tests_check(self):
        execs = [e for e in ET.parse(TARGETS).getroot().iter("{http://schemas.microsoft.com/developer/msbuild/2003}Exec")
                 if any(o.get("PropertyName") == "_StampSourceHash" for o in e)]
        assert len(execs) == 1
        command = re.sub(r"%([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), execs[0].get("Command"))
        assert command == SOURCE_HASH_SHELL

    @pytest.mark.skipif(sys.platform == "win32", reason="the targets compute a source hash only on Linux")
    def test_bt_computes_what_the_targets_pipeline_computes(self, repos):
        repo = make_repo(repos)
        git(repo, "config", "core.quotePath", "false")
        for name in ("Scripts/BroforceModBuild.targets", "Scripts/BroforceMods.DotSettings",
                     "LocalBroforcePath.example.props", "Sub/Scripts/Makefile.common", "Mod One/Main.cs",
                     "Mod One/naïve\tname.txt"):
            commit(repo, name, "content\n", f"Add {name}")
        shell = subprocess.run(["sh", "-c", SOURCE_HASH_SHELL], env=dict(os.environ, D=str(repo)),
                               check=True, capture_output=True, text=True).stdout.strip()
        assert re.fullmatch(r"[0-9a-f]{40}", shell)
        assert source_hash(repo, "HEAD") == shell

    def test_only_the_synced_build_files_are_left_out(self, repos):
        repo = make_repo(repos)
        before = source_hash(repo, "HEAD")
        commit(repo, "Scripts/Makefile.common", "# Revision: 2\n", "Sync")
        commit(repo, ".editorconfig", "[*]\n", "Sync")
        assert source_hash(repo, "HEAD") == before
        commit(repo, "Sub/.editorconfig", "[*]\n", "Not synced")
        assert source_hash(repo, "HEAD") != before


class TestResolve:
    def test_a_commit_on_a_branch_resolves_to_itself(self, repos, tmp_path):
        repo = make_repo(repos)
        head = commit(repo, "mod.cs", "one\n", "One")
        path = write_stamp(tmp_path / ".build-stamp.json", stamp_text(branch="master", commit=head))
        result = resolve(path)
        assert result.exit_code == 0, result.output
        assert result.stdout == head + "\n"
        assert result.stderr == ""

    def test_a_present_off_branch_commit_resolves_to_itself_beside_a_same_patch_copy(self, scratch, tmp_path):
        repo, original = scratch
        pick(repo, "master", "master", original)
        path = write_stamp(tmp_path / ".build-stamp.json",
                           stamp_text(branch="master", commit=original, **ids(repo, original)))
        result = resolve(path)
        assert result.exit_code == 0, result.output
        assert result.stdout == original + "\n"

    def test_a_pruned_commit_resolves_to_a_copy_differing_only_in_a_synced_build_file(self, folded, tmp_path):
        repo, original, copy, stored = folded
        path = write_stamp(tmp_path / ".build-stamp.json", stamp_text(commit=original, **stored))
        result = resolve(path)
        assert result.exit_code == 0, result.output
        assert result.stdout == copy + "\n"
        assert f"{original} → {copy}" in result.stderr or f"{original} -> {copy}" in result.stderr

    def test_a_pruned_commit_whose_rebased_copy_differs_outside_the_build_files_fails(self, repos, tmp_path):
        repo = make_repo(repos)
        git(repo, "checkout", "-q", "-b", "feature")
        original = commit(repo, "mod.cs", "feature\n", "Feature")
        stored = ids(repo, original)
        git(repo, "checkout", "-q", "master")
        commit(repo, "other.cs", "other\n", "Other")
        git(repo, "checkout", "-q", "feature")
        git(repo, "rebase", "-q", "master")
        copy = git(repo, "rev-parse", "HEAD")
        prune(repo, original)
        assert patch_id(repo, copy) == stored["patchId"]

        path = write_stamp(tmp_path / ".build-stamp.json", stamp_text(commit=original, **stored))
        assert_error(resolve(path), path, "1 commit(s)", stored["sourceHash"], copy)

    @pytest.mark.parametrize("missing", ["patchId", "sourceHash"])
    def test_a_pruned_commit_needs_both_ids(self, folded, tmp_path, missing):
        repo, original, copy, stored = folded
        fields = {k: v for k, v in stored.items() if k != missing}
        path = write_stamp(tmp_path / ".build-stamp.json", stamp_text(commit=original, **fields))
        assert_error(resolve(path), path, "not in the repo", f"no {missing}")

    def test_a_pruned_merge_of_master_does_not_resolve_to_the_commit_it_merged(self, repos, tmp_path):
        repo = make_repo(repos)
        git(repo, "checkout", "-q", "-b", "feature")
        commit(repo, "mod.cs", "feature\n", "Feature")
        git(repo, "checkout", "-q", "master")
        moved = commit(repo, "other.cs", "other\n", "Master moved")
        git(repo, "checkout", "-q", "feature")
        git(repo, "merge", "-q", "--no-edit", "master")
        merge = git(repo, "rev-parse", "HEAD")
        stored = ids(repo, merge)
        git(repo, "rebase", "-q", "master")
        prune(repo, merge)
        assert stored["patchId"] == patch_id(repo, moved)

        path = write_stamp(tmp_path / ".build-stamp.json", stamp_text(commit=merge, **stored))
        assert_error(resolve(path), path, "1 commit(s)", moved)

    def test_a_pruned_merge_resolves_to_its_rewritten_copy_by_its_first_parent_diff(self, repos, tmp_path):
        repo = make_repo(repos)
        git(repo, "checkout", "-q", "-b", "feature")
        commit(repo, "mod.cs", "feature\n", "Feature")
        git(repo, "checkout", "-q", "master")
        commit(repo, "other.cs", "other\n", "Master moved")
        git(repo, "checkout", "-q", "feature")
        git(repo, "merge", "-q", "--no-edit", "master")
        merge = git(repo, "rev-parse", "HEAD")
        stored = ids(repo, merge)
        git(repo, "commit", "-q", "--amend", "-m", "Merge master, re-signed")
        copy = git(repo, "rev-parse", "HEAD")
        prune(repo, merge)

        path = write_stamp(tmp_path / ".build-stamp.json", stamp_text(commit=merge, **stored))
        result = resolve(path)
        assert result.exit_code == 0, result.output
        assert result.stdout == copy + "\n"

    def _copies(self, scratch, *branches):
        repo, original = scratch
        stored = ids(repo, original)
        copies = {branch: pick(repo, branch, "master", original, f"X on {branch}")
                  for branch in sorted(branches, key=lambda b: b == "master")}
        git(repo, "checkout", "-q", "master")
        prune(repo, original)
        return repo, original, stored, copies

    def test_same_code_copies_prefer_the_stamps_branch(self, scratch, tmp_path):
        repo, original, stored, copies = self._copies(scratch, "feature", "other", "master")
        git(repo, "update-ref", "refs/remotes/origin/feature", copies["feature"])
        git(repo, "branch", "-q", "-D", "feature")
        path = write_stamp(tmp_path / ".build-stamp.json", stamp_text(branch="feature", commit=original, **stored))
        result = resolve(path)
        assert result.exit_code == 0, result.output
        assert result.stdout == copies["feature"] + "\n"

    def test_same_code_copies_then_prefer_the_default_branch(self, scratch, tmp_path):
        repo, original, stored, copies = self._copies(scratch, "other", "another", "master")
        path = write_stamp(tmp_path / ".build-stamp.json", stamp_text(branch="gone", commit=original, **stored))
        result = resolve(path)
        assert result.exit_code == 0, result.output
        assert result.stdout == copies["master"] + "\n"

    def test_a_remotes_head_is_the_default_branch_before_local_master(self, scratch, tmp_path):
        repo, original, stored, copies = self._copies(scratch, "trunk", "master")
        git(repo, "update-ref", "refs/remotes/origin/trunk", copies["trunk"])
        git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
        git(repo, "branch", "-q", "-D", "trunk")
        path = write_stamp(tmp_path / ".build-stamp.json", stamp_text(branch="gone", commit=original, **stored))
        result = resolve(path)
        assert result.exit_code == 0, result.output
        assert result.stdout == copies["trunk"] + "\n"

    def test_same_code_copies_off_both_branches_resolve_to_the_lowest_sha(self, scratch, tmp_path):
        repo, original, stored, copies = self._copies(scratch, "one", "two")
        path = write_stamp(tmp_path / ".build-stamp.json", stamp_text(branch="gone", commit=original, **stored))
        result = resolve(path)
        assert result.exit_code == 0, result.output
        assert result.stdout == min(copies.values()) + "\n"

    def test_a_patch_id_no_branch_holds_is_an_error(self, scratch, tmp_path):
        repo, original = scratch
        stored = ids(repo, original)
        prune(repo, original)
        path = write_stamp(tmp_path / ".build-stamp.json", stamp_text(commit=original, **stored))
        assert_error(resolve(path), path, stored["patchId"], "no branch holds")

    @pytest.mark.parametrize("text", ["{}\n", "null\n", stamp_text(commit=None),
                                      json.dumps({"repo": "Mods", "branch": "master"})])
    def test_a_stamp_naming_no_commit_is_an_error(self, repos, tmp_path, text):
        make_repo(repos)
        path = write_stamp(tmp_path / ".build-stamp.replaced.json", text)
        assert_error(resolve(path), path, "names no commit")

    @pytest.mark.parametrize("text", ["{\"commit\": ", "[1, 2]", '{"commit": 5}'])
    def test_malformed_json_is_an_error(self, repos, tmp_path, text):
        path = write_stamp(tmp_path / ".build-stamp.json", text)
        assert_error(resolve(path), path)

    def test_an_unreadable_stamp_is_an_error(self, repos, tmp_path):
        path = tmp_path / "missing" / ".build-stamp.json"
        assert_error(resolve(path), path, "cannot read")

    def test_a_repo_missing_from_the_repos_parent_is_an_error(self, repos, tmp_path):
        path = write_stamp(tmp_path / ".build-stamp.json", stamp_text(repo="Elsewhere", commit="a" * 40))
        assert_error(resolve(path), path, "Elsewhere", str(repos))


def remap(*paths: Path):
    return runner.invoke(app, ["stamp", "remap", *map(str, paths)])


class TestRemap:
    def test_a_pruned_commit_is_rewritten_to_its_copy_in_place(self, folded, tmp_path):
        repo, original, copy, stored = folded
        root = tmp_path / "UMM"
        text = stamp_text(commit=original, **stored)
        path = write_stamp(root / "Mods" / "Some Mod" / ".build-stamp.json", text)
        inode = path.stat().st_ino

        result = remap(root)
        assert result.exit_code == 0, result.output
        assert path.read_text() == text.replace(original, copy)
        assert path.stat().st_ino == inode
        assert str(path) in result.stdout and copy in result.stdout

    def test_a_present_commit_keeps_it_and_gains_both_ids_after_it(self, scratch, tmp_path):
        repo, original = scratch
        text = stamp_text(commit=original)
        path = write_stamp(tmp_path / ".build-stamp.json", text)
        result = remap(path)
        assert result.exit_code == 0, result.output
        expected = ids(repo, original)
        assert path.read_text() == text.replace(
            f'"{original}"',
            f'"{original}", "patchId": "{expected["patchId"]}", "sourceHash": "{expected["sourceHash"]}"')
        assert "commit" not in result.stdout.replace(str(path), "")
        assert "patchId and sourceHash added" in result.stdout

    def test_a_stamp_holding_a_patch_id_gains_the_source_hash_after_it(self, scratch, tmp_path):
        repo, original = scratch
        expected = ids(repo, original)
        text = stamp_text(commit=original, patchId=expected["patchId"])
        path = write_stamp(tmp_path / ".build-stamp.json", text)
        assert remap(path).exit_code == 0
        assert path.read_text() == text.replace(
            f'"patchId": "{expected["patchId"]}"',
            f'"patchId": "{expected["patchId"]}", "sourceHash": "{expected["sourceHash"]}"')

    def test_a_current_stamp_is_left_untouched(self, repos, tmp_path):
        repo = make_repo(repos)
        head = commit(repo, "mod.cs", "one\n", "One")
        path = write_stamp(tmp_path / ".build-stamp.json", stamp_text(branch="master", commit=head, **ids(repo, head)))
        mtime = path.stat().st_mtime_ns
        result = remap(tmp_path)
        assert result.exit_code == 0, result.output
        assert result.stdout == ""
        assert path.stat().st_mtime_ns == mtime

    def test_the_rewrite_keeps_the_stamps_mtime(self, folded, tmp_path):
        repo, original, copy, stored = folded
        path = write_stamp(tmp_path / "UMM" / "Mods" / "M" / ".build-stamp.json",
                           stamp_text(commit=original, **stored))
        os.utime(path, ns=(1_600_000_000_123_456_789, 1_700_000_000_987_654_321))
        before = path.stat()
        assert remap(path).exit_code == 0
        assert path.stat().st_mtime_ns == before.st_mtime_ns
        assert copy in path.read_text()

    @pytest.mark.skipif(sys.platform == "win32",
                        reason="Windows' real-time scan reads the rewritten file after bt restores its access time")
    def test_the_rewrite_keeps_the_stamps_access_time(self, folded, tmp_path):
        repo, original, copy, stored = folded
        path = write_stamp(tmp_path / "UMM" / "Mods" / "M" / ".build-stamp.json",
                           stamp_text(commit=original, **stored))
        os.utime(path, ns=(1_600_000_000_123_456_789, 1_700_000_000_987_654_321))
        before = path.stat()
        assert remap(path).exit_code == 0
        assert path.stat().st_atime_ns == before.st_atime_ns

    def test_stamps_naming_no_commit_are_skipped_silently(self, repos, tmp_path):
        folder = tmp_path / "UMM" / "Mods" / "M"
        empty = write_stamp(folder / ".build-stamp.json", "{}\n")
        null = write_stamp(folder / ".build-stamp.replaced.json", "null\n")
        write_stamp(folder / "Info.json", "not json")
        result = remap(tmp_path / "UMM")
        assert result.exit_code == 0, result.output
        assert result.output == ""
        assert empty.read_text() == "{}\n" and null.read_text() == "null\n"

    def test_an_unresolvable_stamp_is_named_and_exits_1_after_the_rest(self, folded, tmp_path):
        repo, original, copy, stored = folded
        root = tmp_path / "UMM"
        bad = write_stamp(root / "BroMaker_Storage" / "Bro" / ".build-stamp.json",
                          stamp_text(repo="Elsewhere", commit="a" * 40))
        good = write_stamp(root / "Mods" / "M" / ".build-stamp.json", stamp_text(commit=original, **stored))
        bad_text = bad.read_text()

        result = remap(root, tmp_path / "nowhere")
        assert result.exit_code == 1
        assert f"Error: {bad}: " in result.stderr and "Elsewhere" in result.stderr
        assert f"Error: {tmp_path / 'nowhere'}: " in result.stderr
        assert bad.read_text() == bad_text
        assert copy in good.read_text()
        assert str(good) in result.stdout

    def test_the_copy_it_writes_is_pinned(self, folded, tmp_path):
        repo, original, copy, stored = folded
        path = write_stamp(tmp_path / "UMM" / "Mods" / "M" / ".build-stamp.json", stamp_text(commit=original, **stored))
        assert remap(path).exit_code == 0
        assert pins(repo) == {copy}

    def test_a_failed_pin_is_its_own_error_after_the_rewrite(self, folded, tmp_path, monkeypatch):
        repo, original, copy, stored = folded
        path = write_stamp(tmp_path / "UMM" / "Mods" / "M" / ".build-stamp.json", stamp_text(commit=original, **stored))
        real = stamp.subprocess.run

        def run(args, *a, **kw):
            if "update-ref" in args:
                return subprocess.CompletedProcess(args, 128, b"", b"fatal: cannot lock ref")
            return real(args, *a, **kw)

        monkeypatch.setattr(stamp.subprocess, "run", run)
        result = remap(path)
        assert result.exit_code == 1
        assert f"{path}: commit {original} " in result.stdout and copy in result.stdout
        assert f"Error: {path}: " in result.stderr and "cannot lock ref" in result.stderr
        assert copy in path.read_text()
        assert pins(repo) == set()

    def test_a_stamp_keeping_its_commit_pins_nothing(self, scratch, tmp_path):
        repo, original = scratch
        assert remap(write_stamp(tmp_path / ".build-stamp.json", stamp_text(commit=original))).exit_code == 0
        assert pins(repo) == set()

    def test_each_repos_index_is_built_once_per_run(self, folded, tmp_path, monkeypatch):
        repo, original, copy, stored = folded
        for name in ("A", "B", "C"):
            write_stamp(tmp_path / "UMM" / "Mods" / name / ".build-stamp.json", stamp_text(commit=original, **stored))
        calls = []
        real = stamp._patch_ids
        monkeypatch.setattr(stamp, "_patch_ids", lambda r, args: calls.append(args) or real(r, args))
        assert remap(tmp_path / "UMM").exit_code == 0
        assert calls.count(["--branches", "--remotes"]) == 1


def pins(repo: Path) -> set:
    out = git(repo, "for-each-ref", "--format=%(refname)", "refs/build-stamps/")
    return {ref.removeprefix("refs/build-stamps/") for ref in out.split()}


def add_pin(repo: Path, rev: str) -> str:
    sha = git(repo, "rev-parse", rev)
    git(repo, "update-ref", f"refs/build-stamps/{sha}", sha)
    return sha


def reconcile(*paths: Path):
    return runner.invoke(app, ["stamp", "reconcile", *map(str, paths)])


def created(repo: str, sha: str) -> str:
    return f"{repo}: created refs/build-stamps/{sha}\n"


def deleted(repo: str, sha: str) -> str:
    return f"{repo}: deleted refs/build-stamps/{sha}\n"


class TestReconcile:
    @pytest.fixture
    def world(self, scratch, tmp_path):
        """Mods with Base on master and X on no branch, and an install root holding nothing yet."""
        repo, off_branch = scratch
        return repo, git(repo, "rev-parse", "master"), off_branch, tmp_path / "UMM"

    def test_a_named_commit_is_pinned_and_a_second_run_prints_nothing(self, world):
        repo, base, x, root = world
        write_stamp(root / "Mods" / "M" / ".build-stamp.json", stamp_text(commit=x))
        result = reconcile(root)
        assert result.exit_code == 0, result.output
        assert result.stdout == created("Mods", x)
        assert pins(repo) == {x}

        again = reconcile(root)
        assert again.exit_code == 0 and again.output == ""
        assert pins(repo) == {x}

    def test_an_abbreviated_commit_is_pinned_by_its_full_sha(self, world):
        repo, base, x, root = world
        write_stamp(root / "Mods" / "M" / ".build-stamp.json", stamp_text(commit=x[:10]))
        assert reconcile(root).stdout == created("Mods", x)
        assert pins(repo) == {x}

    def test_a_pin_no_stamp_names_is_deleted(self, world):
        repo, base, x, root = world
        add_pin(repo, base)
        write_stamp(root / "Mods" / "M" / ".build-stamp.json", stamp_text(commit=x))
        result = reconcile(root)
        assert result.exit_code == 0, result.output
        assert result.stdout == created("Mods", x) + deleted("Mods", base)
        assert pins(repo) == {x}

    def test_a_pin_only_a_replaced_stamp_names_is_kept(self, world):
        repo, base, x, root = world
        add_pin(repo, x)
        write_stamp(root / "Mods" / "M" / ".build-stamp.json", stamp_text(commit=base))
        write_stamp(root / "Mods" / "M" / ".build-stamp.replaced.json", stamp_text(commit=x))
        result = reconcile(root)
        assert result.exit_code == 0, result.output
        assert result.stdout == created("Mods", base)
        assert pins(repo) == {base, x}

    def test_a_pin_a_stamp_from_another_repo_names_is_kept(self, world, repos):
        repo, base, x, root = world
        other = make_repo(repos, "Other")
        add_pin(repo, x)
        write_stamp(root / "Mods" / "M" / ".build-stamp.json",
                    stamp_text(repo="Other", commit=git(other, "rev-parse", "HEAD")))
        write_stamp(root / "Mods" / "N" / ".build-stamp.json", stamp_text(repo="Other", commit=x))
        result = reconcile(root)
        assert result.exit_code == 1
        assert f"Error: {root / 'Mods' / 'N' / '.build-stamp.json'}: commit {x} is not in repo Other" in result.stderr
        assert x not in result.stdout
        assert pins(repo) == {x}

    def test_a_repo_no_stamp_names_is_swept(self, world, repos):
        repo, base, x, root = world
        other = make_repo(repos, "Other")
        stale = add_pin(other, "HEAD")
        write_stamp(root / "Mods" / "M" / ".build-stamp.json", stamp_text(commit=x))
        result = reconcile(root)
        assert result.exit_code == 0, result.output
        assert deleted("Other", stale) in result.stdout
        assert pins(other) == set()

    def test_folders_that_are_not_checkouts_are_skipped(self, world, repos):
        repo, base, x, root = world
        (repos / "plain").mkdir()
        (repos / "Mods" / "nested").mkdir()
        (repos / "file.txt").write_text("")
        write_stamp(root / "Mods" / "M" / ".build-stamp.json", stamp_text(commit=x))
        result = reconcile(root)
        assert result.exit_code == 0, result.output

    @pytest.mark.parametrize("break_it", ["missing", "unparsable", "malformed"])
    def test_an_incomplete_walk_pins_but_deletes_nothing(self, world, tmp_path, break_it):
        repo, base, x, root = world
        add_pin(repo, base)
        write_stamp(root / "Mods" / "M" / ".build-stamp.json", stamp_text(commit=x))
        extra = tmp_path / "nowhere"
        if break_it == "unparsable":
            extra = write_stamp(tmp_path / "Other" / "Mods" / "B" / ".build-stamp.json", '{"commit": ')
        elif break_it == "malformed":
            extra = write_stamp(tmp_path / "Other" / "Mods" / "B" / ".build-stamp.json", '{"commit": 5}')
        result = reconcile(root, extra)
        assert result.exit_code == 1
        assert result.stdout == created("Mods", x)
        assert f"Error: {extra}: " in result.stderr
        assert pins(repo) == {base, x}

    def test_an_unreadable_folder_deletes_nothing(self, world, tmp_path):
        repo, base, x, root = world
        add_pin(repo, base)
        locked = tmp_path / "Locked"
        write_stamp(locked / "Mods" / "B" / ".build-stamp.json", stamp_text(commit=base))
        locked.chmod(0)
        try:
            if os.access(locked, os.R_OK):
                pytest.skip("running with permission to read any folder")
            result = reconcile(root, locked)
        finally:
            locked.chmod(0o755)
        assert result.exit_code == 1
        assert f"Error: {locked}: cannot read" in result.stderr
        assert pins(repo) == {base}

    def test_a_stamp_naming_no_commit_is_skipped_and_does_not_block_deleting(self, world):
        repo, base, x, root = world
        add_pin(repo, base)
        write_stamp(root / "Mods" / "M" / ".build-stamp.json", "{}\n")
        write_stamp(root / "Mods" / "M" / ".build-stamp.replaced.json", "null\n")
        write_stamp(root / "Mods" / "N" / ".build-stamp.json", stamp_text(commit=None))
        result = reconcile(root)
        assert result.exit_code == 0, result.output
        assert result.stdout == deleted("Mods", base)

    def test_a_commit_missing_from_its_repo_is_an_error_and_others_still_reconcile(self, world):
        repo, base, x, root = world
        add_pin(repo, base)
        missing = write_stamp(root / "Mods" / "Gone" / ".build-stamp.json", stamp_text(commit="b" * 40))
        unknown = write_stamp(root / "Mods" / "Lost" / ".build-stamp.json", stamp_text(repo="Elsewhere", commit="c" * 40))
        write_stamp(root / "Mods" / "M" / ".build-stamp.json", stamp_text(commit=x))
        result = reconcile(root)
        assert result.exit_code == 1
        assert f"Error: {missing}: commit {'b' * 40} is not in repo Mods" in result.stderr
        assert f"Error: {unknown}: " in result.stderr and "Elsewhere" in result.stderr
        assert result.stdout == created("Mods", x) + deleted("Mods", base)
        assert pins(repo) == {x}

    def test_two_checkouts_sharing_a_git_dir_are_one_repo(self, world, repos):
        repo, base, x, root = world
        git(repo, "worktree", "add", "-q", "--detach", str(repos / "Mods-wt"), "master")
        add_pin(repo, base)
        write_stamp(root / "Mods" / "M" / ".build-stamp.json", stamp_text(repo="Mods-wt", commit=x))
        write_stamp(root / "Mods" / "N" / ".build-stamp.json", stamp_text(commit=x))
        result = reconcile(root)
        assert result.exit_code == 0, result.output
        assert result.stdout == created("Mods-wt", x) + deleted("Mods", base)
        assert pins(repo) == {x} and pins(repos / "Mods-wt") == {x}

    def test_a_pin_a_stamp_names_by_the_time_of_the_second_walk_is_recreated(self, world, monkeypatch):
        repo, base, x, root = world
        add_pin(repo, base)
        write_stamp(root / "Mods" / "M" / ".build-stamp.json", stamp_text(commit=x))
        real = stamp._scan
        calls = []

        def scan(paths, resolver):
            calls.append(1)
            if len(calls) == 2:
                write_stamp(root / "Mods" / "New" / ".build-stamp.json", stamp_text(commit=base))
            return real(paths, resolver)

        monkeypatch.setattr(stamp, "_scan", scan)
        result = reconcile(root)
        assert result.exit_code == 0, result.output
        assert result.stdout == created("Mods", x) + deleted("Mods", base) + created("Mods", base)
        assert pins(repo) == {base, x}

    def test_a_pin_made_after_the_listing_is_left(self, world, monkeypatch):
        repo, base, x, root = world
        write_stamp(root / "Mods" / "M" / ".build-stamp.json", stamp_text(commit=x))
        real = stamp._scan

        def scan(paths, resolver):
            add_pin(repo, base)
            return real(paths, resolver)

        monkeypatch.setattr(stamp, "_scan", scan)
        result = reconcile(root)
        assert result.exit_code == 0, result.output
        assert pins(repo) == {base, x}

    def git_calls(self, monkeypatch) -> list:
        calls = []
        real = stamp.subprocess.run

        def run(args, *a, **kw):
            calls.append(args[3])
            return real(args, *a, **kw)

        monkeypatch.setattr(stamp.subprocess, "run", run)
        return calls

    def test_stamps_naming_pinned_full_shas_start_git_only_for_the_listing(self, world, monkeypatch):
        repo, base, x, root = world
        add_pin(repo, base)
        add_pin(repo, x)
        for i, sha in enumerate([x, base, x, x, base]):
            write_stamp(root / "Mods" / f"M{i}" / ".build-stamp.json", stamp_text(commit=sha))
        calls = self.git_calls(monkeypatch)
        result = reconcile(root)
        assert result.exit_code == 0, result.output
        assert result.output == ""
        assert calls == ["rev-parse", "for-each-ref"]

    def test_stamps_naming_one_unpinned_commit_check_and_pin_it_once(self, world, monkeypatch):
        repo, base, x, root = world
        for name in ("M", "N", "O"):
            write_stamp(root / "Mods" / name / ".build-stamp.json", stamp_text(commit=x))
            write_stamp(root / "Mods" / name / ".build-stamp.replaced.json", stamp_text(commit=x[:12]))
        calls = self.git_calls(monkeypatch)
        result = reconcile(root)
        made = list(calls)
        assert result.exit_code == 0, result.output
        assert result.stdout == created("Mods", x)
        assert pins(repo) == {x}
        assert sorted(made) == sorted(["rev-parse", "for-each-ref", "rev-parse", "rev-parse", "rev-parse", "rev-parse",
                                       "show-ref", "update-ref"])

    def test_a_checkout_whose_pins_cannot_be_listed_stops_the_run_before_any_change(self, world, repos, monkeypatch):
        repo, base, x, root = world
        other = make_repo(repos, "Other")
        add_pin(repo, base)
        write_stamp(root / "Mods" / "M" / ".build-stamp.json", stamp_text(commit=x))
        real = stamp.subprocess.run

        def run(args, *a, **kw):
            if "for-each-ref" in args and str(other) in args:
                return subprocess.CompletedProcess(args, 128, b"", b"fatal: bad ref store")
            return real(args, *a, **kw)

        monkeypatch.setattr(stamp.subprocess, "run", run)
        result = reconcile(root)
        monkeypatch.undo()
        assert result.exit_code == 1
        assert result.exception is None or isinstance(result.exception, SystemExit)
        assert "Traceback" not in result.output
        assert "Error: " in result.stderr and "bad ref store" in result.stderr
        assert result.stdout == ""
        assert pins(repo) == {base}

    def test_pinned_commits_survive_pruning_and_resolve_to_themselves(self, world, tmp_path):
        repo, base, x, root = world
        path = write_stamp(root / "Mods" / "M" / ".build-stamp.json", stamp_text(commit=x, **ids(repo, x)))
        assert reconcile(root).exit_code == 0
        git(repo, "reflog", "expire", "--expire=now", "--all")
        git(repo, "gc", "-q", "--prune=now")
        result = resolve(path)
        assert result.exit_code == 0, result.output
        assert result.stdout == x + "\n"


class TestInstallLock:
    @pytest.fixture
    def install(self, folded, tmp_path):
        pytest.importorskip("fcntl")
        repo, original, copy, stored = folded
        root = tmp_path / "UMM"
        path = write_stamp(root / "Mods" / "M" / ".build-stamp.json", stamp_text(commit=original, **stored))
        return repo, root, path, copy

    def hold(self, root):
        lock = root / ".install.lock"
        lock.touch()
        held = os.open(lock, os.O_RDWR)
        stamp.fcntl.flock(held, stamp.fcntl.LOCK_EX)
        return held

    def test_the_rewrite_waits_for_the_install_lock(self, install, monkeypatch):
        repo, root, path, copy = install
        held = self.hold(root)
        waits = []

        def wait(seconds):
            assert copy not in path.read_text()
            waits.append(seconds)
            os.close(held)

        monkeypatch.setattr(stamp, "lock_wait", wait)
        result = remap(root)
        assert result.exit_code == 0, result.output
        assert len(waits) == 1
        assert copy in path.read_text()

    def test_the_rewrite_acts_on_the_stamp_an_install_wrote_while_it_waited(self, install, monkeypatch):
        repo, root, path, copy = install
        held = self.hold(root)
        installed = stamp_text(commit=copy, buildId="new-build", session="other-session")
        arrived = path.stat().st_mtime_ns + 5_000_000_000

        def wait(seconds):
            replacement = path.with_name("incoming")
            replacement.write_text(installed)
            os.utime(replacement, ns=(arrived, arrived))
            os.replace(replacement, path)
            os.close(held)

        monkeypatch.setattr(stamp, "lock_wait", wait)
        result = remap(root)
        assert result.exit_code == 0, result.output
        expected = ids(repo, copy)
        assert path.read_text() == installed.replace(
            f'"{copy}"', f'"{copy}", "patchId": "{expected["patchId"]}", "sourceHash": "{expected["sourceHash"]}"')
        assert path.stat().st_mtime_ns == arrived

    def test_a_lock_held_past_the_timeout_leaves_the_stamp(self, install, monkeypatch):
        repo, root, path, copy = install
        held = self.hold(root)
        text = path.read_text()
        monkeypatch.setattr(stamp, "LOCK_TIMEOUT", 0)
        try:
            result = remap(root)
        finally:
            os.close(held)
        assert result.exit_code == 1
        assert f"Error: {path}: " in result.stderr and "timed out" in result.stderr
        assert path.read_text() == text

    def test_no_lock_file_is_created(self, install):
        repo, root, path, copy = install
        assert remap(root).exit_code == 0
        assert not (root / ".install.lock").exists()
        assert copy in path.read_text()


def test_the_module_imports_without_fcntl(monkeypatch):
    monkeypatch.setitem(sys.modules, "fcntl", None)
    try:
        assert importlib.reload(stamp).fcntl is None
    finally:
        monkeypatch.undo()
        importlib.reload(stamp)


@pytest.mark.parametrize("script", ["broforce-tools", "broforce-tools-completion.ps1"])
def test_stamp_and_its_subcommands_are_in_the_completions(script):
    text = (Path(__file__).parent.parent / "completions" / script).read_text(encoding="utf-8")
    assert "stamp" in text and "resolve" in text and "remap" in text and "reconcile" in text
