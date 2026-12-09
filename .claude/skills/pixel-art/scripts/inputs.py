"""Input images for a drawing run: 8x copies, and 8x crops of sheets and strips with an index.

inputs.py prepare INPUTS_DIR SPEC_JSON
    SPEC_JSON: {"sheets": [{"file": F, "cell": N or [W, H], "stem": S}], "strips": [{"file": F, "frame": [W, H]}],
                "upscale": [SUBDIR, ...], "skip": [FILE, ...]}.
    Writes an upscaled copy of every other image directly in INPUTS_DIR or in an "upscale" subdirectory, "skip"
    aside, into INPUTS_DIR/<N>x/ under its own relative path, N the largest factor up to 8 within the cap
    (32 px images at 8x), and INPUTS_DIR/crops/ and INPUTS_DIR/crops_index.md;
    a real-size strip over the cap is re-laid out in rows in place. Prints how each strip was laid out, then
    "scales: " and the JSON that prompts.py's builders take as `scales`: factor -> image sizes.

Every prepared image is at most 1792 px on a side; an input that can't be brought within it exits 2.
"""
import json
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple, Optional, Sequence

SCALE = 8
CAP = 1792


class InputError(ValueError):
    pass


class Cell(NamedTuple):
    """A cell size: rows are `height` tall and cols are `width` wide."""
    width: int
    height: int

    @classmethod
    def of(cls, value: Any) -> "Cell":
        """A cell from an int N (N x N), a [W, H] pair, or a Cell; ValueError otherwise."""
        if isinstance(value, Cell):
            return value
        if isinstance(value, (list, tuple)) and len(value) == 2:
            width, height = value
        else:
            width = height = value
        for size in (width, height):
            if isinstance(size, bool) or not isinstance(size, int) or size < 1:
                raise ValueError(
                    f"a cell is a positive integer N or [W, H] of positive integers, got {value!r}"
                )
        return cls(width, height)


@dataclass(frozen=True)
class Source:
    """A sheet (its cells) or a strip (its frames) to crop; `stem` names its crops, the file's stem by default."""
    file: str
    cell: Cell
    stem: Optional[str] = None
    sheet: bool = True


@dataclass(frozen=True)
class Crop:
    name: str
    source: str
    sheet: bool
    first: int
    last: int
    width: int
    height: int
    scale: int


@dataclass
class Prepared:
    """`relaid`: frames per row of each re-laid-out strip; `scales`: upscale factor -> the image sizes it applied to."""
    relaid: dict = field(default_factory=dict)
    scales: dict = field(default_factory=dict)


def fits(width: int, height: int) -> bool:
    return max(width, height) <= CAP


def upscaled(image, scale: int):
    from PIL import Image

    return image.resize((image.width * scale, image.height * scale), Image.NEAREST)


def save(image, path: Path) -> None:
    if not fits(*image.size):
        raise InputError(f"{path} would be {image.width}x{image.height}, over {CAP} px on a side")
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)


def _open(path: Path):
    from PIL import Image

    with Image.open(path) as image:
        return image.convert("RGBA")


def per_row(frame_width: int) -> int:
    """Frames of this width a real-size row holds within the cap."""
    if frame_width > CAP:
        raise InputError(f"a {frame_width} px frame is over {CAP} px on its own")
    return CAP // frame_width


