"""Input preparation for drawing runs, on synthetic sheets and strips."""
import json
import os
import sys

import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import inputs  # noqa: E402
from inputs import Cell  # noqa: E402

RED = (255, 0, 0, 255)


def sheet_with(size, cell, filled, color=RED):
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    cols = size[0] // cell[0]
    for index in filled:
        r, c = divmod(index, cols)
        image.putpixel((c * cell[0] + 1, r * cell[1] + 2), color)
    return image


def all_pngs_fit(root):
    for path in root.rglob("*.png"):
        with Image.open(path) as image:
            assert max(image.size) <= 1792, path


def test_every_32_px_image_goes_to_8x_nearest_neighbor(tmp_path):
    cell = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    cell.putpixel((3, 5), RED)
    cell.save(tmp_path / "standing.png")
    prepared = inputs.prepare(tmp_path)
    with Image.open(tmp_path / "8x" / "standing.png") as big:
        assert big.size == (256, 256)
        assert big.getpixel((24, 40)) == RED and big.getpixel((31, 47)) == RED
        assert big.getpixel((32, 40))[3] == 0
    assert prepared.scales == {8: [[32, 32]]}


def test_small_references_are_upscaled_at_the_largest_factor_within_the_cap(tmp_path):
    Image.new("RGBA", (16, 16), RED).save(tmp_path / "icon.png")
    Image.new("RGBA", (128, 64), RED).save(tmp_path / "avatar.png")
    Image.new("RGBA", (256, 256), RED).save(tmp_path / "cutscene.png")
    Image.new("RGBA", (1000, 500), RED).save(tmp_path / "board.png")
    prepared = inputs.prepare(tmp_path)
    assert prepared.scales == {8: [[128, 64], [16, 16]], 7: [[256, 256]]}
    with Image.open(tmp_path / "8x" / "icon.png") as icon, Image.open(tmp_path / "7x" / "cutscene.png") as cut:
        assert icon.size == (128, 128) and cut.size == (1792, 1792)
    assert not list(tmp_path.glob("*x/board.png"))
    all_pngs_fit(tmp_path)


def test_sheet_crops_runs_of_contiguous_cells_at_8x_with_an_index(tmp_path):
    sheet_with((1024, 64), (32, 32), list(range(10)) + [12, 32, 33]).save(tmp_path / "sheet_partial.png")
    inputs.prepare(tmp_path, [inputs.Source("sheet_partial.png", Cell(32, 32), "body")])
    names = sorted(p.name for p in (tmp_path / "crops").iterdir())
    assert names == ["body_0-6.png", "body_12-12.png", "body_32-33.png", "body_7-9.png"]
    with Image.open(tmp_path / "crops" / "body_0-6.png") as crop:
        assert crop.size == (1792, 256)
        assert crop.getpixel((8, 16)) == RED
    index = (tmp_path / "crops_index.md").read_text()
    assert index.startswith("Cells are numbered from 0, left to right and top to bottom, 32 to a row on the 32x32 "
                            "sheets. Empty cells are in no crop.\n\n| crop | shows | numbers | size | scale |\n")
    assert "| `crops/body_0-6.png` | `sheet_partial.png`, cells | 0-6 | 1792x256 | 8x |" in index
    assert "| `crops/body_32-33.png` | `sheet_partial.png`, cells | 32-33 | 512x256 | 8x |" in index
    assert (tmp_path / "sheet_partial.png").exists()
    all_pngs_fit(tmp_path)


def test_strip_keeps_its_own_frame_size(tmp_path):
    sheet_with((512, 64), (64, 64), range(8)).save(tmp_path / "Wave.png")
    inputs.prepare(tmp_path, [inputs.Source("Wave.png", Cell(64, 64), sheet=False)])
    index = (tmp_path / "crops_index.md").read_text()
    assert "| `crops/Wave_0-2.png` | `Wave.png`, frames | 0-2 | 1536x512 | 8x |" in index
    assert "| `crops/Wave_6-7.png` | `Wave.png`, frames | 6-7 | 1024x512 | 8x |" in index
    assert not list(tmp_path.glob("*x/Wave.png"))


def test_real_size_strip_over_the_cap_is_relaid_out_in_rows(tmp_path):
    strip = Image.new("RGBA", (224 * 20, 128), (0, 0, 0, 0))
    for k in range(20):
        strip.putpixel((k * 224 + 100, 120), (k, 0, 0, 255))
    strip.save(tmp_path / "GhostTrap.png")
    prepared = inputs.prepare(tmp_path, [inputs.Source("GhostTrap.png", Cell(224, 128), sheet=False)])
    assert prepared.relaid == {"GhostTrap.png": 8}
    with Image.open(tmp_path / "GhostTrap.png") as laid:
        assert laid.size == (1792, 384)
        for k in range(20):
            assert laid.getpixel((k % 8 * 224 + 100, k // 8 * 128 + 120)) == (k, 0, 0, 255)
    index = (tmp_path / "crops_index.md").read_text()
    assert "| `crops/GhostTrap_9-9.png` | `GhostTrap.png`, frames | 9-9 | 1792x1024 | 8x |" in index
    all_pngs_fit(tmp_path)


def test_a_frame_over_the_cap_at_8x_is_cropped_at_a_lower_scale(tmp_path):
    sheet_with((300, 40), (300, 40), [0]).save(tmp_path / "Beam.png")
    inputs.prepare(tmp_path, [inputs.Source("Beam.png", Cell(300, 40), sheet=False)])
    assert "| `crops/Beam_0-0.png` | `Beam.png`, frames | 0-0 | 1500x200 | 5x |" in (tmp_path / "crops_index.md").read_text()


def test_sheet_over_the_cap_is_refused(tmp_path):
    Image.new("RGBA", (2048, 64), RED).save(tmp_path / "wide.png")
    with pytest.raises(inputs.InputError, match="over 1792"):
        inputs.prepare(tmp_path, [inputs.Source("wide.png", Cell(32, 32))])


def test_other_inputs_over_the_cap_are_refused(tmp_path):
    Image.new("RGBA", (1800, 10), RED).save(tmp_path / "board.png")
    with pytest.raises(inputs.InputError, match="board.png"):
        inputs.prepare(tmp_path)


def test_cli_prepare(tmp_path, capsys):
    run = tmp_path / "inputs"
    run.mkdir()
    Image.new("RGBA", (224 * 9, 128), RED).save(run / "Trap.png")
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"strips": [{"file": "Trap.png", "frame": [224, 128]}]}))
    assert inputs.main(["prepare", str(run), str(spec)]) == 0
    out = capsys.readouterr().out
    assert "Trap.png: re-laid out at real size, 8 frames to a row" in out
    assert "scales: {}" in out
    all_pngs_fit(run)
