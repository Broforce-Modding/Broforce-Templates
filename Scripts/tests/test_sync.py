"""The shared sync's revision rule, through sync.py and bt update-build-files alike, and the script's new flags."""
import re
import subprocess
import sys

import pytest

from broforce_tools import sync

from sync_world import CONSUMER, World
from test_sync_script import fake  # noqa: F401  (fixture)

ENTRIES = ["script", "bt"]

# One copy of each kind; .editorconfig stays identical to its source.
MIXED = {
    "Scripts/BroforceModBuild.targets": "older",
    "Scripts/Makefile.common": "newer",
    "Scripts/BroforceMods.DotSettings": "edited",
    "LocalBroforcePath.example.props": "plain",
}


def has_line(text, pattern):
    return re.search(pattern, text, re.M) is not None


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    w.write(MIXED)
    w.init_git()
    return w


def assert_mixed_result(world, result, overwrite=False):
    out = result.all
    for rel in ("Scripts/BroforceModBuild.targets", "LocalBroforcePath.example.props"):
        assert has_line(out, rf"^\s+updated\s+{re.escape(rel)}$"), out
        assert (world.repo / rel).read_bytes() == world.source(rel).read_bytes(), rel
    assert has_line(out, r"^\s+newer\s+Scripts/Makefile\.common \(revision 7, above .*'s 5; left as it is"), out
    assert "consumer newer edit" in (world.repo / "Scripts/Makefile.common").read_text()
    assert has_line(out, r"^\s+unchanged\s+\.editorconfig$"), out
    dotsettings = world.repo / "Scripts/BroforceMods.DotSettings"
    if overwrite:
        assert has_line(out, r"^\s+updated\s+Scripts/BroforceMods\.DotSettings$"), out
        assert dotsettings.read_bytes() == world.source("Scripts/BroforceMods.DotSettings").read_bytes()
    else:
        assert has_line(out, r"^\s+edited\s+Scripts/BroforceMods\.DotSettings \(same revision 5 .*--overwrite"), out
        assert "consumer edited edit" in dotsettings.read_text()


# ---------------------------------------------------------------- the rule through both entry points

@pytest.mark.parametrize("entry", ENTRIES)
def test_each_copy_kind_gets_the_same_result_through_both_entry_points(world, entry):
    result = world.run(entry)

    assert result.returncode == 0, result.all
    assert_mixed_result(world, result)


@pytest.mark.parametrize("entry", ENTRIES)
def test_overwrite_writes_a_same_revision_differing_copy(world, entry):
    result = world.run(entry, "--overwrite")

    assert result.returncode == 0, result.all
    assert_mixed_result(world, result, overwrite=True)


def test_script_tally_counts_newer_and_edited_copies(world):
    result = world.run_script()

    assert has_line(result.stdout, rf"^\s+{CONSUMER}: 2 updated, 1 unchanged, 1 newer, 1 edited$"), result.stdout


# ---------------------------------------------------------------- --check

@pytest.mark.parametrize("kind", ["older", "plain", "edited"])
def test_check_exits_1_for_a_copy_needing_a_sync(tmp_path, kind):
    world = World(tmp_path)
    world.write({"Scripts/Makefile.common": kind})
    world.init_git()

    result = world.run_script("--check")

    assert result.returncode == 1, result.all
    assert "Check failed" in result.stdout


def test_check_exits_0_reporting_a_higher_revision_copy(tmp_path):
    world = World(tmp_path)
    world.write({"Scripts/Makefile.common": "newer"})
    world.init_git()
    before = world.snapshot()

    result = world.run_script("--check")

    assert result.returncode == 0, result.all
    assert has_line(result.stdout, r"^\s+newer\s+Scripts/Makefile\.common \(revision 7")
    assert "Check passed" in result.stdout
    assert world.snapshot() == before


# ---------------------------------------------------------------- refusal and worktree report by the rule

@pytest.mark.parametrize("entry", ENTRIES)
def test_uncommitted_edit_to_a_higher_revision_copy_does_not_refuse(world, entry):
    newer = world.repo / "Scripts/Makefile.common"
    newer.write_text(newer.read_text() + "uncommitted\n")

    result = world.run(entry)

    assert result.returncode == 0, result.all
    assert not has_line(result.all, r"^\s+refused\s")
    assert (world.repo / "Scripts/BroforceModBuild.targets").read_bytes() == \
        world.source("Scripts/BroforceModBuild.targets").read_bytes()


