"""Stages one run unit's case directory: creates <project>/pixel-art-runs/<case>/ and writes the real-size input
files its builder names, from the image's folder and the extraction cache, with the spec files inputs.py and
prompts.py take.

case.py stage STAGE_JSON
    STAGE_JSON holds Unit's fields: {"start": S, "project": DIR, "case": NAME, "asset": ASSET, ...}.
    S is small_change or from_name. DIR is the folder holding the image. ASSET is a prompts.py image asset spec
    ("kind": "image") whose "file" is relative to DIR; it takes "size" [W, H], the whole image, read from the code
    that loads it, and, when that code cycles frames, "cell", N or [W, H]: a missing or non-positive size, one over
    inputs.py's cap, a cell that does not divide the size, a small_change whose existing image is not that size, or
    a from_name whose existing image is wider or taller is refused. NAME is letters, digits, '.', '_' or '-'; a
    "references" item's "name" is letters, digits, '_' or '-'.
    Writes inputs/ and out/, case.json (what was staged, the make_source.lua arguments, the commands that
    follow and, when the image's file exists, its color chunks, which run.py gives the round's exports),
    inputs.json for `inputs.py prepare`, and spec.json: the builder's keyword arguments staging settles, which the
    session completes with its text before `prompts.py START spec.json`. Staging runs `inputs.py prepare`
    on that spec itself, and spec.json carries the upscale factors prepare used as "scales". It then builds
    out/<stem>.aseprite with make_source.lua through Aseprite (config `aseprite`, then ASEPRITE_PATH, then PATH).
    Exits 2 naming the cause, with no case directory left, on any refusal, a missing Aseprite or a failed build.
case.py check CASE_DIR PROMPT_FILE
    Prints every file or directory under CASE_DIR, out/ aside, that the prompt names and that is missing;
    exits 1 when there is one, and 2 when the prompt names nothing under CASE_DIR.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, fields
from itertools import takewhile
from pathlib import Path
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cache  # noqa: E402
import config  # noqa: E402
import inputs  # noqa: E402
import prompts  # noqa: E402
import requirements  # noqa: E402
import run  # noqa: E402
from inputs import Cell  # noqa: E402

BOARD = "vanilla_standing_composites"
BOARD_SCALE = 4
GRAY = (128, 128, 128, 255)
MAKE_SOURCE = Path(__file__).resolve().parent / "make_source.lua"
SOURCE_TIMEOUT = 300
PYTHON = "uv run --with pillow python"


class CaseError(ValueError):
    pass


@dataclass
class Unit:
    """One run unit. `references` stage cells of the asset as reference ({"name", "cells"}, the name letters,
    digits, '_' or '-'). `case` is letters, digits, '.', '_' or '-'."""
    start: str
    project: str
    case: str
    asset: dict
    cells: tuple = (0,)
    stem: Optional[str] = None
    references: tuple = ()
    edit_layer: str = "edit"


def check_image_asset(asset: dict) -> None:
    """Refuses a code-loaded image's size or frame cell before its asset is built."""
    size = asset.get("size")
    valid = isinstance(size, (list, tuple)) and len(size) == 2 and all(
        isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in size)
    if not valid:
        raise CaseError(f'a code-loaded image needs "size": [W, H], the whole image in positive pixels, from the code '
                        f'that loads it, not {size!r}')
    width, height = size
    if max(width, height) > inputs.CAP:
        raise CaseError(f"the {width}x{height} code-loaded image is over the input cap of {inputs.CAP} px "
                        "on a side")
    if asset.get("cell") is None:
        return
    try:
        cell = Cell.of(asset["cell"])
    except ValueError as exc:
        raise CaseError(f"the code-loaded image's frame cell: {exc}") from None
    if width % cell.width or height % cell.height:
        raise CaseError(f"a {cell.width}x{cell.height} frame cell does not divide the {width}x{height} code-loaded "
                        "image")


