"""Judging images from a drawing run's output: the subject on a plain backdrop, tightly cropped, at real size.

judging.py OUT_DIR [-o JUDGING_DIR]
    OUT_DIR is the run's output directory holding frames/ (out/, or out/<round>/ after feedback).
    Frames named <stem>_<k>_cell<c>.png become one image per stem, frames in order of k, at most 5 to a row,
    all cropped to the one box that holds every frame's art so they keep their place in the cell. Every other
    PNG in frames/ is a single image, cropped to its own art. Each image is written at 1x and enlarged
    nearest-neighbor (12x, less when that is over 2000 px on a side), with index.md, into JUDGING_DIR
    (default OUT_DIR/judging/).
"""
import argparse
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

BACKDROP = (0x40, 0x40, 0x40, 255)
SEPARATOR = (20, 20, 22, 255)
PAD = 1
GAP = 2
PER_ROW = 5
MAX_SCALE = 12
MAX_SIDE = 2000
FRAME = re.compile(r"^(?P<stem>.+)_(?P<k>\d+)_cell(?P<cell>\d+)\.png$")


class JudgingError(ValueError):
    pass


@dataclass(frozen=True)
class Judged:
    name: str
    shows: str
    frames: tuple
    box: Optional[tuple]
    size: tuple
    scale: int


def _open(path: Path):
    from PIL import Image

    with Image.open(path) as image:
        return image.convert("RGBA")


def union_box(images) -> Optional[tuple]:
    """The smallest box holding every image's opaque pixels, None when all are empty."""
    boxes = [image.getchannel("A").getbbox() for image in images]
    boxes = [b for b in boxes if b]
    if not boxes:
        return None
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def sheet_of(images, box: Optional[tuple]):
    """The images cropped to `box`, each on the backdrop with a PAD border, PER_ROW to a row between separators."""
    from PIL import Image

    box = box or (0, 0, images[0].width, images[0].height)
    tw, th = box[2] - box[0] + 2 * PAD, box[3] - box[1] + 2 * PAD
    cols = min(PER_ROW, len(images))
    rows = -(-len(images) // cols)
    out = Image.new("RGBA", (cols * tw + (cols - 1) * GAP, rows * th + (rows - 1) * GAP), SEPARATOR)
    for i, image in enumerate(images):
        tile = Image.new("RGBA", (tw, th), BACKDROP)
        tile.alpha_composite(image.crop(box), (PAD, PAD))
        out.paste(tile, ((i % cols) * (tw + GAP), (i // cols) * (th + GAP)))
    return out.convert("RGB")


def enlarged_scale(width: int, height: int) -> int:
    return max(1, min(MAX_SCALE, MAX_SIDE // max(width, height)))


def _write(image, out_dir: Path, name: str) -> int:
    from PIL import Image

    scale = enlarged_scale(*image.size)
    image.save(out_dir / f"{name}_1x.png")
    image.resize((image.width * scale, image.height * scale), Image.NEAREST).save(
        out_dir / f"{name}_{scale}x.png")
    return scale


def judge(out_dir, judging_dir=None) -> list[Judged]:
    """Writes the judging images of `out_dir/frames/`; returns what each shows."""
    out_dir = Path(out_dir)
    frames_dir = out_dir / "frames"
    paths = sorted(frames_dir.glob("*.png")) if frames_dir.is_dir() else []
    if not paths:
        raise JudgingError(f"no PNG in {frames_dir}")
    judging_dir = Path(judging_dir) if judging_dir else out_dir / "judging"
    judging_dir.mkdir(parents=True, exist_ok=True)
    groups: dict[str, list[tuple[int, int, Path]]] = {}
    singles = []
    for path in paths:
        match = FRAME.match(path.name)
        if match:
            groups.setdefault(match["stem"], []).append((int(match["k"]), int(match["cell"]), path))
        else:
            singles.append(path)
    judged = []
    for stem, frames in sorted(groups.items()):
        frames.sort()
        images = [_open(p) for _, _, p in frames]
        box = union_box(images)
        image = sheet_of(images, box)
        scale = _write(image, judging_dir, stem)
        judged.append(Judged(stem, "frames", tuple((k, c) for k, c, _ in frames), box, image.size, scale))
    for path in singles:
        source = _open(path)
        box = union_box([source])
        image = sheet_of([source], box)
        scale = _write(image, judging_dir, path.stem)
        judged.append(Judged(path.stem, path.name, (), box, image.size, scale))
    (judging_dir / "index.md").write_text(index_text(judged), encoding="utf-8")
    return judged


def index_text(judged) -> str:
    lines = ["Each image is the drawn art on a #404040 backdrop, cropped to the box holding its art, with a "
             f"{PAD} px border; an animation's frames share one box, {PER_ROW} to a row in order. `_1x` is real "
             "size; the other copy is the same image enlarged nearest-neighbor.", "",
             "| image | shows | frames (k: cell) | crop box in the cell | 1x size | enlarged |", "|---|---|---|---|---|---|"]
    for j in judged:
        frames = ", ".join(f"{k}: {c}" for k, c in j.frames) or "-"
        box = "empty" if j.box is None else f"x {j.box[0]}-{j.box[2] - 1}, y {j.box[1]}-{j.box[3] - 1}"
        shows = f"`frames/{j.name}_<k>_cell<c>.png`" if j.shows == "frames" else f"`frames/{j.shows}`"
        lines.append(f"| `{j.name}_1x.png` | {shows} | {frames} | {box} | {j.size[0]}x{j.size[1]} "
                     f"| `{j.name}_{j.scale}x.png` |")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out_dir")
    parser.add_argument("-o", "--judging-dir")
    args = parser.parse_args(argv)
    try:
        judged = judge(args.out_dir, args.judging_dir)
    except (OSError, ValueError) as exc:
        print(f"judging.py: {exc}", file=sys.stderr)
        return 2
    target = args.judging_dir or os.path.join(args.out_dir, "judging")
    print(f"{len(judged)} judging images written to {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
