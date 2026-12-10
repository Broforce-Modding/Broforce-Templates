"""bt update-build-files: the current repo's shared build files from Broforce-Templates, by the revision rule."""
import json
import re
import shutil

import pytest

from broforce_tools.sync import SYNCED_FILES
from conftest import run_bt, templates_checkout
from sync_world import CONSUMER, SCRIPTS, SOURCE_REVISION, World, source_text

TARGETS = "Scripts/BroforceModBuild.targets"


def has_line(text, pattern):
    return re.search(pattern, text, re.M) is not None


def matches_source(world, rel):
    return (world.repo / rel).read_bytes() == world.source(rel).read_bytes()


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    w.write({TARGETS: "older"})
    w.init_git()
    return w


def test_an_older_copy_is_written(world):
    result = world.run_bt()

    assert result.returncode == 0, result.all
    assert has_line(result.all, rf"^\s+updated\s+{re.escape(TARGETS)}$")
    assert matches_source(world, TARGETS)


def test_a_revision_less_copy_is_written(world):
    world.write({TARGETS: "plain"})
    world.commit()

    result = world.run_bt()

    assert result.returncode == 0, result.all
    assert has_line(result.all, rf"^\s+updated\s+{re.escape(TARGETS)}$")
    assert matches_source(world, TARGETS)


def test_a_newer_copy_is_left_naming_the_templates_checkout(world):
    world.write({TARGETS: "newer"})
    world.commit()
    before = world.snapshot()

    result = world.run_bt()

    assert result.returncode == 0, result.all
    assert has_line(result.all, rf"^\s+newer\s+{re.escape(TARGETS)} \(revision 7.*update the Broforce-Templates checkout "
                                rf"at {re.escape(str(world.templates))}\)$")
    assert world.snapshot() == before


def test_a_newer_copy_than_the_bundle_names_reinstalling_bt(tmp_path):
    world = World(tmp_path, checkout=False)
    world.write({TARGETS: "newer"})
    world.init_git()
    before = world.snapshot()

    result = world.run_bt()

    assert result.returncode == 0, result.all
    assert has_line(result.all, rf"^\s+newer\s+{re.escape(TARGETS)} \(revision 6.*reinstall bt\)$")
    assert "Broforce-Templates checkout" not in result.all
    assert world.snapshot() == before


@pytest.mark.parametrize("running", ["main", "worktree"])
def test_run_from_a_templates_checkout_copies_its_files(world, running):
    main = templates_checkout(world.templates)
    worktree = templates_checkout(main / ".worktrees" / "wt", main)
    for f in SYNCED_FILES:
        path = worktree / f.templates
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source_text(f"worktree {f.consumer}", SOURCE_REVISION + 1))
    source = {"main": main, "worktree": worktree}[running]

    result = world.run_bt(templates=source)

    assert result.returncode == 0, result.all
    for f in SYNCED_FILES:
        assert (world.repo / f.consumer).read_bytes() == (source / f.templates).read_bytes(), f.consumer


def test_a_same_revision_edited_copy_is_left_naming_overwrite(world):
    world.write({TARGETS: "edited"})
    world.commit()
    before = world.snapshot()

    left = world.run_bt()

    assert left.returncode == 0, left.all
    assert has_line(left.all, rf"^\s+edited\s+{re.escape(TARGETS)} \(.*--overwrite")
    assert world.snapshot() == before

    replaced = world.run_bt("--overwrite")

    assert replaced.returncode == 0, replaced.all
    assert has_line(replaced.all, rf"^\s+updated\s+{re.escape(TARGETS)}$")
    assert matches_source(world, TARGETS)


def test_a_synced_file_the_repo_lacks_is_not_created(world):
    world.write({TARGETS: "older", "Scripts/BroforceMods.DotSettings": None})
    world.commit()

    result = world.run_bt()

    assert result.returncode == 0, result.all
    assert not (world.repo / "Scripts/BroforceMods.DotSettings").exists()
    assert "BroforceMods.DotSettings" not in result.all


def test_dry_run_prints_each_differing_files_diff_and_writes_nothing(world):
    world.write({TARGETS: "older", "Scripts/Makefile.common": "newer", ".editorconfig": "edited"})
    world.commit()
    before = world.snapshot()

    result = world.run_bt("--dry-run")

    assert result.returncode == 0, result.all
    assert world.snapshot() == before
    assert has_line(result.all, rf"^\s+would update\s+{re.escape(TARGETS)}$")
    assert len(re.findall(r"^\+\+\+ ", result.all, re.M)) == 3
    assert has_line(result.all, r"^-consumer older edit$")
    assert has_line(result.all, r"^\+# Revision: 5$")


def test_a_repo_without_the_targets_exits_1_naming_init_repo(world):
    world.write({TARGETS: None})
    before = world.snapshot()

    result = world.run_bt()

    assert result.returncode == 1
    assert "bt init-repo" in result.all
    assert world.snapshot() == before


