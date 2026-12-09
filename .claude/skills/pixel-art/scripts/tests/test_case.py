"""Case staging of an image in a plain folder writes every input its builder names, from a synthetic cache."""
import io
import json
import os
import struct
import sys
import types
import zlib
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cache  # noqa: E402
import case  # noqa: E402
import config  # noqa: E402
import extract  # noqa: E402
import inputs  # noqa: E402
import prompts  # noqa: E402
import run  # noqa: E402
from helpers import aseprite_stub  # noqa: E402

BROS = ["RAMBO_anim", "BRONAN_anim", "BroMax_anim"]


def use_aseprite(tmp_path, monkeypatch, path):
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"aseprite": str(path)} if path else {}))
    monkeypatch.setenv(config.ENV_OVERRIDE, str(cfg))


@pytest.fixture(autouse=True)
def aseprite(tmp_path, monkeypatch):
    """A stub Aseprite through the config file; returns the file its calls are logged to."""
    (tmp_path / "stub").mkdir()
    stub, calls = aseprite_stub(tmp_path / "stub")
    use_aseprite(tmp_path, monkeypatch, stub)
    return calls


def source_params(record):
    args = record["make_source"]
    return dict(args[i + 1].split("=", 1) for i, a in enumerate(args) if a == "--script-param")


@pytest.fixture
def cache_root(tmp_path, monkeypatch):
    """A cache extraction writes from synthetic textures: three playable bros standing, with no gun."""
    root = tmp_path / "cache"
    textures, sheets, pairing = {}, {}, {}
    for n, texture in enumerate(BROS):
        sheet = Image.new("RGBA", (1024, 512), (0, 0, 0, 0))
        for y in range(16, 31):
            sheet.putpixel((12 + n, y), (40, 90, 160, 255))
        textures[texture] = [extract.Texture(texture, sheet.width, sheet.height, lambda sheet=sheet: sheet)]
        sheets[texture] = {"hero": f"Hero{n}", "bro": f"Bro {n}", "variant": "", "playable": True, "class": "Rambro"}
        pairing[texture] = {"gun": None, "reason": "no gun"}
    maps = {"sheets": sheets, "gun-pairing": pairing, "avatars": {}, "special-icons": {}, "cutscenes": {}}
    extract.build(textures, [], root, maps=maps)
    monkeypatch.setenv(cache.ENV_OVERRIDE, str(root))
    return root


@pytest.fixture
def folder(tmp_path):
    """A plain folder that holds no bro project."""
    path = tmp_path / "art"
    path.mkdir()
    return path


def code_image(**extra):
    return {"kind": "image", "file": "projectiles/bolt.png", **extra}


def staged(folder, start, asset, **extra):
    d = case.stage(case.Unit(start=start, project=str(folder), case=f"{start}-1", asset=asset, **extra))
    record = json.loads((d / "case.json").read_text())
    return d, record, json.loads((d / "spec.json").read_text())


def rendered(start, spec, **session):
    return prompts.build_from_spec(start, dict(spec, **session))


SMALL_CHANGE = {"anim": "bolt", "cells": [0], "note": "Too blunt.", "ask": "Sharpen it.",
                "facts": ["The bolt flies right."], "keep": ["Its colors."],
                "references": "the liked frame `{d}/inputs/liked_cell1.png`",
                "layers": "The source file has `edit` and `original`.", "edit_layer": "edit",
                "check": "it reads sharper", "fault": "reads as too blunt", "palette": "its colors"}

CODE_IMAGES = [(code_image(size=[48, 16]), (48, 16), "one 48x16 image"),
               (code_image(size=[48, 32], cell=16), (48, 32), "6 frames of 16x16, 3 to a row")]


