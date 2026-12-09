"""Extracts base-game art from the person's own Broforce install into the per-user cache: the bro body and gun
sheets, the standing composites, the seat reference images, and the avatars, special icons and unlock-cutscene
portraits as style references, plus index.json listing what was written.

uv run --with UnityPy --with pillow --with numpy extract.py

Reads the game's data folder from the per-user config file (config.py set game_data DIR); writes to the cache
directory (BROFORCE_PIXEL_ART_CACHE overrides it). Everything is found by texture name through the maps in data/.
"""
import json
import os
import re
import sys
from collections import namedtuple
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cache  # noqa: E402
import config  # noqa: E402
import seat  # noqa: E402

DATA = Path(__file__).resolve().parent / "data"
Texture = namedtuple("Texture", "name width height load")
STYLE_KINDS = (("avatars", "avatars.json"), ("special_icons", "special-icons.json"), ("cutscenes", "cutscenes.json"))


class ExtractError(RuntimeError):
    pass


def load_maps(data=DATA):
    names = ["sheets", "gun-pairing"] + [f[:-5] for _, f in STYLE_KINDS]
    return {n: json.loads((Path(data) / f"{n}.json").read_text(encoding="utf-8")) for n in names}


def safe_name(name):
    return re.sub(r"[^\w.-]+", "_", name) + ".png"


def find(textures, name, size=None):
    for t in textures.get(name, ()):
        if size is None or (t.width, t.height) == tuple(size):
            return t
    return None


def _save(image, root, rel):
    path = Path(root) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
    return rel


def _prefab(prefabs, body_texture, cls):
    for p in prefabs:
        if p["body_texture"] == body_texture and p["class"] == cls:
            return p
    return None


def build(textures, prefabs, root, maps=None, offsets=None, game_data=""):
    """Writes the cache under root from the scanned textures (name -> [Texture]) and hero prefabs, and returns the
    index it wrote."""
    maps = load_maps() if maps is None else maps
    offsets = seat.load_offsets() if offsets is None else offsets
    root = Path(root)
    index = {"game_data": str(game_data), "sheets": {}, "missing": []}
    for kind, _ in STYLE_KINDS:
        index[kind] = {}

    def missing(kind, key, reason):
        index["missing"].append({"kind": kind, "key": key, "reason": reason})

    for texture, meta in maps["sheets"].items():
        body_tex = find(textures, texture)
        if body_tex is None:
            missing("sheet", texture, "texture not found")
            continue
        body_sheet = body_tex.load().convert("RGBA")
        entry = dict(meta, sheet=_save(body_sheet, root, f"sheets/{safe_name(texture)}"), gun=None)
        index["sheets"][texture] = entry
        manual = maps["gun-pairing"].get(texture)
        if manual is not None and manual.get("gun") is None:
            entry["gun_missing"] = manual.get("reason", "no gun")
            entry["standing"] = _save(body_sheet.crop((0, 0, 32, 32)), root, f"standing/{safe_name(texture)}")
            continue
        source = manual["placement_from"] if manual else texture
        cls = maps["sheets"].get(source, {}).get("class")
        prefab = _prefab(prefabs, source, cls)
        if prefab is None:
            missing("gun", texture, f"no {cls} prefab draws {source}")
            continue
        gun_name = manual["gun"] if manual else prefab["gun_texture"]
        gun_tex = find(textures, gun_name)
        if gun_tex is None:
            missing("gun", texture, f"gun texture {gun_name} not found")
            continue
        if cls not in offsets:
            missing("gun", texture, f"class {cls} has no entry in gun-offsets.json")
            continue
        class_offset = offsets[cls]["offset"]
        placement = seat.gun_placement(prefab["body"], prefab["gun"], class_offset)
        body_size = tuple(int(v) for v in prefab["body"]["cell"])
        gun_size = tuple(int(v) for v in prefab["gun"]["cell"])
        images = seat.seat_set(body_sheet, gun_tex.load().convert("RGBA"), body_size, gun_size, placement,
                               prefab.get("use_new_frames", True))
        stem = safe_name(texture)[:-4]
        entry["gun"] = {
            "texture": gun_name, "sheet": _save(gun_tex.load(), root, f"gun-sheets/{safe_name(gun_name)}"),
            "cell": list(gun_size), "body_cell": list(body_size), "class": cls, "class_offset": list(class_offset),
            "class_offset_source": offsets[cls]["source"], "placement": list(placement),
            "placement_from": source,
        }
        entry["standing"] = _save(images["standing"], root, f"standing/{stem}.png")
        entry["seat"] = {
            "strip": _save(images["strip"], root, f"seat/{stem}/strip.png"),
            "pairings": [{"body_cell": c, "height": h, "image": _save(im, root, f"seat/{stem}/b{c}_h{h}.png")}
                         for c, h, im in images["pairings"]],
        }

    for kind, file in STYLE_KINDS:
        folder = kind.replace("_", "-")
        for key, spec in maps[file[:-5]].items():
            tex = find(textures, spec["texture"], spec.get("size"))
            if tex is None:
                missing(kind, key, f"texture {spec['texture']} {spec.get('size')} not found")
                continue
            index[kind][key] = {"texture": spec["texture"],
                                "image": _save(tex.load(), root, f"{folder}/{safe_name(key)}")}
    cache.write_index(index, root)
    return index


