"""Judging images from a run's output, for a sheet's frames and for a single image."""
import os
import sys

import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import judging  # noqa: E402

RED = (255, 0, 0, 255)
GREEN = (0, 200, 0, 255)
BACKDROP = (0x40, 0x40, 0x40)


def frame(path, boxes, size=(32, 32), color=RED):
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    for x0, y0, x1, y1 in boxes:
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                image.putpixel((x, y), color)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)


def test_a_sheet_run_s_frames_share_one_tight_box_on_the_backdrop_at_real_size(tmp_path):
    frames = tmp_path / "out" / "frames"
    frame(frames / "hero_jump_0_cell64.png", [(10, 8, 14, 20)])
    frame(frames / "hero_jump_1_cell65.png", [(12, 6, 17, 22)], color=GREEN)
    frame(frames / "hero_jump_2_cell66.png", [(11, 9, 13, 21)])
    judged = judging.judge(tmp_path / "out")
    assert [(j.name, j.frames, j.box) for j in judged] == [
        ("hero_jump", ((0, 64), (1, 65), (2, 66)), (10, 6, 18, 23))]
    out = tmp_path / "out" / "judging"
    with Image.open(out / "hero_jump_1x.png") as small:
        small = small.convert("RGB")
    tile_w, tile_h = 8 + 2 * judging.PAD, 17 + 2 * judging.PAD
    assert small.size == (3 * tile_w + 2 * judging.GAP, tile_h)
    pitch = tile_w + judging.GAP
    assert small.getpixel((0, 0)) == BACKDROP
    assert small.getpixel((judging.PAD + 0, judging.PAD + 2)) == RED[:3]
    assert small.getpixel((judging.PAD + 0, judging.PAD + 1)) == BACKDROP
    assert small.getpixel((pitch + judging.PAD + 2, judging.PAD + 0)) == GREEN[:3]
    assert small.getpixel((2 * pitch + judging.PAD + 1, judging.PAD + 3)) == RED[:3]
    assert small.getpixel((tile_w, 0)) == judging.SEPARATOR[:3]
    with Image.open(out / "hero_jump_12x.png") as big:
        assert big.size == (small.width * 12, small.height * 12)
        assert big.convert("RGB").resize(small.size, Image.NEAREST).tobytes() == small.tobytes()
    index = (out / "index.md").read_text()
    assert ("| `hero_jump_1x.png` | `frames/hero_jump_<k>_cell<c>.png` | 0: 64, 1: 65, 2: 66 | x 10-17, y 6-22 "
            f"| {small.width}x{small.height} | `hero_jump_12x.png` |") in index


def test_more_than_five_frames_wrap_into_rows(tmp_path):
    for k in range(7):
        frame(tmp_path / "frames" / f"roll_{k}_cell{k}.png", [(4, 4, 7, 7)])
    judging.judge(tmp_path)
    with Image.open(tmp_path / "judging" / "roll_1x.png") as small:
        side = 4 + 2 * judging.PAD
        assert small.size == (5 * side + 4 * judging.GAP, 2 * side + judging.GAP)


def test_a_single_image_is_cropped_to_its_own_art_and_enlarged_within_the_page(tmp_path):
    frame(tmp_path / "frames" / "avatar.png", [(3, 2, 124, 60)], size=(128, 64))
    frame(tmp_path / "frames" / "ray_standing.png", [(9, 4, 22, 31)])
    frame(tmp_path / "frames" / "cutscene.png", [(0, 0, 255, 255)], size=(256, 256))
    judged = {j.name: j for j in judging.judge(tmp_path, tmp_path / "look")}
    avatar = judged["avatar"]
    assert (avatar.shows, avatar.box, avatar.size) == ("avatar.png", (3, 2, 125, 61), (124, 61))
    assert avatar.scale == 12
    assert (judged["cutscene"].size, judged["cutscene"].scale) == ((258, 258), 2000 // 258)
    with Image.open(tmp_path / "look" / f"avatar_{avatar.scale}x.png") as big:
        assert big.size == (124 * avatar.scale, 61 * avatar.scale)
    with Image.open(tmp_path / "look" / "ray_standing_1x.png") as small:
        assert small.size == (16, 30)
        assert small.convert("RGB").getpixel((1, 1)) == RED[:3]
    assert judged["ray_standing"].scale == 12
    assert "| `avatar_1x.png` | `frames/avatar.png` | - | x 3-124, y 2-60 | 124x61 |" in (
        tmp_path / "look" / "index.md").read_text()


def test_a_run_with_no_frames_is_an_error(tmp_path):
    (tmp_path / "frames").mkdir()
    with pytest.raises(judging.JudgingError):
        judging.judge(tmp_path)
    assert judging.main([str(tmp_path)]) == 2