@pytest.mark.parametrize("asset,size,layout", CODE_IMAGES, ids=["one-frame", "frame-grid"])
def test_from_name_stages_an_image_of_no_bro_in_a_plain_folder(folder, cache_root, asset, size, layout):
    d, record, spec = staged(folder, "from_name", asset)
    assert d == (folder / "pixel-art-runs" / "from_name-1").resolve()
    assert (folder / "pixel-art-runs" / ".gitignore").read_text() == "*\n"
    prompt = rendered("from_name", spec, description="An iron bolt.")
    assert case.missing(d, prompt) == []
    assert prompt.startswith(f"I want to use Aseprite to draw a pixel image for Broforce: the bolt, on one "
                             f"{size[0]}x{size[1]} image.\n")
    assert layout in prompt and f"(1 frame, {size[0]}x{size[1]}" in prompt
    assert "standing" not in spec and "standing.png" not in prompt and "bro this image belongs to" not in prompt
    assert record["boards"] == spec["boards"] == ["vanilla_standing_composites_1.png"]
    params = source_params(record)
    assert (int(params["width"]), int(params["height"]), params["frames"]) == (*size, "1")
    assert params["layers"] == "bolt=" and params["visible"] == "bolt"
    assert not (folder / "projectiles").exists()


def test_small_change_stages_an_image_of_no_bro_in_a_plain_folder(folder, cache_root):
    target = folder / "projectiles" / "bolt.png"
    target.parent.mkdir()
    Image.new("RGBA", (48, 32), (9, 9, 9, 255)).save(target)
    d, record, spec = staged(folder, "small_change", code_image(size=[48, 32], cell=16), edit_layer="edit",
                             references=({"name": "liked", "cells": [1]},))
    prompt = rendered("small_change", spec, change=SMALL_CHANGE)
    assert case.missing(d, prompt) == []
    assert (d / "inputs" / "original.png").is_file() and (d / "inputs" / "liked_cell1.png").is_file()
    assert prompt.startswith("A small adjustment to the finished bolt, `projectiles/bolt.png`.\n")
    assert "reads as the bolt" in prompt and "exactly 48x32" in prompt
    params = source_params(record)
    assert params["visible"] == "edit" and params["layers"].startswith("original=")
    scripts = Path(case.__file__).resolve().parent
    assert [line.split('"')[1] for line in record["commands"]] == [str(scripts / "prompts.py"), str(scripts / "case.py")]


def test_small_change_on_an_image_the_folder_lacks_is_refused(folder, cache_root):
    with pytest.raises(case.CaseError, match="the folder has no bolt"):
        case.stage(case.Unit("small_change", str(folder), "c", code_image(size=[16, 16])))


@pytest.mark.parametrize("extra,said", [
    ({}, 'needs "size": \\[W, H\\]'),
    ({"size": [0, 16]}, 'needs "size"'),
    ({"size": [16, -1]}, 'needs "size"'),
    ({"size": [16]}, 'needs "size"'),
    ({"size": [16.5, 16]}, 'needs "size"'),
    ({"size": [1793, 16]}, "over the input cap of 1792 px"),
    ({"size": [16, 1793]}, "over the input cap of 1792 px"),
    ({"size": [48, 16], "cell": 15}, "a 15x15 frame cell does not divide the 48x16"),
    ({"size": [48, 16], "cell": [16, 10]}, "a 16x10 frame cell does not divide the 48x16"),
    ({"size": [48, 16], "cell": 0}, "frame cell: a cell is a positive integer"),
], ids=["missing", "zero", "negative", "one-side", "fractional", "wide", "tall", "cell-square", "cell-pair",
        "cell-zero"])
def test_a_code_loaded_image_with_a_bad_size_or_cell_is_refused_and_leaves_no_case(folder, cache_root, tmp_path,
                                                                                   capsys, extra, said):
    with pytest.raises(case.CaseError, match=said):
        case.stage(case.Unit("from_name", str(folder), "bad", code_image(**extra)))
    assert not (folder / "pixel-art-runs").exists()
    path = tmp_path / "stage.json"
    path.write_text(json.dumps({"start": "from_name", "project": str(folder), "case": "bad",
                                "asset": code_image(**extra)}))
    assert case.main(["stage", str(path)]) == 2
    assert capsys.readouterr().err.startswith("case.py: ")


