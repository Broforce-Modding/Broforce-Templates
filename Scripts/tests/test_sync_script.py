"""Behavior of Scripts/src/broforce_tools/sync.py run as a script over a fake repos root.

The tests drive the script as a subprocess and assert on exit codes, file
contents and the stable key phrases of its output, so they hold for any
implementation behind the same command line.
"""
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

import pytest

from broforce_tools.sync import SYNCED_FILES, SYNCED_REPOS, read_revision

SCRIPTS = Path(__file__).parent.parent
REPO_ROOT = SCRIPTS.parent

# Directory names of the repos that carry synced copies, in the script's order.
CONSUMERS = list(SYNCED_REPOS)
ABSENT = "CustomBros"
MISSING_FILE_REPO = "Mods-Broforce"
MISSING_FILE = ".editorconfig"
UNCHANGED_REPO = "RocketLib"
UNCHANGED_FILE = "Scripts/Makefile.common"
MASTER_REPO = "VojkanBroforceMods"
PRESENT = [name for name in CONSUMERS if name != ABSENT]

_REVISION_LINE = re.compile(r"^\s*(?:#|<!--)\s*Revision:\s*\d+")

GIT_ENV_KEYS = ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL")


@dataclass
class FakeRoot:
    tmp: Path
    root: Path
    templates: Path
    scripts: Path
    env: Dict[str, str]
    python: List[str] = field(default_factory=lambda: [sys.executable])
    differing: Dict[str, List[str]] = field(default_factory=dict)
    unchanged: Dict[str, List[str]] = field(default_factory=dict)
    missing: Dict[str, List[str]] = field(default_factory=dict)

    def git(self, directory, *args):
        result = subprocess.run(
            ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-C", str(directory), *args],
            env=self.env, capture_output=True, text=True,
        )
        assert result.returncode == 0, f"git {args} failed in {directory}: {result.stderr}"
        return result.stdout

    def repo(self, name) -> Path:
        return self.root / name

    def canonical(self, synced) -> Path:
        return self.templates / synced.templates

    def worktree(self, name, wt_name, branch=None) -> Path:
        """A git worktree of consumer `name` outside the repos root, on a new branch cut from HEAD."""
        path = self.tmp / "worktrees" / wt_name
        path.parent.mkdir(parents=True, exist_ok=True)
        self.git(self.repo(name), "worktree", "add", "-q", "-b", branch or wt_name, str(path))
        return path

    def run(self, *args, script=None, cwd=None):
        script = script or self.scripts / "src" / "broforce_tools" / "sync.py"
        result = subprocess.run(
            [*self.python, str(script), *args],
            cwd=str(cwd or self.tmp), env=self.env, capture_output=True, text=True,
        )
        repos_line = re.search(r"^\s*repos:\s+(.+)$", result.stdout, re.M)
        if repos_line:
            assert repos_line.group(1) == str(self.root), "the script resolved a repos root other than the fake one"
        result.all = result.stdout + result.stderr
        return result

    def snapshot(self, directory) -> Dict[str, bytes]:
        directory = Path(directory)
        return {
            str(p.relative_to(directory)): p.read_bytes()
            for p in sorted(directory.rglob("*"))
            if p.is_file() and ".git" not in p.relative_to(directory).parts
        }

    def snapshot_all(self) -> Dict[str, Dict[str, bytes]]:
        return {name: self.snapshot(self.repo(name)) for name in PRESENT}

    def assert_matches_canonical(self, name, directory=None):
        directory = Path(directory or self.repo(name))
        for synced in SYNCED_FILES:
            if synced.consumer in self.missing[name]:
                assert not (directory / synced.consumer).exists(), f"{name}/{synced.consumer} was created"
            else:
                assert (directory / synced.consumer).read_bytes() == self.canonical(synced).read_bytes(), \
                    f"{name}/{synced.consumer} does not match canonical"

    def assert_all_consumers_match_canonical(self):
        for name in PRESENT:
            self.assert_matches_canonical(name)