def _component(ref):
    try:
        return ref.read() if hasattr(ref, "read") else ref.component.read()
    except Exception:
        return None


def _main_texture(go):
    for ref in go.m_Components:
        c = _component(ref)
        if c is None or c.object_reader.type.name not in ("MeshRenderer", "SkinnedMeshRenderer"):
            continue
        for m in c.m_Materials:
            try:
                env = dict(m.read().m_SavedProperties.m_TexEnvs)
                tex = env.get("_MainTex")
                if tex and tex.m_Texture:
                    return tex.m_Texture.read().m_Name
            except Exception:
                continue
    return None


def _sprite_sm(go):
    for ref in go.m_Components:
        c = _component(ref)
        if c is None or c.object_reader.type.name != "MonoBehaviour":
            continue
        try:
            if c.m_Script.read().m_ClassName == "SpriteSM":
                return c.object_reader.read_typetree()
        except Exception:
            continue
    return None


def _sprite(tree):
    off, pix = tree["offset"], tree["pixelDimensions"]
    return {"anchor": int(tree["anchor"]), "width": tree["width"], "height": tree["height"],
            "offset": [off["x"], off["y"]], "cell": [pix["x"], pix["y"]]}


def scan(env):
    """(textures, prefabs): every Texture2D by name, and every hero prefab's body and gun textures and sprites."""
    textures, prefabs = {}, []
    for o in env.objects:
        kind = o.type.name
        if kind == "Texture2D":
            d = o.read()
            textures.setdefault(d.m_Name, []).append(Texture(d.m_Name, d.m_Width, d.m_Height, lambda d=d: d.image))
        elif kind == "MonoBehaviour":
            try:
                tree = o.read_typetree()
            except Exception:
                continue
            if "gunSprite" not in tree or "heroType" not in tree or not tree["gunSprite"].get("m_PathID"):
                continue
            try:
                d = o.read()
                go = d.m_GameObject.read()
                gun_sm = d.gunSprite.read()
                gun_go = gun_sm.m_GameObject.read()
                body_tree, gun_tree = _sprite_sm(go), gun_sm.object_reader.read_typetree()
                record = {"class": d.m_Script.read().m_ClassName, "body_texture": _main_texture(go),
                          "gun_texture": _main_texture(gun_go), "body": _sprite(body_tree), "gun": _sprite(gun_tree),
                          "use_new_frames": bool(tree.get("useNewFrames", True))}
            except Exception:
                continue
            if record["body_texture"] and record["gun_texture"]:
                prefabs.append(record)
    return textures, prefabs


def main(argv):
    if any(a in ("-h", "--help") for a in argv):
        print(__doc__.strip())
        return 0
    if argv:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    game_data = config.load().get("game_data")
    if not game_data:
        raise ExtractError(f"no game data folder in {config.config_path()}; run: config.py set game_data DIR")
    if not os.path.isdir(game_data):
        raise ExtractError(f"game data folder {game_data} does not exist")
    import UnityPy

    root = cache.cache_dir()
    textures, prefabs = scan(UnityPy.load(game_data))
    index = build(textures, prefabs, root, game_data=game_data)
    counts = {k: len(index[k]) for k in ("sheets",) + tuple(k for k, _ in STYLE_KINDS)}
    seats = sum(1 for e in index["sheets"].values() if e.get("seat"))
    print(f"wrote {root}: " + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in counts.items()) + f", {seats} seat sets")
    for m in index["missing"]:
        print(f"missing {m['kind']} {m['key']}: {m['reason']}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (ExtractError, config.ConfigError) as e:
        print(f"extract.py: {e}", file=sys.stderr)
        sys.exit(1)