def test_a_reference_to_cells_of_a_whole_image_with_no_cell_is_refused_and_leaves_no_case(folder, cache_root,
                                                                                         tmp_path, capsys):
    Image.new("RGBA", (16, 16), (9, 9, 9, 255)).save(folder / "bolt.png")
    path = tmp_path / "stage.json"
    path.write_text(json.dumps({"start": "small_change", "project": str(folder), "case": "ref",
                                "asset": {"kind": "image", "file": "bolt.png", "size": [16, 16]},
                                "references": [{"name": "liked", "cells": [0], "sheet": "asset"}]}))
    assert case.main(["stage", str(path)]) == 2
    err = capsys.readouterr().err
    assert err.startswith("case.py: reference 'liked' names cells of the ") and "has no cell to reference" in err
    assert not (folder / "pixel-art-runs").exists()


@pytest.mark.parametrize("extra,staged_size", [({"size": [16, 16], "cell": 16}, "16x16"), ({"size": [48, 16]}, "48x16")],
                         ids=["one-frame-of-a-strip", "half-the-strip"])
def test_small_change_on_a_code_loaded_image_not_at_its_size_is_refused_naming_both(folder, cache_root, tmp_path,
                                                                                    capsys, extra, staged_size):
    Image.new("RGBA", (96, 16), (9, 9, 9, 255)).save(folder / "strip.png")
    path = tmp_path / "stage.json"
    path.write_text(json.dumps({"start": "small_change", "project": str(folder), "case": "strip",
                                "asset": {"kind": "image", "file": "strip.png", **extra}}))
    assert case.main(["stage", str(path)]) == 2
    err = capsys.readouterr().err
    assert f"the folder's strip.png is 96x16 and the staged image {staged_size}" in err
    assert not (folder / "pixel-art-runs").exists()


@pytest.mark.parametrize("file_size,extra,staged_size", [
    ((96, 16), {"size": [16, 16], "cell": 16}, "16x16"), ((96, 16), {"size": [48, 16]}, "48x16"),
    ((16, 48), {"size": [16, 16]}, "16x16")], ids=["one-frame-of-a-strip", "half-the-strip", "taller"])
def test_from_name_over_a_larger_code_loaded_image_is_refused_naming_both(folder, cache_root, tmp_path, capsys,
                                                                          file_size, extra, staged_size):
    Image.new("RGBA", file_size, (9, 9, 9, 255)).save(folder / "strip.png")
    path = tmp_path / "stage.json"
    path.write_text(json.dumps({"start": "from_name", "project": str(folder), "case": "strip",
                                "asset": {"kind": "image", "file": "strip.png", **extra}}))
    assert case.main(["stage", str(path)]) == 2
    err = capsys.readouterr().err
    assert f"strip.png is {file_size[0]}x{file_size[1]} and the staged image {staged_size}" in err
    assert not (folder / "pixel-art-runs").exists()


def test_from_name_over_a_smaller_placeholder_of_a_code_loaded_image_stages(folder, cache_root):
    Image.new("RGBA", (16, 16), (9, 9, 9, 255)).save(folder / "strip.png")
    _, record, _ = staged(folder, "from_name", {"kind": "image", "file": "strip.png", "size": [96, 16], "cell": 16})
    params = source_params(record)
    assert (params["width"], params["height"]) == ("96", "16")



def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


SRGB, GAMA = chunk(b"sRGB", b"\x00"), chunk(b"gAMA", struct.pack(">I", 45455))


def png_with(path, size, *color):
    """Saves a PNG at path carrying the whole chunks `color` right after IHDR; returns its bytes."""
    buffer = io.BytesIO()
    Image.new("RGBA", size, (9, 9, 9, 255)).save(buffer, format="PNG")
    data = buffer.getvalue()
    data = data[:33] + b"".join(color) + data[33:]
    path.write_bytes(data)
    return data


def color_chunks(data):
    chunks, _ = run.png_chunks(data)
    return [raw for kind, raw in chunks if kind in run.COLOR_CHUNKS]


