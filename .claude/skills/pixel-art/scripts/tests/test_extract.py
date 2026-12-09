"""Extraction's cache writing and gun placement, on synthetic textures and prefabs (no UnityPy, no game)."""
import json
import os
import re
import sys

import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cache  # noqa: E402
import extract  # noqa: E402
import seat  # noqa: E402

RED = (255, 0, 0, 255)
GUN_PIXEL = (10, 12)


def sprite(cell=32, anchor=4, offset=(0, 15)):
    return {"anchor": anchor, "width": cell, "height": cell, "offset": list(offset), "cell": [cell, cell]}


def body_sheet():
    im = Image.new("RGBA", (1024, 512), (0, 0, 0, 0))
    for c in range(0, 96):
        r, col = divmod(c, 32)
        im.putpixel((col * 32, r * 32), (0, 0, 255, 255))
    return im


def gun_sheet():
    im = Image.new("RGBA", (1024, 64), (0, 0, 0, 0))
    im.putpixel(GUN_PIXEL, RED)
    return im


def tex(name, image):
    return extract.Texture(name, image.width, image.height, lambda: image)


def maps_for(sheets, gun_pairing=None, avatars=None):
    return {"sheets": sheets, "gun-pairing": gun_pairing or {}, "avatars": avatars or {}, "special-icons": {},
            "cutscenes": {}}


def red_at(image):
    found = [(x, y) for y in range(image.height) for x in range(image.width) if image.getpixel((x, y)) == RED]
    assert len(found) == 1
    return found[0]


def body_origin(image):
    return next((x, y) for y in range(image.height) for x in range(image.width)
                if image.getpixel((x, y)) == (0, 0, 255, 255))


@pytest.mark.parametrize("cls,texture", [("TheBrolander", "The Brolander_anim"), ("BronanTheBrobarian", "BRONAN_anim")])
def test_seat_composite_applies_class_idle_offset_once(tmp_path, cls, texture):
    textures = {texture: [tex(texture, body_sheet())], "gun": [tex("gun", gun_sheet())]}
    prefabs = [{"class": cls, "body_texture": texture, "gun_texture": "gun", "body": sprite(), "gun": sprite(),
                "use_new_frames": True}]
    maps = maps_for({texture: {"hero": None, "bro": cls, "variant": "", "playable": True, "class": cls}})
    index = extract.build(textures, prefabs, tmp_path, maps=maps)
    gun = index["sheets"][texture]["gun"]
    assert gun["class_offset"] == [3, 0]
    assert gun["placement"] == [3, 0]
    entry = index["sheets"][texture]
    for rel, height in [(entry["standing"], 0)] + [(p["image"], p["height"]) for p in entry["seat"]["pairings"]]:
        im = Image.open(tmp_path / rel).convert("RGBA")
        ox, oy = body_origin(im)
        x, y = red_at(im)
        assert (x - ox, y - oy) == (GUN_PIXEL[0] + 3, GUN_PIXEL[1] - height)


def test_seat_pairings_are_the_jump_frames_at_their_gun_heights(tmp_path):
    textures = {"b": [tex("b", body_sheet())], "gun": [tex("gun", gun_sheet())]}
    prefabs = [{"class": "Rambro", "body_texture": "b", "gun_texture": "gun", "body": sprite(), "gun": sprite()}]
    index = extract.build(textures, prefabs, tmp_path, maps=maps_for({"b": {"playable": True, "class": "Rambro"}}))
    got = {(p["body_cell"], p["height"]) for p in index["sheets"]["b"]["seat"]["pairings"]}
    assert got == {(c, 0) for c in (64, 65, 66, 70, 71, 72)} | {(c, h) for h in (1, 2) for c in (67, 68, 69, 73, 74, 75)}


def test_prefab_offsets_and_class_offset_add_once():
    gun = sprite(offset=(2, 15))
    assert seat.gun_placement(sprite(), gun, (5, 4)) == (7, -4)
    assert seat.gun_placement(sprite(), sprite(anchor=7, offset=(0, -1)), (0, 0)) == (0, 0)


def test_gun_and_class_come_from_the_prefab_of_the_mapped_class(tmp_path):
    textures = {"b": [tex("b", body_sheet())], "gun": [tex("gun", gun_sheet())], "other": [tex("other", gun_sheet())]}
    prefabs = [{"class": "BroshipTrooper", "body_texture": "b", "gun_texture": "other", "body": sprite(), "gun": sprite()},
               {"class": "Rambro", "body_texture": "b", "gun_texture": "gun", "body": sprite(), "gun": sprite()}]
    index = extract.build(textures, prefabs, tmp_path, maps=maps_for({"b": {"playable": True, "class": "Rambro"}}))
    assert index["sheets"]["b"]["gun"]["texture"] == "gun"
    assert index["sheets"]["b"]["gun"]["class"] == "Rambro"


def test_variant_pairs_through_another_sheets_prefab_and_gunless_variant_has_no_seat(tmp_path):
    textures = {"b": [tex("b", body_sheet())], "v": [tex("v", body_sheet())], "n": [tex("n", body_sheet())],
                "gun": [tex("gun", gun_sheet())], "vgun": [tex("vgun", gun_sheet())]}
    prefabs = [{"class": "Blade", "body_texture": "b", "gun_texture": "gun", "body": sprite(), "gun": sprite()}]
    maps = maps_for({"b": {"class": "Blade"}, "v": {}, "n": {}},
                    {"v": {"gun": "vgun", "placement_from": "b"}, "n": {"gun": None, "reason": "armless"}})
    index = extract.build(textures, prefabs, tmp_path, maps=maps)
    assert index["sheets"]["v"]["gun"]["texture"] == "vgun"
    assert index["sheets"]["v"]["gun"]["placement"] == [4, 0]
    assert index["sheets"]["n"]["gun"] is None and "seat" not in index["sheets"]["n"]
    assert (tmp_path / index["sheets"]["n"]["standing"]).is_file()


def test_style_exports_match_name_and_size_and_misses_are_listed(tmp_path):
    icon, big = Image.new("RGBA", (16, 16)), Image.new("RGBA", (256, 256))
    textures = {"Broffy": [tex("Broffy", big), tex("Broffy", icon)]}
    maps = maps_for({}, avatars={"Broffy": {"texture": "Broffy", "size": [16, 16]},
                                 "Rambro": {"texture": "avatar_rambo 1", "size": [128, 64]}})
    index = extract.build(textures, [], tmp_path, maps=maps)
    assert Image.open(tmp_path / index["avatars"]["Broffy"]["image"]).size == (16, 16)
    assert index["missing"] == [{"kind": "avatars", "key": "Rambro", "reason": "texture avatar_rambo 1 [128, 64] not found"}]
    assert json.loads((tmp_path / cache.INDEX).read_text()) == index


def test_offset_table_cites_a_method_for_every_class():
    for cls, entry in seat.load_offsets().items():
        assert re.fullmatch(r"[A-Za-z]+\.SetGunPosition", entry["source"]), cls
        assert len(entry["offset"]) == 2


def test_every_mapped_sheet_class_has_an_offset():
    maps, offsets = extract.load_maps(), seat.load_offsets()
    classes = {e["class"] for e in maps["sheets"].values() if "class" in e}
    assert classes <= set(offsets)
    for texture, pairing in maps["gun-pairing"].items():
        assert texture in maps["sheets"]
        if pairing["gun"]:
            assert maps["sheets"][pairing["placement_from"]].get("class") in offsets