def _older_copy(canonical_text: str) -> str:
    lines = [line for line in canonical_text.splitlines(keepends=True) if not _REVISION_LINE.match(line)]
    return "".join(lines) + "consumer local edit\n"


@pytest.fixture
def fake(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "LC_ALL": "C",
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    root = tmp_path / "repos"
    templates = root / "Broforce-Templates"
    shutil.copytree(
        SCRIPTS, templates / "Scripts",
        ignore=shutil.ignore_patterns("tests", "result", "__pycache__", ".pytest_cache", "*.egg-info"),
    )
    shutil.copy2(REPO_ROOT / ".editorconfig", templates / ".editorconfig")
    fx = FakeRoot(tmp_path, root, templates, templates / "Scripts", env)

    def commit_all(directory, branch):
        fx.git(directory, "init", "-q", "-b", branch)
        fx.git(directory, "add", "-A")
        fx.git(directory, "commit", "-q", "-m", "init")

    commit_all(templates, "main")

    for name in PRESENT:
        repo = fx.repo(name)
        repo.mkdir()
        (repo / "README.md").write_text("readme\n")
        fx.differing[name], fx.unchanged[name], fx.missing[name] = [], [], []
        for synced in SYNCED_FILES:
            if name == MISSING_FILE_REPO and synced.consumer == MISSING_FILE:
                fx.missing[name].append(synced.consumer)
                continue
            target = repo / synced.consumer
            target.parent.mkdir(parents=True, exist_ok=True)
            if name == UNCHANGED_REPO and synced.consumer == UNCHANGED_FILE:
                shutil.copy2(fx.canonical(synced), target)
                fx.unchanged[name].append(synced.consumer)
            else:
                target.write_text(_older_copy(fx.canonical(synced).read_text()))
                fx.differing[name].append(synced.consumer)
        branch = "master" if name == MASTER_REPO else "main"
        commit_all(repo, branch)
        # The script reads the default branch from origin/HEAD.
        fx.git(repo, "update-ref", f"refs/remotes/origin/{branch}", "HEAD")
        fx.git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", f"refs/remotes/origin/{branch}")
    return fx


def lines_matching(text, pattern):
    return re.findall(pattern, text, re.M)


def has_line(text, pattern):
    return re.search(pattern, text, re.M) is not None


def total_differing(fake):
    return sum(len(fake.differing[name]) for name in PRESENT)


def test_fixture_is_valid(fake):
    # Guards the fixture itself: canonical files carry a revision, consumer copies revision 0 and differ.
    for synced in SYNCED_FILES:
        assert read_revision(fake.canonical(synced)) > 0, synced.templates
    for name in PRESENT:
        for path in fake.differing[name]:
            assert "Revision:" not in (fake.repo(name) / path).read_text()
    assert not fake.repo(ABSENT).exists()


# ---------------------------------------------------------------- --help

def test_help_prints_usage_and_every_flag_without_syncing(fake):
    before = fake.snapshot_all()

    result = fake.run("--help")

    assert result.returncode == 0
    assert "usage" in result.stdout.lower()
    for flag in ("--dry-run", "--check", "--force", "--repo", "--repo-path", "--help"):
        assert flag in result.stdout, flag
    assert "Syncing" not in result.all
    assert fake.snapshot_all() == before


def test_short_help_flag(fake):
    result = fake.run("-h")

    assert result.returncode == 0
    assert "--repo-path" in result.stdout


# ---------------------------------------------------------------- --dry-run

@pytest.mark.parametrize("flag", ["--dry-run", "-n"])
def test_dry_run_writes_nothing_and_prints_each_files_diff(fake, flag):
    before = fake.snapshot_all()

    result = fake.run(flag)

    assert result.returncode == 0
    assert fake.snapshot_all() == before
    assert "dry run" in result.stdout
    assert has_line(result.stdout, r"^\s+would update\s+Scripts/BroforceModBuild\.targets$")
    assert has_line(result.stdout, rf"^\s+unchanged\s+{re.escape(UNCHANGED_FILE)}$")
    assert has_line(result.stdout, rf"^\s+missing\s+{re.escape(MISSING_FILE)}$")
    # One unified diff per differing file: removed consumer edit, added canonical revision line.
    assert len(lines_matching(result.stdout, r"^\+\+\+ ")) == total_differing(fake)
    assert has_line(result.stdout, r"^@@ ")
    assert has_line(result.stdout, r"^-consumer local edit$")
    assert has_line(result.stdout, r"^\+.*Revision: [1-9]\d*")
    assert has_line(result.stdout, rf"^\s+{ABSENT}: absent$")
    assert not has_line(result.stdout, r"^\s+updated\s")


def test_dry_run_tally_says_would_update(fake):
    result = fake.run("--dry-run")

    for name in PRESENT:
        updated, unchanged = len(fake.differing[name]), len(fake.unchanged[name])
        missing = len(fake.missing[name])
        tail = f", {missing} missing" if missing else ""
        assert has_line(result.stdout, rf"^\s+{re.escape(name)}: {updated} would update, {unchanged} unchanged{tail}$"), name
    summary = result.stdout.split("Summary:")[1]
    assert not has_line(summary, r"^\s{4}[ MADRCU?]{2} \S")  # no git status lines of written files


# ---------------------------------------------------------------- --check

def test_check_exits_1_when_a_copy_differs_and_prints_no_diff(fake):
    before = fake.snapshot_all()

    result = fake.run("--check")

    assert result.returncode == 1
    assert fake.snapshot_all() == before
    assert "check mode" in result.stdout
    assert "Check failed" in result.stdout
    assert not has_line(result.stdout, r"^\+\+\+ ")
    assert not has_line(result.stdout, r"^@@ ")
    assert has_line(result.stdout, r"^\s+would update\s+Scripts/BroforceModBuild\.targets$")


def test_check_exits_0_once_every_copy_matches(fake):
    assert fake.run().returncode == 0

    result = fake.run("--check")

    assert result.returncode == 0
    assert "Check passed" in result.stdout
    assert not has_line(result.stdout, r"^\s+would update\s")
    assert has_line(result.stdout, rf"^\s+{ABSENT}: absent$")


def test_check_ignores_a_missing_file_and_an_absent_repo(fake):
    only_missing = fake.run("--check", "--repo", MISSING_FILE_REPO)
    assert only_missing.returncode == 1  # its other files differ

    fake.run("--repo", MISSING_FILE_REPO)
    after = fake.run("--check", "--repo", MISSING_FILE_REPO)

    assert after.returncode == 0
    assert has_line(after.stdout, rf"^\s+missing\s+{re.escape(MISSING_FILE)}$")
    assert fake.run("--check", "--repo", ABSENT).returncode == 0


# ---------------------------------------------------------------- plain run

def test_plain_run_writes_every_differing_copy_and_nothing_a_consumer_lacks(fake):
    result = fake.run()

    assert result.returncode == 0
    fake.assert_all_consumers_match_canonical()
    assert not (fake.repo(MISSING_FILE_REPO) / MISSING_FILE).exists()
    assert has_line(result.stdout, r"^\s+updated\s+Scripts/BroforceModBuild\.targets$")
    assert has_line(result.stdout, rf"^\s+unchanged\s+{re.escape(UNCHANGED_FILE)}$")
    assert has_line(result.stdout, rf"^\s+missing\s+{re.escape(MISSING_FILE)}$")
    assert not has_line(result.stdout, r"^\+\+\+ ")
    assert result.stdout.rstrip().endswith("Done.")


def test_plain_run_prints_git_status_of_written_files(fake):
    result = fake.run()

    for path in fake.differing["BroforceMods"]:
        assert has_line(result.stdout, rf"^\s+M\s+{re.escape(path)}$"), path
    # Only written files are listed: one status line per written file across the run.
    assert len(lines_matching(result.stdout, r"^\s+M\s+\S+$")) == total_differing(fake)


def test_plain_run_tally_per_repo(fake):
    result = fake.run()

    for name in PRESENT:
        updated, unchanged = len(fake.differing[name]), len(fake.unchanged[name])
        missing = len(fake.missing[name])
        tail = f", {missing} missing" if missing else ""
        assert has_line(result.stdout, rf"^\s+{re.escape(name)}: {updated} updated, {unchanged} unchanged{tail}$"), name


def test_plain_run_reports_the_absent_consumer(fake):
    result = fake.run()

    assert has_line(result.stdout, rf"^\s+absent\s+no such directory: {re.escape(str(fake.repo(ABSENT)))}$")
    assert has_line(result.stdout, rf"^\s+{ABSENT}: absent$")
    assert not fake.repo(ABSENT).exists()
    assert result.returncode == 0


def test_run_lists_canonical_dir_and_repos_root(fake):
    result = fake.run("--dry-run")

    assert has_line(result.stdout, rf"^\s*canonical:\s+{re.escape(str(fake.scripts))}$")
    assert has_line(result.stdout, rf"^\s*repos:\s+{re.escape(str(fake.root))}$")


# ---------------------------------------------------------------- --repo

@pytest.mark.parametrize("args", [
    ["--repo", "RocketLib"],
    ["--repo=RocketLib"],
    ["-r", "RocketLib"],
    ["-r=RocketLib"],
])
def test_repo_limits_the_run_to_that_repo(fake, args):
    before = fake.snapshot_all()

    result = fake.run(*args)

    assert result.returncode == 0
    fake.assert_matches_canonical("RocketLib")
    for name in PRESENT:
        if name != "RocketLib":
            assert fake.snapshot(fake.repo(name)) == before[name], name
    assert has_line(result.stdout, r"^\s*limited to:\s+RocketLib$")
    assert has_line(result.stdout, r"^RocketLib$")
    assert not has_line(result.stdout, r"^BroforceMods$")
    assert ABSENT not in result.stdout


def test_repo_is_repeatable(fake):
    result = fake.run("--repo", "RocketLib", "-r", "Bro-Maker")

    assert result.returncode == 0
    fake.assert_matches_canonical("RocketLib")
    fake.assert_matches_canonical("Bro-Maker")
    assert not (fake.repo("Rogueforce") / "Scripts/Makefile.common").read_bytes() == \
        (fake.templates / "Scripts/Makefile.common").read_bytes()


@pytest.mark.parametrize("args", [["--repo", "Nope"], ["--repo=Nope"], ["-r", "Nope"]])
def test_unknown_repo_errors_listing_the_known_repos(fake, args):
    before = fake.snapshot_all()

    result = fake.run(*args)

    assert result.returncode == 1
    assert "unknown repo: Nope" in result.all
    assert "known synced repos:" in result.all
    for name in CONSUMERS:
        assert name in result.all.split("known synced repos:")[1], name
    assert fake.snapshot_all() == before


# ---------------------------------------------------------------- --repo-path

def _repo_path_forms(name, path):
    return [
        ["--repo-path", f"{name}={path}"],
        [f"--repo-path={name}={path}"],
        ["-p", f"{name}={path}"],
        [f"-p={name}={path}"],
    ]


@pytest.mark.parametrize("form", range(4))
def test_repo_path_syncs_a_worktree_of_the_consumer_and_leaves_the_shared_checkout(fake, form):
    wt = fake.worktree("BroforceMods", "feature-wt", branch="feature")
    before = fake.snapshot_all()

    result = fake.run(*_repo_path_forms("BroforceMods", wt)[form])

    assert result.returncode == 0, result.all
    fake.assert_matches_canonical("BroforceMods", wt)
    assert fake.snapshot(fake.repo("BroforceMods")) == before["BroforceMods"]
    for name in PRESENT:
        if name != "BroforceMods":
            assert fake.snapshot(fake.repo(name)) == before[name], name
    assert has_line(result.stdout, r"^\s*limited to:\s+BroforceMods$")
    assert has_line(result.stdout, rf"^\s*path override:\s+BroforceMods -> {re.escape(str(wt))}$")
    assert has_line(result.stdout, rf"^BroforceMods \({re.escape(str(wt))}\)$")
    assert has_line(result.stdout, rf"^\s+BroforceMods \({re.escape(str(wt))}\): 5 updated, 0 unchanged$")
    # The shared checkout is another worktree of the same repo and still differs.
    assert has_line(result.stdout, rf"^\s+worktree\s+{re.escape(fake.repo('BroforceMods').as_posix())} differs: ")


def test_repo_path_skips_the_off_branch_check(fake):
    rocketlib = fake.repo("RocketLib")
    fake.git(rocketlib, "checkout", "-q", "-b", "feature")

    result = fake.run("--repo-path", f"RocketLib={rocketlib}")

    assert result.returncode == 0, result.all
    assert not has_line(result.stdout, r"^\s+refused\s")
    fake.assert_matches_canonical("RocketLib")


def test_repo_path_still_refuses_uncommitted_edits(fake):
    wt = fake.worktree("BroforceMods", "dirty-wt", branch="feature")
    edited = wt / "Scripts/Makefile.common"
    edited.write_text(edited.read_text() + "uncommitted\n")
    before = fake.snapshot(wt)

    result = fake.run("--repo-path", f"BroforceMods={wt}")

    assert result.returncode == 1
    assert fake.snapshot(wt) == before
    assert has_line(result.stdout, r"^\s+refused\s+uncommitted changes to Scripts/Makefile\.common")


def test_repo_path_rejects_a_bad_spec_and_unknown_repo(fake, tmp_path):
    assert fake.run("--repo-path", "BroforceMods").returncode == 1
    unknown = fake.run("--repo-path", f"Nope={tmp_path}")
    assert unknown.returncode == 1
    assert "unknown repo: Nope" in unknown.all
    missing_dir = fake.run("--repo-path", f"BroforceMods={tmp_path / 'nowhere'}")
    assert missing_dir.returncode == 1
    assert "does not exist" in missing_dir.all


# ---------------------------------------------------------------- refusals and --force

def _dirty_a_differing_file(fake, name="RocketLib", path="Scripts/BroforceModBuild.targets"):
    target = fake.repo(name) / path
    target.write_text(target.read_text() + "uncommitted edit\n")
    return path


def test_uncommitted_edit_to_a_differing_file_refuses_that_repo_only(fake):
    path = _dirty_a_differing_file(fake)
    before = fake.snapshot(fake.repo("RocketLib"))

    result = fake.run()

    assert result.returncode == 1
    assert fake.snapshot(fake.repo("RocketLib")) == before
    assert has_line(result.stdout, rf"^\s+refused\s+uncommitted changes to {re.escape(path)}; nothing written")
    assert has_line(result.stdout, rf"^\s+differs\s+{re.escape(path)}$")
    assert has_line(result.stdout, r"^\s+RocketLib: refused, nothing written$")
    assert "Sync incomplete: 1 repo(s) refused" in result.stdout
    fake.assert_matches_canonical("BroforceMods")
    fake.assert_matches_canonical("Bro-Maker")


def test_force_overrides_the_uncommitted_edit_refusal(fake):
    path = _dirty_a_differing_file(fake)

    result = fake.run("--force")

    assert result.returncode == 0
    assert has_line(result.stdout, rf"^\s+forced\s+uncommitted changes to {re.escape(path)}$")
    fake.assert_matches_canonical("RocketLib")
    assert result.stdout.rstrip().endswith("Done.")


def test_short_force_flag(fake):
    _dirty_a_differing_file(fake)

    result = fake.run("-f")

    assert result.returncode == 0
    fake.assert_matches_canonical("RocketLib")


def test_uncommitted_edits_to_files_that_are_not_differing_do_not_refuse(fake):
    # An unrelated tracked file, and a synced file edited until it matches canonical.
    bro_maker = fake.repo("Bro-Maker")
    (bro_maker / "README.md").write_text("edited\n")
    mods = fake.repo("BroforceMods")
    shutil.copy2(fake.templates / "Scripts/Makefile.common", mods / "Scripts/Makefile.common")
    assert fake.git(mods, "status", "--short").strip()

    result = fake.run()

    assert result.returncode == 0
    assert not has_line(result.stdout, r"^\s+refused\s")
    assert "would refuse" not in result.stdout
    fake.assert_all_consumers_match_canonical()
    assert (bro_maker / "README.md").read_text() == "edited\n"


def test_off_branch_shared_checkout_is_refused(fake):
    rocketlib = fake.repo("RocketLib")
    fake.git(rocketlib, "checkout", "-q", "-b", "feature")
    before = fake.snapshot(rocketlib)

    result = fake.run()

    assert result.returncode == 1
    assert fake.snapshot(rocketlib) == before
    assert has_line(result.stdout, r"^\s+refused\s+on feature, not the default branch main\b.*nothing written")
    assert "--repo-path" in result.stdout
    assert "Sync incomplete" in result.stdout
    fake.assert_matches_canonical("BroforceMods")


def test_default_branch_comes_from_origin_head(fake):
    repo = fake.repo(MASTER_REPO)
    fake.git(repo, "checkout", "-q", "-b", "main")

    result = fake.run("--repo", MASTER_REPO)

    assert result.returncode == 1
    assert has_line(result.stdout, r"^\s+refused\s+on main, not the default branch master\b")


def test_detached_head_is_refused_as_off_branch(fake):
    rocketlib = fake.repo("RocketLib")
    fake.git(rocketlib, "checkout", "-q", "--detach")

    result = fake.run("--repo", "RocketLib")

    assert result.returncode == 1
    assert has_line(result.stdout, r"^\s+refused\s+on a detached HEAD, not the default branch main\b")


def test_force_overrides_the_off_branch_refusal(fake):
    rocketlib = fake.repo("RocketLib")
    fake.git(rocketlib, "checkout", "-q", "-b", "feature")

    result = fake.run("--force")

    assert result.returncode == 0
    assert has_line(result.stdout, r"^\s+forced\s+on feature, not the default branch main\b")
    fake.assert_matches_canonical("RocketLib")


def test_both_refusal_reasons_are_reported_and_forced_together(fake):
    rocketlib = fake.repo("RocketLib")
    fake.git(rocketlib, "checkout", "-q", "-b", "feature")
    path = _dirty_a_differing_file(fake)

    refused = fake.run("--repo", "RocketLib")
    forced = fake.run("--repo", "RocketLib", "--force")

    assert refused.returncode == 1
    assert has_line(refused.stdout,
                    rf"^\s+refused\s+uncommitted changes to {re.escape(path)}; on feature, not the default branch main")
    assert forced.returncode == 0
    assert has_line(forced.stdout,
                    rf"^\s+forced\s+uncommitted changes to {re.escape(path)}; on feature, not the default branch main")
    fake.assert_matches_canonical("RocketLib")


def test_dry_run_reports_would_refuse_and_exits_0(fake):
    path = _dirty_a_differing_file(fake)
    before = fake.snapshot_all()

    result = fake.run("--dry-run")

    assert result.returncode == 0
    assert fake.snapshot_all() == before
    assert has_line(result.stdout, rf"^\s+would refuse\s+uncommitted changes to {re.escape(path)}$")
    assert has_line(result.stdout, rf"^\s+differs\s+{re.escape(path)}$")
    assert has_line(result.stdout, r"^\s+RocketLib: would refuse, nothing written$")
    assert has_line(result.stdout, r"^\s+BroforceMods: 5 would update, 0 unchanged$")


def test_check_with_a_refused_repo_still_exits_1_on_the_difference(fake):
    _dirty_a_differing_file(fake)

    result = fake.run("--check", "--repo", "RocketLib")

    assert result.returncode == 1
    assert has_line(result.stdout, r"^\s+would refuse\s")
    assert "Check failed" in result.stdout


def test_a_refused_repo_with_nothing_differing_is_not_refused(fake):
    fake.run()
    rocketlib = fake.repo("RocketLib")
    fake.git(rocketlib, "checkout", "-q", "-b", "feature")

    result = fake.run("--repo", "RocketLib")

    assert result.returncode == 0
    assert not has_line(result.stdout, r"^\s+refused\s")
    assert "Done." in result.stdout


# ---------------------------------------------------------------- repos root from a Templates worktree

def test_run_from_a_templates_worktree_resolves_the_repos_root(fake):
    fake.git(fake.templates, "worktree", "add", "-q", "-b", "wt-x", str(fake.templates / ".worktrees" / "x"))
    wt_scripts = fake.templates / ".worktrees" / "x" / "Scripts"
    before = fake.snapshot_all()

    result = fake.run("--dry-run", script=wt_scripts / "src/broforce_tools/sync.py", cwd=wt_scripts)

    assert result.returncode == 0, result.all
    assert has_line(result.stdout, rf"^\s*repos:\s+{re.escape(str(fake.root))}$")
    assert has_line(result.stdout, rf"^\s*canonical:\s+{re.escape(str(wt_scripts))}$")
    assert has_line(result.stdout, r"^\s+would update\s+Scripts/BroforceModBuild\.targets$")
    assert not has_line(result.stdout, r"^\s+BroforceMods: absent$")
    assert fake.snapshot_all() == before


def test_a_run_from_a_templates_worktree_writes_the_worktrees_canonical_copies(fake):
    fake.git(fake.templates, "worktree", "add", "-q", "-b", "wt-y", str(fake.templates / ".worktrees" / "y"))
    wt = fake.templates / ".worktrees" / "y"
    (wt / "Scripts/Makefile.common").write_text("# Revision: 2\nfrom the worktree\n")

    result = fake.run("--repo", "BroforceMods", script=wt / "Scripts/src/broforce_tools/sync.py", cwd=wt)

    assert result.returncode == 0, result.all
    assert (fake.repo("BroforceMods") / "Scripts/Makefile.common").read_text() == "# Revision: 2\nfrom the worktree\n"


# ---------------------------------------------------------------- how the script is named on the command line

def _run_path(fake, script, cwd, *args):
    result = subprocess.run([*fake.python, script, *args], cwd=str(cwd), env=fake.env, capture_output=True, text=True)
    result.all = result.stdout + result.stderr
    return result


def test_a_relative_script_path_resolves_the_repos_root(fake):
    result = _run_path(fake, "Scripts/src/broforce_tools/sync.py", fake.templates, "--dry-run")

    assert result.returncode == 0, result.all
    assert has_line(result.stdout, rf"^\s*repos:\s+{re.escape(str(fake.root))}$")
    assert has_line(result.stdout, rf"^\s*canonical:\s+{re.escape(str(fake.scripts))}$")


def test_a_dot_dot_relative_script_path_resolves_the_repos_root(fake):
    result = _run_path(fake, "../Broforce-Templates/Scripts/src/broforce_tools/sync.py", fake.repo("RocketLib"),
                       "--dry-run")

    assert result.returncode == 0, result.all
    assert has_line(result.stdout, rf"^\s*repos:\s+{re.escape(str(fake.root))}$")


def test_a_symlinked_repos_root_is_reported_under_the_path_it_was_reached_by(fake):
    link = fake.tmp / "alias"
    link.symlink_to(fake.root)
    script = link / "Broforce-Templates" / "Scripts" / "src" / "broforce_tools" / "sync.py"

    result = _run_path(fake, str(script), fake.tmp, "--dry-run")

    assert result.returncode == 0, result.all
    assert has_line(result.stdout, rf"^\s*repos:\s+{re.escape(str(link))}$")
    assert has_line(result.stdout, rf"^\s*canonical:\s+{re.escape(str(link / 'Broforce-Templates' / 'Scripts'))}$")
    assert has_line(result.stdout, r"^\s+would update\s+Scripts/BroforceModBuild\.targets$")


def test_a_symlinked_checkout_run_by_relative_path_finds_the_consumers_beside_the_link(fake):
    root = fake.tmp / "linkroot"
    root.mkdir()
    link = root / "Broforce-Templates"
    link.symlink_to(fake.templates)
    for name in PRESENT:
        (root / name).symlink_to(fake.repo(name))
    env = {**fake.env, "PWD": str(link)}

    result = subprocess.run([*fake.python, "Scripts/src/broforce_tools/sync.py", "--dry-run"], cwd=str(link), env=env,
                            capture_output=True, text=True)

    out = result.stdout + result.stderr
    assert result.returncode == 0, out
    assert has_line(result.stdout, rf"^\s*repos:\s+{re.escape(str(root))}$")
    assert has_line(result.stdout, r"^\s+would update\s+Scripts/BroforceModBuild\.targets$")


def test_usage_errors_name_sync_py(fake):
    result = fake.run("--no-such-flag")

    assert result.returncode == 2
    assert result.stderr.startswith("usage: sync.py ")


# ---------------------------------------------------------------- other worktrees

def test_other_worktrees_whose_copy_differs_are_listed_and_never_written(fake):
    stale = fake.worktree("RocketLib", "rl-stale")
    current = fake.worktree("RocketLib", "rl-current")
    for synced in SYNCED_FILES:
        shutil.copy2(fake.canonical(synced), current / synced.consumer)
    stale_before = fake.snapshot(stale)
    current_before = fake.snapshot(current)

    result = fake.run("--repo", "RocketLib")

    assert result.returncode == 0
    assert fake.snapshot(stale) == stale_before
    assert fake.snapshot(current) == current_before
    line = re.search(rf"^\s+worktree\s+{re.escape(stale.as_posix())} differs: (.*)$", result.stdout, re.M)
    assert line, result.stdout
    assert "Scripts/BroforceModBuild.targets" in line.group(1)
    assert UNCHANGED_FILE not in line.group(1)  # already canonical in the worktree
    assert "(not synced)" in line.group(1)
    assert not has_line(result.stdout, rf"^\s+worktree\s+{re.escape(current.as_posix())} ")
    assert has_line(result.stdout, r"^\s+1 other worktree\(s\) differ from canonical")


def test_a_worktree_lacking_a_file_is_not_listed_for_it(fake):
    wt = fake.worktree("Mods-Broforce", "mb-wt")
    for synced in SYNCED_FILES:
        if synced.consumer != "Scripts/Makefile.common":
            (wt / synced.consumer).unlink(missing_ok=True)

    result = fake.run("--repo", "Mods-Broforce")

    line = re.search(rf"^\s+worktree\s+{re.escape(wt.as_posix())} differs: (.*)$", result.stdout, re.M)
    assert line, result.stdout
    assert "Scripts/Makefile.common" in line.group(1)
    assert "BroforceModBuild.targets" not in line.group(1)


def test_other_worktree_report_does_not_change_the_check_exit_status(fake):
    fake.run()
    fake.worktree("RocketLib", "rl-stale")

    result = fake.run("--check", "--repo", "RocketLib")

    assert result.returncode == 0
    assert has_line(result.stdout, r"^\s+worktree\s+.*rl-stale differs: ")
    assert "Check passed" in result.stdout


def test_no_other_worktree_line_when_none_differ(fake):
    result = fake.run()

    assert not has_line(result.stdout, r"^\s+worktree\s")
    assert "other worktree(s)" not in result.stdout


# ---------------------------------------------------------------- tally and exit

def test_end_of_run_tally_lists_absent_and_ends_with_done(fake):
    result = fake.run()

    assert has_line(result.stdout, r"^Summary:$")
    summary = result.stdout.split("Summary:")[1]
    assert f"{ABSENT}: absent" in summary
    assert result.stdout.rstrip().endswith("Done.")
    assert result.returncode == 0


def test_a_second_plain_run_updates_nothing(fake):
    fake.run()

    result = fake.run()

    assert result.returncode == 0
    assert not has_line(result.stdout, r"^\s+updated\s")
    for name in PRESENT:
        unchanged = len(fake.differing[name]) + len(fake.unchanged[name])
        assert has_line(result.stdout, rf"^\s+{re.escape(name)}: 0 updated, {unchanged} unchanged"), name