class Stager:
    UNIT = Unit
    STARTS = ("small_change", "from_name")
    OWNER = "the folder"

    def __init__(self, unit: Unit):
        if unit.start not in self.STARTS:
            raise CaseError(f"start must be one of {', '.join(self.STARTS)}, not {unit.start!r}")
        if not re.fullmatch(r"(?!\.+$)[\w.-]+", unit.case):
            raise CaseError(f"case name {unit.case!r} must be letters, digits, '.', '_' or '-'")
        self.unit = unit
        self.kind = unit.asset.get("kind")
        self.asset_path = self._asset_path()
        spec = self._asset_input()
        if self.kind == "image":
            check_image_asset(spec)
        self.asset = self._build_asset(spec)
        self._check_asset()
        self.cells = (0,) if self.asset.whole else tuple(unit.cells)
        self.frame = (self.asset.width, self.asset.height) if self.asset.whole or self.asset.cell is None \
            else tuple(self.asset.cell)
        self.stem = unit.stem or unit.case.replace("-", "_")
        self.d = Path(unit.project).resolve() / run.RUNS_DIR / unit.case
        self.inputs_dir = self.d / "inputs"
        self.prepare = {"sheets": [], "strips": [], "upscale": [], "skip": []}
        self.layers: list[tuple[str, str]] = []
        self.layer_at: dict[str, tuple[int, int]] = {}
        self.visible: list[str] = []
        self.record: dict = {"start": unit.start, "asset_path": str(self.asset_path), "staged": []}
        self.spec: dict = {"d": str(self.d), "asset": self._asset_spec(), "stem": self.stem}
        self._cache = None

    def _asset_path(self) -> Path:
        rel = self.unit.asset.get("file")
        if not rel:
            raise CaseError("the asset names no file")
        return (Path(self.unit.project) / rel).resolve()

    def _asset_input(self) -> dict:
        return {k: v for k, v in self.unit.asset.items() if k != "path"}

    def _build_asset(self, spec: dict):
        return prompts.asset_from_spec(spec)

    def _check_asset(self) -> None:
        if self.kind == "image" and self.asset_path.is_file():
            existing = inputs._open(self.asset_path).size
            larger = existing[0] > self.asset.width or existing[1] > self.asset.height
            if larger or (self.unit.start == "small_change" and existing != (self.asset.width, self.asset.height)):
                raise CaseError(f"{self.OWNER}'s {self.asset_path.name} is {existing[0]}x{existing[1]} and the staged "
                                f"image {self.asset.width}x{self.asset.height}: \"size\" is the whole image, every "
                                "frame included")

    def _asset_spec(self) -> dict:
        return {k: v for k, v in self.unit.asset.items() if k != "path"}

    def cache(self):
        if self._cache is None:
            root = cache.cache_dir()
            self._cache = (cache.load_index(root), root)
        return self._cache

    def _path(self, name: str) -> Path:
        path = self.inputs_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        self.record["staged"].append(name)
        return path

    def save(self, image, name: str) -> Path:
        path = self._path(name)
        image.save(path)
        return path

    def copy(self, source: Path, name: str) -> Path:
        path = self._path(name)
        shutil.copyfile(source, path)
        return path

    def _require(self, path: Optional[Path], what: str) -> Path:
        if path is None or not path.is_file():
            raise CaseError(f"{self.OWNER} has no {what}" + (f" ({path})" if path else ""))
        return path

    def _pattern(self, name: str) -> str:
        return str(self.inputs_dir / name).replace("\\", "/")

    def originals(self) -> None:
        image = inputs._open(self._require(self.asset_path, f"{self.asset.name} {self.asset.file}"))
        self.save(image, "original.png")

    def _reference_sheets(self) -> dict:
        """The sheets a reference may name, by name: (path, cell)."""
        return {"asset": (self.asset_path, self.asset.cell)}

    def references(self) -> None:
        sheets = self._reference_sheets()
        for ref in self.unit.references:
            name, cells = ref["name"], list(ref["cells"])
            if not re.fullmatch(r"[\w-]+", name):
                raise CaseError(f"reference name {name!r} must be letters, digits, '_' or '-'")
            which = ref.get("sheet", "asset")
            path, cell = sheets[which]
            if cell is None:
                raise CaseError(f"reference {name!r} names cells of the {self.asset.name}, and a whole image has no "
                                "cell to reference")
            image = inputs._open(self._require(path, f"{which} sheet"))
            for k, c in enumerate(cells):
                self.save(inputs.cell_image(image, c, cell),
                          f"{name}_cell{c}.png" if len(cells) == 1 else f"{name}_{k}_cell{c}.png")

    # The extraction cache

    def standing_composites(self) -> None:
        """vanilla_standing_composites_<N>.png: each playable base bro standing, labeled."""
        index, root = self.cache()
        entries = [e for e in index["sheets"].values() if e.get("playable") and not e.get("variant") and e.get("standing")]
        if not entries:
            raise CaseError(f"the cache at {root} holds no playable bro standing")
        entries.sort(key=lambda e: (e.get("bro") or "").lower())
        images = [inputs._open(Path(root) / e["standing"]) for e in entries]
        boards = _labeled_boards(images, [e.get("bro") or "" for e in entries])
        self.record["boards"] = [f"{BOARD}_{n}.png" for n in range(1, len(boards) + 1)]
        for board, name in zip(boards, self.record["boards"]):
            self.save(board, name)
        self.spec["boards"] = self.record["boards"]
        self.prepare["skip"] += self.record["boards"]

    # Hand-off

    def write_json(self, name: str, data) -> Path:
        path = self.d / name
        path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        return path

    def make_source_args(self) -> list[str]:
        params = [f"width={self.frame[0]}", f"height={self.frame[1]}", f"frames={len(self.cells)}",
                  "layers=" + ",".join(f"{n}@{self.layer_at[n][0]}:{self.layer_at[n][1]}={p}" if n in self.layer_at
                                       else f"{n}={p}" for n, p in self.layers),
                  "cells=" + ";".join(str(c) for c in self.cells), "visible=" + ",".join(self.visible),
                  f"out={self.d / 'out' / self.stem}.aseprite"]
        args = ["--batch"]
        for p in params:
            args += ["--script-param", p]
        return args + ["--script", str(MAKE_SOURCE)]

    def build_source(self) -> Path:
        """out/<stem>.aseprite, built by make_source.lua through the Aseprite the config, ASEPRITE_PATH or PATH
        names."""
        try:
            cfg = config.load()
        except config.ConfigError as exc:
            raise CaseError(str(exc)) from None
        aseprite, where = requirements.find_aseprite(cfg)
        if not aseprite:
            raise CaseError(f"no Aseprite to build the source with ({where})")
        args = self.make_source_args()
        self.record["make_source"] = args
        out = self.d / "out" / f"{self.stem}.aseprite"
        try:
            done = subprocess.run([aseprite, *args], capture_output=True, text=True, timeout=SOURCE_TIMEOUT)
        except (OSError, subprocess.SubprocessError) as exc:
            raise CaseError(f"Aseprite ({aseprite}) could not build the source {out}: {exc}") from None
        if done.returncode != 0 or not out.is_file():
            said = " ".join(((done.stderr or "") + (done.stdout or "")).split())[-400:]
            raise CaseError(f"Aseprite ({aseprite}) failed to build the source {out}, exit {done.returncode}"
                            + (f": {said}" if said else ""))
        return out

    def frame_names(self, prefix: str) -> str:
        return self._pattern(f"{prefix}_{{k}}_cell{{c}}.png")

    def commands(self, prompt: Path) -> list[str]:
        """The commands that follow staging: render the prompt, then check it."""
        here = Path(__file__).resolve().parent
        return [f'{PYTHON} "{here / "prompts.py"}" {self.unit.start} "{self.d / "spec.json"}" -o "{prompt}"',
                f'{PYTHON} "{here / "case.py"}" check "{self.d}" "{prompt}"']

    def stage(self) -> Path:
        if self.d.exists():
            raise CaseError(f"{self.d} already exists")
        created = self.d
        while not created.parent.exists():
            created = created.parent
        try:
            return self._stage()
        except BaseException:
            shutil.rmtree(created, ignore_errors=True)
            raise

    def _stage(self) -> Path:
        (self.d / "out").mkdir(parents=True)
        self.inputs_dir.mkdir()
        run.ensure_runs_gitignore(self.d)
        if self.kind == "image" and self.asset_path.is_file():
            chunks, _ = run.png_chunks(self.asset_path.read_bytes()) or ([], b"")
            self.record["color_chunks"] = [raw.hex() for kind, raw in takewhile(lambda c: c[0] != b"IDAT", chunks)
                                           if kind in run.COLOR_CHUNKS]
        getattr(self, f"_{self.unit.start}")()
        if not self.layers:
            self.layers = [(self.asset.layer, "")]
            self.visible = [self.asset.layer]
        prepared = inputs.prepare_from_spec(self.inputs_dir, self.prepare)
        self.spec["scales"] = {str(f): sizes for f, sizes in sorted(prepared.scales.items())}
        self.record["commands"] = self.commands(self.d / "prompt.md")
        self.write_json("inputs.json", self.prepare)
        self.write_json("spec.json", self.spec)
        self.build_source()
        self.write_json("case.json", self.record)
        return self.d

    def _small_change(self) -> None:
        self.originals()
        self.references()
        original = self._pattern("original.png") if self.asset.whole else self.frame_names("original")
        self.layers = [("original", original), (self.unit.edit_layer, original)]
        self.visible = [self.unit.edit_layer]

    def _from_name(self) -> None:
        self.spec["source"] = self.stem
        self.standing_composites()
        self.spec["reference_layer"] = None


