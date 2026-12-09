"""make_source.lua builds a layered Aseprite source at the asset's own size; skipped when no Aseprite is found."""
import os
import shutil
import struct
import subprocess

import pytest
from PIL import Image

LUA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "make_source.lua")


def find_aseprite():
    env = os.environ.get("ASEPRITE_PATH")
    if env and os.path.isfile(env):
        return env
    return shutil.which("aseprite")


ASEPRITE = find_aseprite()
pytestmark = pytest.mark.skipif(ASEPRITE is None, reason="no Aseprite in ASEPRITE_PATH or on PATH")


def build(tmp_path, width, height, frames, layers, visible, cells=""):
    out = tmp_path / "source.aseprite"
    params = {"width": width, "height": height, "frames": frames, "layers": layers, "visible": visible,
              "cells": cells, "out": out}
    cmd = [ASEPRITE, "--batch"]
    for k, v in params.items():
        cmd += ["--script-param", f"{k}={v}"]
    subprocess.run(cmd + ["--script", LUA], check=True, capture_output=True, timeout=120)
    return out


def header(path):
    _, magic, frames, width, height = struct.unpack("<IHHHH", path.read_bytes()[:12])
    assert magic == 0xA5E0
    return frames, width, height


def layers(path):
    out = subprocess.run([ASEPRITE, "--batch", "--all-layers", "--list-layers", str(path)],
                         check=True, capture_output=True, text=True, timeout=120)
    return out.stdout.split()


def exported(tmp_path, path):
    subprocess.run([ASEPRITE, "--batch", str(path), "--save-as", str(tmp_path / "frame{frame}.png")],
                   check=True, capture_output=True, timeout=120)
    return sorted(tmp_path.glob("frame*.png"))


def test_avatar_128x64_two_frames_with_reference_layer(tmp_path):
    for k, cell in enumerate((10, 11)):
        Image.new("RGBA", (128, 64), (40 * k, 200, 30, 255)).save(tmp_path / f"ref_{k}_cell{cell}.png")
    Image.new("RGBA", (128, 64), (0, 0, 0, 0)).save(tmp_path / "blank.png")
    source = build(tmp_path, 128, 64, 2, f"reference={tmp_path}/ref_{{k}}_cell{{c}}.png,draw={tmp_path}/blank.png",
                   "reference", cells="10;11")
    assert header(source) == (2, 128, 64)
    assert layers(source) == ["reference", "draw"]
    frames = exported(tmp_path, source)
    assert [Image.open(f).size for f in frames] == [(128, 64), (128, 64)]
    assert [Image.open(f).convert("RGBA").getpixel((5, 5)) for f in frames] == [(0, 200, 30, 255), (40, 200, 30, 255)]


def test_icon_16x16_single_image(tmp_path):
    Image.new("RGBA", (16, 16), (255, 0, 0, 255)).save(tmp_path / "icon.png")
    source = build(tmp_path, 16, 16, 1, f"original={tmp_path}/icon.png", "original")
    assert header(source) == (1, 16, 16)
    assert layers(source) == ["original"]


def dot(path, xy, color, size=(32, 32)):
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    image.putpixel(xy, color)
    image.save(path)


def test_several_layers_stay_visible_over_hidden_references(tmp_path):
    for k in range(2):
        dot(tmp_path / f"original_{k}.png", (1, 1), (9, 9, 9, 255))
        dot(tmp_path / f"rest_{k}.png", (20, 20), (200, 0, 0, 255))
        dot(tmp_path / f"part_{k}.png", (5, 5 + k), (0, 0, 200, 255))
    dot(tmp_path / "body_cell70.png", (2, 2), (0, 200, 0, 255))
    spec = ",".join(f"{n}={tmp_path}/{f}" for n, f in (
        ("body-cell70", "body_cell70.png"), ("original", "original_{k}.png"), ("rest", "rest_{k}.png"),
        ("part", "part_{k}.png")))
    source = build(tmp_path, 32, 32, 2, spec, "rest,part", cells="0;1")
    assert header(source) == (2, 32, 32)
    assert layers(source) == ["body-cell70", "original", "rest", "part"]
    frames = exported(tmp_path, source)
    for k, path in enumerate(frames):
        image = Image.open(path).convert("RGBA")
        shown = {(x, y) for y in range(32) for x in range(32) if image.getpixel((x, y))[3]}
        assert shown == {(20, 20), (5, 5 + k)}


def test_a_layer_given_a_position_places_its_images_there(tmp_path):
    dot(tmp_path / "standing.png", (10, 3), (200, 0, 0, 255), size=(41, 32))
    source = build(tmp_path, 32, 32, 1, f"standing@-8:2={tmp_path}/standing.png", "standing")
    [frame] = exported(tmp_path, source)
    image = Image.open(frame).convert("RGBA")
    assert image.size == (32, 32)
    assert {(x, y) for y in range(32) for x in range(32) if image.getpixel((x, y))[3]} == {(2, 5)}


def test_an_empty_pattern_gives_a_blank_canvas_holding_the_layer(tmp_path):
    source = build(tmp_path, 512, 256, 1, "cutscene-sprite=", "cutscene-sprite")
    assert header(source) == (1, 512, 256)
    assert layers(source) == ["cutscene-sprite"]


def test_missing_size_is_an_error(tmp_path):
    Image.new("RGBA", (16, 16)).save(tmp_path / "icon.png")
    cmd = [ASEPRITE, "--batch", "--script-param", "frames=1", "--script-param", f"layers=a={tmp_path}/icon.png",
           "--script-param", f"out={tmp_path}/s.aseprite", "--script", LUA]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    assert out.returncode != 0
    assert "missing --script-param width" in out.stdout + out.stderr
    assert not (tmp_path / "s.aseprite").exists()
