"""Gun-over-body placement from a bro prefab's sprite geometry and its class's idle gun offset, and the standing
composite and seat reference images built from it. Needs Pillow only.

A sprite is a dict: anchor (SpriteBase.ANCHOR_METHOD as an int), width, height, offset [x, y] and cell [w, h].
"""
import json
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"

# TestVanDammeAnim.AnimateActualJumpingFrames: rising frames at gun height +0, falling and mid-air frames at +2 and +1.
JUMP_NEW = [(c, 0) for c in (64, 65, 66, 70, 71, 72)] + [(c, h) for h in (1, 2) for c in (67, 68, 69, 73, 74, 75)]
JUMP_LEGACY = [(1, 0), (2, 1), (2, 2)]
STRIP_GAP = 2


def load_offsets(path=None):
    """Class name -> {"offset": [x, y], "source": "Class.Method"}."""
    path = DATA / "gun-offsets.json" if path is None else Path(path)
    return json.loads(path.read_text(encoding="utf-8"))


def top_left(sprite):
    """The sprite's top-left corner in its transform's local units (y up), as SpriteBase.CalcEdges places it."""
    row, col = divmod(int(sprite["anchor"]), 3)
    left = (0.0, -0.5, -1.0)[col] * float(sprite["width"])
    top = (0.0, 0.5, 1.0)[row] * float(sprite["height"])
    return left + float(sprite["offset"][0]), top + float(sprite["offset"][1])


def gun_placement(body, gun, class_offset):
    """(dx, dy): pixels right of and below the body cell's top-left at which the gun cell's top-left sits at gun
    height +0, the class's idle offset included."""
    bx, by = top_left(body)
    gx, gy = top_left(gun)
    dx = gx + class_offset[0] - bx
    dy = by - (gy + class_offset[1])
    if dx != int(dx) or dy != int(dy):
        raise ValueError(f"gun placement ({dx}, {dy}) is not a whole pixel")
    return int(dx), int(dy)


def cell(sheet, index, size):
    w, h = size
    cols = max(1, sheet.width // w)
    r, c = divmod(index, cols)
    return sheet.crop((c * w, r * h, c * w + w, r * h + h))


def jump_pairings(use_new_frames=True):
    return list(JUMP_NEW if use_new_frames else JUMP_LEGACY)


def _box(body_size, gun_size, offsets):
    xs = [0, body_size[0]] + [dx for dx, _ in offsets] + [dx + gun_size[0] for dx, _ in offsets]
    ys = [0, body_size[1]] + [dy for _, dy in offsets] + [dy + gun_size[1] for _, dy in offsets]
    return min(xs), min(ys), max(xs), max(ys)


def composite(body_cell, gun_cell, at, box):
    """Gun cell over body cell, the gun's top-left at `at` from the body cell's top-left, on the canvas `box`
    (x0, y0, x1, y1) in body-cell coordinates."""
    from PIL import Image

    x0, y0, x1, y1 = box
    out = Image.new("RGBA", (x1 - x0, y1 - y0), (0, 0, 0, 0))
    out.alpha_composite(body_cell.convert("RGBA"), (-x0, -y0))
    if gun_cell is not None:
        out.alpha_composite(gun_cell.convert("RGBA"), (at[0] - x0, at[1] - y0))
    return out


def seat_set(body_sheet, gun_sheet, body_cell_size, gun_cell_size, placement, use_new_frames=True):
    """The standing composite (gun cell 0 over body cell 0 at +0), one image per jump pairing (gun cell 0 over the
    body cell at its gun height) and a strip of the standing frame followed by every pairing, on one canvas size."""
    from PIL import Image

    dx, dy = placement
    pairings = jump_pairings(use_new_frames)
    gun0 = cell(gun_sheet, 0, gun_cell_size)
    offsets = [(dx, dy)] + [(dx, dy - h) for _, h in pairings]
    box = _box(body_cell_size, gun_cell_size, offsets)
    standing = composite(cell(body_sheet, 0, body_cell_size), gun0, (dx, dy), box)
    images = [(c, h, composite(cell(body_sheet, c, body_cell_size), gun0, (dx, dy - h), box)) for c, h in pairings]
    tiles = [standing] + [im for _, _, im in images]
    tw = box[2] - box[0]
    strip = Image.new("RGBA", (len(tiles) * tw + (len(tiles) - 1) * STRIP_GAP, box[3] - box[1]), (0, 0, 0, 0))
    for i, tile in enumerate(tiles):
        strip.alpha_composite(tile, (i * (tw + STRIP_GAP), 0))
    return {"standing": standing, "pairings": images, "strip": strip}