def relayout(image, frame: Cell):
    """A one-row strip over the cap, laid out left to right and top to bottom in rows that fit."""
    from PIL import Image

    if fits(*image.size):
        return image
    count = image.width // frame.width
    row = per_row(frame.width)
    out = Image.new("RGBA", (row * frame.width, math.ceil(count / row) * frame.height), (0, 0, 0, 0))
    for k in range(count):
        cell = image.crop((k * frame.width, 0, (k + 1) * frame.width, frame.height))
        out.paste(cell, (k % row * frame.width, k // row * frame.height))
    return out


def upscale_factor(width: int, height: int) -> int:
    """The largest factor up to SCALE that keeps an image within the cap; 1 when none above 1 does."""
    return next((s for s in range(SCALE, 1, -1) if fits(width * s, height * s)), 1)


def crop_scale(cell: Cell) -> int:
    scale = next((s for s in range(SCALE, 0, -1) if fits(cell.width * s, cell.height * s)), None)
    if scale is None:
        raise InputError(f"a {cell.width}x{cell.height} cell is over {CAP} px on a side")
    return scale


def crop_cells(image, source: Source, out_dir: Path) -> list[Crop]:
    """8x crops (less when one cell at 8x is over the cap) of each row's runs of contiguous non-empty cells."""
    cw, ch = source.cell
    scale = crop_scale(source.cell)
    longest = max(1, CAP // (cw * scale))
    cols, rows = image.width // cw, image.height // ch
    stem = source.stem or Path(source.file).stem
    crops = []
    for r in range(rows):
        full = [image.crop((c * cw, r * ch, (c + 1) * cw, (r + 1) * ch)).getchannel("A").getbbox() is not None for c in range(cols)]
        c = 0
        while c < cols:
            if not full[c]:
                c += 1
                continue
            end = c
            while end + 1 < cols and full[end + 1] and end + 1 - c < longest:
                end += 1
            first, last = r * cols + c, r * cols + end
            out = upscaled(image.crop((c * cw, r * ch, (end + 1) * cw, (r + 1) * ch)), scale)
            name = f"{stem}_{first}-{last}.png"
            save(out, out_dir / name)
            crops.append(Crop(name, Path(source.file).name, source.sheet, first, last, out.width, out.height, scale))
            c = end + 1
    return crops


def index_text(crops: Sequence[Crop], layouts: Sequence[tuple[int, Cell]]) -> str:
    """crops_index.md: how cells are numbered on each sheet layout, then one row per crop."""
    seen = []
    for cols, cell in layouts:
        clause = f"{cols} to a row on the {cell.width}x{cell.height} sheets"
        if clause not in seen:
            seen.append(clause)
    lines = []
    if seen:
        lines.append(f"Cells are numbered from 0, left to right and top to bottom, {' and '.join(seen)}. "
                     "Empty cells are in no crop.")
    else:
        lines.append("Frames are numbered from 0, left to right and top to bottom. Empty frames are in no crop.")
    lines += ["", "| crop | shows | numbers | size | scale |", "|---|---|---|---|---|"]
    for crop in crops:
        shows = f"`{crop.source}`, {'cells' if crop.sheet else 'frames'}"
        lines.append(f"| `crops/{crop.name}` | {shows} | {crop.first}-{crop.last} | {crop.width}x{crop.height} "
                     f"| {crop.scale}x |")
    return "\n".join(lines) + "\n"


def prepare(inputs_dir, sources: Sequence[Source] = (), upscale: Sequence[str] = (),
            skip: Sequence[str] = ()) -> Prepared:
    """Prepares a run's inputs in place."""
    from PIL import Image

    inputs_dir = Path(inputs_dir)
    prepared = Prepared()
    relaid = prepared.relaid
    for source in sources:
        path = inputs_dir / source.file
        image = _open(path)
        if source.sheet:
            if not fits(*image.size):
                raise InputError(f"{path} is {image.width}x{image.height}, over {CAP} px on a side")
            continue
        laid = relayout(image, source.cell)
        if laid is not image:
            save(laid, path)
            relaid[source.file] = per_row(source.cell.width)
    left_out = {Path(source.file).as_posix() for source in sources} | {Path(s).as_posix() for s in skip}
    small = sorted(inputs_dir.glob("*.png")) + sorted(p for sub in upscale for p in (inputs_dir / sub).glob("*.png"))
    for path in small:
        rel = path.relative_to(inputs_dir)
        if rel.as_posix() in left_out:
            continue
        image = _open(path)
        factor = upscale_factor(*image.size)
        if factor > 1:
            save(upscaled(image, factor), inputs_dir / f"{factor}x" / rel)
            sizes = prepared.scales.setdefault(factor, [])
            if list(image.size) not in sizes:
                sizes.append(list(image.size))
    crops, layouts = [], []
    for source in sources:
        image = _open(inputs_dir / source.file)
        crops += crop_cells(image, source, inputs_dir / "crops")
        if source.sheet:
            layouts.append((image.width // source.cell.width, source.cell))
    if sources:
        (inputs_dir / "crops_index.md").write_text(index_text(crops, layouts), encoding="utf-8")
    for path in sorted(inputs_dir.rglob("*.png")):
        with Image.open(path) as image:
            if not fits(*image.size):
                raise InputError(f"{path} is {image.width}x{image.height}, over {CAP} px on a side")
    return prepared


def cell_image(image, index: int, cell: Cell):
    cols = image.width // cell.width
    r, c = divmod(index, cols)
    return image.crop((c * cell.width, r * cell.height, (c + 1) * cell.width, (r + 1) * cell.height))


def sources_from_spec(spec: dict) -> list[Source]:
    sources = [Source(s["file"], Cell.of(s["cell"]), s.get("stem")) for s in spec.get("sheets", [])]
    return sources + [Source(s["file"], Cell.of(s["frame"]), s.get("stem"), sheet=False) for s in spec.get("strips", [])]


def prepare_from_spec(inputs_dir, spec: dict) -> Prepared:
    return prepare(inputs_dir, sources_from_spec(spec), spec.get("upscale", ()), spec.get("skip", ()))


def _main(argv: list[str]) -> int:
    if any(a in ("-h", "--help") for a in argv):
        print(__doc__.strip())
        return 0
    if len(argv) != 3 or argv[0] != "prepare":
        print(__doc__, file=sys.stderr)
        return 2
    _, target, spec_path = argv
    spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    prepared = prepare_from_spec(target, spec)
    for file, row in prepared.relaid.items():
        print(f"{file}: re-laid out at real size, {row} frames to a row")
    print("scales: " + json.dumps({str(f): sizes for f, sizes in sorted(prepared.scales.items())}))
    return 0


def main(argv=None) -> int:
    try:
        return _main(sys.argv[1:] if argv is None else argv)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"inputs.py: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