def fake_run(d, monkeypatch):
    """Runs run.py over case d with a stand-in session that exports a frame the way Aseprite does, with an sRGB
    chunk; returns the export's bytes."""
    frame = d / "out" / "frames" / "export.png"

    def popen(args, stdout=None, **_):
        stdout.write(json.dumps({"is_error": False, "session_id": "s", "total_cost_usd": 1.0,
                                 "duration_ms": 1000}).encode())
        frame.parent.mkdir(parents=True, exist_ok=True)
        png_with(frame, (16, 16), SRGB)
        return types.SimpleNamespace(pid=1, wait=lambda: 0)

    monkeypatch.setattr(run, "resolve_tools", lambda *a: ("claude", "server", "aseprite"))
    monkeypatch.setattr(run.subprocess, "Popen", popen)
    (d / "prompt.md").write_text("Draw it.\n")
    assert run.main([str(d)]) == 0
    return frame.read_bytes()


@pytest.mark.parametrize("color", [(GAMA, SRGB), ()], ids=["srgb-and-gama", "none"])
def test_a_small_change_exports_carry_the_original_images_color_chunks(folder, cache_root, monkeypatch, color):
    (folder / "projectiles").mkdir()
    png_with(folder / "projectiles" / "bolt.png", (48, 16), *color)
    d, _, _ = staged(folder, "small_change", code_image(size=[48, 16]))
    (folder / "projectiles" / "bolt.png").unlink()
    exported = fake_run(d, monkeypatch)
    assert color_chunks(exported) == list(color)
    assert [kind for kind, _ in run.png_chunks(exported)[0]][:len(color) + 1] == [b"IHDR", *(c[4:8] for c in color)]


def test_a_from_name_with_no_existing_file_exports_no_color_chunks(folder, cache_root, monkeypatch):
    d, record, _ = staged(folder, "from_name", code_image(size=[48, 16]))
    assert "color_chunks" not in record
    assert color_chunks(fake_run(d, monkeypatch)) == []


def test_a_from_name_over_a_placeholder_exports_the_placeholders_color_chunks(folder, cache_root, monkeypatch):
    png_with(folder / "strip.png", (16, 16), SRGB, GAMA)
    d, _, _ = staged(folder, "from_name", {"kind": "image", "file": "strip.png", "size": [96, 16], "cell": 16})
    assert color_chunks(fake_run(d, monkeypatch)) == [SRGB, GAMA]


def test_standing_boards_split_within_the_cap_at_full_scale():
    images = [Image.new("RGBA", (40, 36), (1, 2, 3, 255))] * 100
    boards = case._labeled_boards(images, ["x"] * 100)
    assert len(boards) > 1
    assert all(inputs.fits(*b.size) for b in boards)


def check_case(tmp_path):
    d = (tmp_path / "pixel-art-runs" / "c").resolve()
    (d / "inputs").mkdir(parents=True)
    (d / "inputs/a_0_cell3.png").write_bytes(b"")
    prompt = (f"`{d}/inputs/a_<k>_cell<c>.png`, `{d}/inputs/b.png`, `{d}/out/x.aseprite`, `{d}/inputs/`, "
              f"`frames/x.png`")
    (tmp_path / "prompt.md").write_text(prompt)
    return d


def test_check_lists_a_missing_named_file(tmp_path, capsys):
    d = check_case(tmp_path)
    assert case.main(["check", str(d), str(tmp_path / "prompt.md")]) == 1
    assert capsys.readouterr().out == f"missing: {d}/inputs/b.png\n"


def test_check_resolves_a_relative_case_dir(tmp_path, capsys, monkeypatch):
    d = check_case(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert case.main(["check", "pixel-art-runs/c", str(tmp_path / "prompt.md")]) == 1
    assert capsys.readouterr().out == f"missing: {d}/inputs/b.png\n"


def test_check_resolves_a_symlinked_case_dir(tmp_path, capsys):
    d = check_case(tmp_path)
    link = tmp_path / "link"
    link.symlink_to(d, target_is_directory=True)
    assert case.main(["check", str(link), str(tmp_path / "prompt.md")]) == 1
    assert capsys.readouterr().out == f"missing: {d}/inputs/b.png\n"


def test_check_fails_when_the_prompt_names_nothing_under_the_case_dir(tmp_path, capsys):
    check_case(tmp_path)
    other = tmp_path / "pixel-art-runs" / "other"
    other.mkdir()
    assert case.main(["check", str(other), str(tmp_path / "prompt.md")]) == 2
    assert "names no path under" in capsys.readouterr().err
