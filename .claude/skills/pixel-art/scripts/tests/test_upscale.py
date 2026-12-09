"""upscale.py's scaling, centering, review sheet and refusals, on small synthetic PNGs."""
import os
import sys

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import upscale  # noqa: E402

RED = (255, 0, 0, 255)
BLUE = (0, 0, 255, 255)
CLEAR = (0, 0, 0, 0)


def drawing(tmp_path, size=(16, 16), box=(3, 2, 13, 14), name="drawing.png"):
    """A drawing of the given size with an opaque red box and one blue pixel at the box's top-left corner."""
    im = Image.new("RGBA", size, CLEAR)
    for x in range(box[0], box[2]):
        for y in range(box[1], box[3]):
            im.putpixel((x, y), RED)
    im.putpixel(box[:2], BLUE)
    path = tmp_path / name
    im.save(path)
    return path


def run(tmp_path, *extra, **kw):
    src = drawing(tmp_path, **kw)
    out = tmp_path / "out.png"
    return src, out, upscale.main([str(src), str(out), *extra])


def test_factor_and_centering(tmp_path):
    src, out, code = run(tmp_path)
    assert code == 0
    icon = Image.open(out)
    assert icon.size == (256, 256)
    assert icon.getchannel("A").getbbox() == (28, 8, 228, 248)


def test_canvas_is_transparent_outside_the_drawing(tmp_path):
    _, out, _ = run(tmp_path)
    icon = Image.open(out)
    assert icon.mode == "RGBA"
    assert icon.getpixel((0, 0)) == CLEAR
    assert icon.getpixel((255, 255)) == CLEAR
    assert icon.getpixel((27, 100)) == CLEAR
    assert icon.getpixel((228, 100)) == CLEAR


def test_nearest_neighbor_keeps_pixels_exact(tmp_path):
    _, out, _ = run(tmp_path)
    icon = Image.open(out)
    assert icon.getpixel((28, 8)) == BLUE
    assert icon.getpixel((47, 27)) == BLUE
    assert icon.getpixel((48, 8)) == RED
    assert icon.getpixel((28, 28)) == RED
    assert {c for _, c in icon.getcolors()} == {CLEAR, RED, BLUE}


def test_leftover_space_is_split_evenly(tmp_path):
    _, out, _ = run(tmp_path, size=(40, 40), box=(1, 1, 8, 8))
    assert Image.open(out).getchannel("A").getbbox() == (9, 9, 247, 247)


def test_printed_line(tmp_path, capsys):
    src, out, _ = run(tmp_path)
    assert capsys.readouterr().out == (f"{src}: 16x16, opaque box 10x12, alpha values [0, 255], 2 colors, "
                                       f"scale 20x -> {out}\n")


def test_printed_line_lists_partial_alpha(tmp_path, capsys):
    path = tmp_path / "soft.png"
    im = Image.new("RGBA", (4, 4), CLEAR)
    im.putpixel((1, 1), (10, 20, 30, 128))
    im.putpixel((2, 1), (10, 20, 30, 255))
    im.save(path)
    out = tmp_path / "out.png"
    assert upscale.main([str(path), str(out)]) == 0
    assert capsys.readouterr().out == (f"{path}: 4x4, opaque box 2x1, alpha values [0, 128, 255], 1 colors, "
                                       f"scale 120x -> {out}\n")


def test_no_opaque_pixel_exits_one(tmp_path, capsys):
    path = tmp_path / "empty.png"
    Image.new("RGBA", (8, 8), CLEAR).save(path)
    out = tmp_path / "out.png"
    assert upscale.main([str(path), str(out)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"upscale.py: {path} has no opaque pixel\n"
    assert not out.exists()


def test_opaque_box_over_240_exits_one(tmp_path, capsys):
    path = tmp_path / "big.png"
    Image.new("RGBA", (241, 10), RED).save(path)
    out = tmp_path / "out.png"
    assert upscale.main([str(path), str(out)]) == 1
    err = capsys.readouterr().err
    assert err == f"upscale.py: the opaque box of {path} is 241x10, over 240 px on a side\n"
    assert not out.exists()


def test_box_of_exactly_240_is_scaled_by_one(tmp_path):
    path = tmp_path / "fit.png"
    Image.new("RGBA", (240, 10), RED).save(path)
    out = tmp_path / "out.png"
    assert upscale.main([str(path), str(out)]) == 0
    assert Image.open(out).getchannel("A").getbbox() == (8, 123, 248, 133)


def test_review_sheet_size_and_backdrops(tmp_path):
    review = tmp_path / "review.png"
    _, out, code = run(tmp_path, "--review", str(review))
    assert code == 0
    sheet = Image.open(review)
    assert sheet.size == (256 + 64 + 32 + 10 + 50, 520)
    assert sheet.getpixel((0, 0)) == (40, 40, 40, 255)
    assert sheet.getpixel((sheet.width - 1, 255)) == (40, 40, 40, 255)
    assert sheet.getpixel((0, 264)) == (235, 235, 235, 255)
    assert sheet.getpixel((sheet.width - 1, 519)) == (235, 235, 235, 255)
    assert sheet.getpixel((0, 258)) == (128, 128, 128, 255)


def test_review_sheet_shows_the_drawing_at_real_size(tmp_path):
    review = tmp_path / "review.png"
    run(tmp_path, "--review", str(review))
    sheet = Image.open(review)
    assert sheet.getpixel((382, 120)) == BLUE
    assert sheet.getpixel((383, 121)) == RED
    assert sheet.getpixel((382 + 10, 120)) == (40, 40, 40, 255)


def test_no_review_sheet_without_the_option(tmp_path):
    run(tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["drawing.png", "out.png"]


def test_unreadable_drawing_exits_one(tmp_path, capsys):
    assert upscale.main([str(tmp_path / "missing.png"), str(tmp_path / "out.png")]) == 1
    assert capsys.readouterr().err.startswith("upscale.py: ")
