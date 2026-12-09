"""The prompt builders reproduce their goldens and render a code-loaded image's size and layout."""
import json
import os
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import prompts  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"
RUNS = "/project/pixel-art-runs"
BRO_WHOSE = "for a bro for Broforce: his"


def golden(case):
    return (FIXTURES / f"{case}.md").read_text(encoding="utf-8")


def test_feedback_reproduces_its_golden():
    critique = ("Feedback on your Ray Stantz: it's close, but it reads as inspired by Broforce rather than truly in "
                "its style. Revise it so it's truly in Broforce's style.")
    assert prompts.feedback(f"{RUNS}/ray-stantz", critique, "round2") == golden("feedback")


def test_goldens_carry_no_path_from_this_machine():
    for path in FIXTURES.glob("*.md"):
        named = re.findall(r"`(/[^`]*)`", path.read_text(encoding="utf-8"))
        assert named and all(p.startswith("/project/") for p in named), path.name


def test_every_golden_is_named_by_a_builder():
    named = {name for names in prompts.GOLDENS.values() for name in names}
    assert named == {p.name for p in FIXTURES.glob("*.md")}
    assert set(prompts.GOLDENS) == set(prompts.BUILDERS)


BODY_TEXT = ("feet", "legs-boots", "master_body_cell0", "out of scope", "from the hip", "rambro_body_cell0",
             "forearms-gun", "ray_standing", "cell<")
CODE_D = f"{RUNS}/bolt"
BOLT_BLOCK = "[The asset]\nThe bolt, `projectiles/bolt.png`, is one 48x16 image, drawn and written whole."
GRID_BLOCK = ("[The asset]\nThe bolt, `projectiles/bolt.png`, is one 48x32 image, drawn and written whole: 6 frames of "
              "16x16, 3 to a row, numbered from 0, left to right and top to bottom.")
BOLT_BOARDS = ("vanilla_standing_composites_1.png",)
BOLT_CHANGE = prompts.Change(
    anim="bolt", cells=(0,), note="Its head is too blunt.", ask="Sharpen its head.",
    facts=("The HUD shows the calm cell most of the time.",), keep=("Its colors.",),
    references="his standing frame `{d}/inputs/standing.png`", layers="The source file has `avatar` and `original`.",
    edit_layer="avatar", check="its head reads sharper", fault="reads as too blunt",
    palette="only colors the image already uses")


def bolt(size=(48, 16), cell=None):
    return prompts.image_asset("projectiles/bolt.png", size, cell)


def bolt_from_name(asset, **extra):
    return prompts.from_name(CODE_D, asset, "bolt", "bolt", "An iron bolt, point to the right.", boards=BOLT_BOARDS,
                             reference_layer=None, scales={}, **extra)


def test_from_name_on_a_code_loaded_image_reproduces_its_golden():
    assert bolt_from_name(bolt((48, 32), 16), standing="standing.png", whose=BRO_WHOSE) == golden("code-image-from-name")


def test_from_name_on_an_image_of_no_bro_names_no_bro():
    out = bolt_from_name(bolt((48, 32), 16))
    assert out.startswith("I want to use Aseprite to draw a pixel image for Broforce: the bolt, on one 48x32 image.\n")
    assert out.split("\n", 1)[1] == golden("code-image-from-name").split("\n", 1)[1].replace(
        " `/project/pixel-art-runs/bolt/inputs/standing.png` is the bro this image belongs to: its colors come from "
        "him.", "")


@pytest.mark.parametrize("asset,block,size", [(bolt(), BOLT_BLOCK, "48x16"), (bolt((48, 32), 16), GRID_BLOCK, "48x32")],
                         ids=["one-frame", "frame-grid"])
def test_a_code_loaded_image_is_described_as_one_image_or_as_its_frames(asset, block, size):
    change = prompts.small_change(CODE_D, asset, "bolt", BOLT_CHANGE, scales={})
    for out in (bolt_from_name(asset), change):
        assert block in out
        assert f"(1 frame, {size}" in out and f"exactly {size}" in out
        for text in BODY_TEXT + ("heads, hair", "still reads as him"):
            assert text not in out, text


def test_small_change_names_an_owner_only_when_given():
    plain = prompts.small_change(CODE_D, bolt(), "bolt", BOLT_CHANGE, scales={})
    assert plain.startswith("A small adjustment to the finished bolt, `projectiles/bolt.png`.\n")
    assert "whether it still reads as the bolt and whether its head reads sharper" in plain
    owned = prompts.small_change(CODE_D, bolt(), "bolt", BOLT_CHANGE, scales={}, owner="Foo", reads="him")
    assert owned.startswith("A small adjustment to Foo's finished bolt, `projectiles/bolt.png`.\n")
    assert "whether it still reads as him and" in owned


def test_a_frame_cell_the_size_of_the_code_loaded_image_is_one_image():
    asset = bolt((16, 16), [16, 16])
    assert asset.cell is None and asset.frame_size == "16x16"


def test_a_code_loaded_image_takes_its_file_s_stem_unless_named():
    assert bolt().name == "bolt" and bolt().layer == "bolt"
    asset = prompts.asset_from_spec({"kind": "image", "file": "bolt.png", "size": [16, 16], "name": "iron bolt"})
    assert asset.name == "iron bolt" and asset.layer == "iron-bolt" and asset.kind == prompts.CODE_IMAGE


def test_a_code_loaded_image_needs_style_boards():
    with pytest.raises(ValueError, match="style boards"):
        prompts.from_name(CODE_D, bolt(), "bolt", "bolt", "An iron bolt.", reference_layer=None)


def test_cli_renders_a_spec(tmp_path):
    spec = {"d": CODE_D, "asset": {"kind": "image", "file": "projectiles/bolt.png", "size": [48, 32], "cell": 16},
            "stem": "bolt", "source": "bolt", "description": "An iron bolt, point to the right.",
            "boards": list(BOLT_BOARDS), "reference_layer": None, "scales": {}, "standing": "standing.png",
            "whose": BRO_WHOSE}
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(spec))
    out = tmp_path / "prompt.md"
    assert prompts.main(["from_name", str(path), "-o", str(out)]) == 0
    assert out.read_text() == golden("code-image-from-name")


def test_cli_rejects_an_unknown_asset_kind(tmp_path, capsys):
    path = tmp_path / "spec.json"
    path.write_text(json.dumps({"d": "/r", "asset": {"kind": "poster", "file": "p.png"}, "stem": "s",
                                "source": "s", "description": "x"}))
    assert prompts.main(["from_name", str(path)]) == 2
    assert "asset kind" in capsys.readouterr().err