def test_a_folder_outside_every_known_repo_exits_1_and_is_left(world, tmp_path):
    empty_parent = tmp_path / "empty-parent"
    empty_parent.mkdir()
    empty_config = tmp_path / "empty-config"
    empty_config.mkdir()
    outside = tmp_path / "outside"
    (outside / "Scripts").mkdir(parents=True)
    targets = outside / TARGETS
    targets.write_text("# Revision: 1\nolder\n")
    before = targets.read_bytes()
    env = dict(world.env, BROFORCE_CONFIG_DIR=str(empty_config), BROFORCE_REPOS_PARENT=str(empty_parent),
               BROFORCE_TEMPLATES_DIR=str(world.bundle), NO_COLOR="1")

    result = run_bt(["update-build-files"], outside, env=env)

    assert result.returncode == 1, result.stdout
    assert f"Error: Run bt update-build-files inside a repo under {empty_parent} or a registered repo." in result.stdout
    assert targets.read_bytes() == before


def test_uncommitted_edits_refuse_and_force_overrides(world):
    target = world.repo / TARGETS
    target.write_text(target.read_text() + "uncommitted\n")
    before = world.snapshot()

    refused = world.run_bt()

    assert refused.returncode == 1
    assert has_line(refused.all, rf"^\s+refused\s+uncommitted changes to {re.escape(TARGETS)}; nothing written \(--force overrides\)$")
    assert world.snapshot() == before

    forced = world.run_bt("--force")

    assert forced.returncode == 0, forced.all
    assert has_line(forced.all, rf"^\s+forced\s+uncommitted changes to {re.escape(TARGETS)}$")
    assert matches_source(world, TARGETS)


def test_a_checkout_off_its_default_branch_is_updated(world):
    world.git("checkout", "-q", "-b", "feature")

    result = world.run_bt()

    assert result.returncode == 0, result.all
    assert "default branch" not in result.all
    assert matches_source(world, TARGETS)


def test_a_target_that_is_not_a_git_work_tree_is_updated(tmp_path):
    world = World(tmp_path)
    world.write({TARGETS: "older"})

    result = world.run_bt()

    assert result.returncode == 0, result.all
    assert matches_source(world, TARGETS)


def test_a_worktree_of_the_repo_is_updated_and_the_shared_checkout_left(world):
    worktree = world.repo / ".worktrees" / "wt"
    world.git("worktree", "add", "-q", "-b", "wt", str(worktree))
    shared_before = (world.repo / TARGETS).read_bytes()

    result = world.run_bt(cwd=worktree)

    assert result.returncode == 0, result.all
    assert (worktree / TARGETS).read_bytes() == world.source(TARGETS).read_bytes()
    assert (world.repo / TARGETS).read_bytes() == shared_before


def test_a_templates_checkout_newer_than_the_bundle_is_the_source(world):
    # The copy is at the bundle's revision, so only the checkout's copy is newer than it.
    bundle_copy = world.bundle / TARGETS
    (world.repo / TARGETS).write_bytes(bundle_copy.read_bytes())
    world.commit()

    result = world.run_bt()

    assert result.returncode == 0, result.all
    assert has_line(result.all, rf"^\s+updated\s+{re.escape(TARGETS)}$")
    assert (world.repo / TARGETS).read_bytes() == (world.templates / TARGETS).read_bytes()
    assert (world.repo / TARGETS).read_bytes() != bundle_copy.read_bytes()


def test_every_synced_file_the_repo_has_is_updated(world):
    world.write({}, default="older")
    world.commit()

    result = world.run_bt()

    assert result.returncode == 0, result.all
    for f in SYNCED_FILES:
        assert matches_source(world, f.consumer), f.consumer
    assert CONSUMER in result.all


def test_create_doctor_and_update_build_files_agree_on_a_templates_checkout_newer_than_the_bundle(tmp_path):
    world = World(tmp_path)
    shutil.copytree(SCRIPTS.parent / "Mod Template", world.bundle / "Mod Template",
                    ignore=shutil.ignore_patterns("bin", "obj"))
    # Makefile.common matches the checkout, so only a comparison against the bundle would call it different.
    world.write({TARGETS: "older", "Scripts/BroforceMods.DotSettings": "newer",
                 "LocalBroforcePath.example.props": "edited", ".editorconfig": "plain"})
    world.init_git()
    consumers = [f.consumer for f in SYNCED_FILES]
    expected = set(consumers) - {"Scripts/Makefile.common"}
    env = dict(world.env, BROFORCE_CONFIG_DIR=str(world.config), BROFORCE_REPOS_PARENT=str(world.root),
               BROFORCE_TEMPLATES_DIR=str(world.bundle), NO_COLOR="1")

    doctor = run_bt(["doctor", "--json"], world.repo, env=env, separate_stderr=True)
    checks = {c["name"]: c["status"] for c in json.loads(doctor.stdout)["checks"]}
    update = world.run_bt("--dry-run")
    create = run_bt(["create", "-t", "mod", "-n", "OneSource", "-a", "A", "-o", CONSUMER, "-y", "--no-thunderstore"],
                    world.tmp, env=env)

    assert create.returncode == 0, create.stdout
    assert {rel for rel in consumers if checks[rel] != "pass"} == expected
    assert {rel for rel in consumers
            if has_line(update.all, rf"^\s+(would update|newer|edited)\s+{re.escape(rel)}( |$)")} == expected
    assert {rel for rel in consumers if f"Warning: {world.repo / rel} differs" in create.stdout} == expected