@pytest.mark.parametrize("entry", ENTRIES)
def test_uncommitted_edit_to_a_same_revision_differing_copy_refuses(world, entry):
    edited = world.repo / "Scripts/BroforceMods.DotSettings"
    edited.write_text(edited.read_text() + "uncommitted\n")
    before = world.snapshot()

    result = world.run(entry, "--overwrite")

    assert result.returncode == 1, result.all
    assert has_line(result.all, r"^\s+refused\s+uncommitted changes to Scripts/BroforceMods\.DotSettings; nothing written")
    assert world.snapshot() == before


@pytest.mark.parametrize("entry", ENTRIES)
def test_uncommitted_edit_to_a_same_revision_differing_copy_left_alone_does_not_refuse(world, entry):
    edited = world.repo / "Scripts/BroforceMods.DotSettings"
    edited.write_text(edited.read_text() + "uncommitted\n")
    edited_before = edited.read_bytes()

    result = world.run(entry)

    assert result.returncode == 0, result.all
    assert not has_line(result.all, r"^\s+refused\s")
    assert has_line(result.all, r"^\s+edited\s+Scripts/BroforceMods\.DotSettings ")
    assert edited.read_bytes() == edited_before
    assert (world.repo / "Scripts/BroforceModBuild.targets").read_bytes() == \
        world.source("Scripts/BroforceModBuild.targets").read_bytes()


def test_off_branch_checkout_with_nothing_to_write_is_not_refused(tmp_path):
    world = World(tmp_path)
    world.write({"Scripts/Makefile.common": "newer", "Scripts/BroforceMods.DotSettings": "edited"})
    world.init_git()
    world.git("checkout", "-q", "-b", "feature")

    left = world.run_script()
    refused = world.run_script("--overwrite")

    assert left.returncode == 0, left.all
    assert not has_line(left.stdout, r"^\s+refused\s")
    assert refused.returncode == 1, refused.all
    assert has_line(refused.stdout, r"^\s+refused\s+on feature, not the default branch main\b")


def test_other_worktree_report_lists_only_copies_needing_a_sync(world):
    worktree = world.tmp / "wt"
    world.git("worktree", "add", "-q", "-b", "wt", str(worktree))

    result = world.run_script("--dry-run")

    line = re.search(rf"^\s+worktree\s+{re.escape(str(worktree))} differs: (.*)$", result.stdout, re.M)
    assert line, result.stdout
    listed = line.group(1).split(" (not synced)")[0].split()
    assert sorted(listed) == sorted(["Scripts/BroforceModBuild.targets", "Scripts/BroforceMods.DotSettings",
                                     "LocalBroforcePath.example.props"])


def test_sync_tree_reports_other_worktrees_only_when_asked(world):
    world.git("worktree", "add", "-q", "-b", "wt", str(world.tmp / "wt"))
    sources = sync.canonical_sources(world.templates)

    unasked = sync.sync_tree(sources, world.repo, dry_run=True)
    asked = sync.sync_tree(sources, world.repo, dry_run=True, report_worktrees=True)

    assert unasked.other_worktrees == []
    assert [wt for wt, _ in asked.other_worktrees] == [str(world.tmp / "wt")]


def test_other_worktree_holding_only_higher_revision_copies_is_not_listed(tmp_path):
    world = World(tmp_path)
    world.write({"Scripts/Makefile.common": "newer"})
    world.init_git()
    world.git("worktree", "add", "-q", "-b", "wt", str(world.tmp / "wt"))

    result = world.run_script()

    assert result.returncode == 0, result.all
    assert not has_line(result.stdout, r"^\s+worktree\s")


# ---------------------------------------------------------------- a bare python3

def test_sync_script_runs_under_a_bare_python3_without_typer_or_questionary(fake, tmp_path):  # noqa: F811
    shim = tmp_path / "shim"
    shim.mkdir()
    (shim / "python3").write_text(f'#!/bin/sh\nexec "{sys.executable}" -I -S "$@"\n')
    (shim / "python3").chmod(0o755)
    fake.env["PATH"] = f"{shim}:{fake.env['PATH']}"
    for module in ("typer", "questionary"):
        probe = subprocess.run(["python3", "-c", f"import {module}"], env=fake.env, capture_output=True)
        assert probe.returncode != 0, f"the shim's python3 can import {module}"

    result = fake.run("--repo", "RocketLib")

    assert result.returncode == 0, result.all
    assert has_line(result.stdout, r"^\s+updated\s+Scripts/BroforceModBuild\.targets$")
    fake.assert_matches_canonical("RocketLib")