def _font(size):
    from PIL import ImageFont
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _labeled_boards(images, labels, scale=BOARD_SCALE, pad=16, label=24):
    """Each image at `scale` on mid gray, its label below, laid out on as many boards as keep each within the cap."""
    from PIL import Image, ImageDraw
    w = max(i.width for i in images)
    h = max(i.height for i in images)
    tw, th = max(w * scale, 160) + pad, h * scale + label + pad
    cols = max(1, (inputs.CAP - pad) // tw)
    rows = max(1, (inputs.CAP - pad) // th)
    if not inputs.fits(pad + tw, pad + th):
        raise CaseError(f"a {w}x{h} image at {scale}x is over {inputs.CAP} px on a side")
    font = _font(13)
    boards = []
    per = cols * rows
    for first in range(0, len(images), per):
        chunk = list(zip(images, labels))[first:first + per]
        used = min(cols, len(chunk))
        out = Image.new("RGBA", (pad + used * tw, pad + -(-len(chunk) // cols) * th), GRAY)
        draw = ImageDraw.Draw(out)
        for n, (image, text) in enumerate(chunk):
            x, y = pad + n % cols * tw, pad + n // cols * th
            big = inputs.upscaled(image, scale)
            out.alpha_composite(big, (x + (tw - pad - big.width) // 2, y + h * scale - big.height))
            draw.text((x + (tw - pad) // 2, y + h * scale + 4), text, font=font, fill=(255, 255, 255, 255),
                      anchor="ma")
        boards.append(out)
    return boards


PATH = re.compile(r"`([^`]+)`")


def missing(case_dir, prompt: str) -> list[str]:
    """The paths under case_dir the prompt names, out/ aside, that don't exist; `<k>`-style parts match anything.
    Raises CaseError when the prompt names none."""
    root = Path(case_dir).resolve()
    gone, checked = [], 0
    for named in PATH.findall(prompt):
        path = Path(named.replace("\\", "/"))
        if not path.is_absolute():
            continue
        try:
            rel = path.resolve().relative_to(root).as_posix()
        except ValueError:
            continue
        if rel == "." or rel.split("/")[0] == "out":
            continue
        checked += 1
        pattern = re.sub(r"<[^>]+>", "*", rel)
        if "*" in pattern:
            ok = any(root.glob(pattern))
        else:
            ok = (root / pattern).is_dir() if named.endswith(("/", "\\")) else (root / pattern).exists()
        if not ok and named not in gone:
            gone.append(named)
    if not checked:
        raise CaseError(f"the prompt names no path under {root}")
    return gone


def unit_from_spec(spec: dict, unit_type=Unit) -> Unit:
    known = {f.name: f for f in fields(unit_type)}
    unknown = sorted(set(spec) - set(known))
    if unknown:
        raise CaseError(f"unknown stage key(s): {', '.join(unknown)}")
    values = dict(spec)
    for key in values:
        if isinstance(known[key].default, tuple):
            values[key] = tuple(values[key])
    return unit_type(**values)


def stage(unit: Unit) -> Path:
    return Stager(unit).stage()


def main(argv=None, stager=Stager, errors: tuple = (), prog: str = "case.py", usage: str = __doc__) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if any(a in ("-h", "--help") for a in argv):
        print(usage.strip())
        return 0
    try:
        if len(argv) == 2 and argv[0] == "stage":
            d = stager(unit_from_spec(json.loads(Path(argv[1]).read_text(encoding="utf-8")), stager.UNIT)).stage()
            record = json.loads((d / "case.json").read_text(encoding="utf-8"))
            print(f"staged {d}")
            if record.get("base"):
                print(f"base bro: {record['base']['texture']} ({record['base']['chosen']})")
            for command in record["commands"]:
                print(f"next: {command}")
            return 0
        if len(argv) == 3 and argv[0] == "check":
            gone = missing(argv[1], Path(argv[2]).read_text(encoding="utf-8"))
            for path in gone:
                print(f"missing: {path}")
            return 1 if gone else 0
    except (OSError, ValueError, KeyError, TypeError, cache.CacheError, inputs.InputError, run.Missing,
            *errors) as exc:
        print(f"{prog}: {exc}", file=sys.stderr)
        return 2
    print(usage.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
