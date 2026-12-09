"""Prompt builders for the pixel-art skill's drawing runs on one image, rendered from templates/.

prompts.py BUILDER SPEC_JSON [-o PROMPT_FILE]
    Renders BUILDER (small_change, from_name or feedback) from the keyword arguments in SPEC_JSON and prints it,
    or writes PROMPT_FILE. The spec's "asset" is an object with "kind": image; see asset_from_spec for its keys.

The asset is one image written whole. Session-written text may hold `{d}`, replaced by the run directory; the
person's note and critique are placed verbatim.
"""
import argparse
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional, Sequence

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import inputs  # noqa: E402
from inputs import Cell  # noqa: E402

TEMPLATES = Path(__file__).resolve().parent / "templates"
CODE_IMAGE = "code-loaded image"
WHOSE = "for Broforce: the"

GOLDENS = {
    "small_change": [],
    "from_name": ["code-image-from-name.md"],
    "feedback": ["feedback.md"],
}
KINDS = {
    "small_change": (CODE_IMAGE,),
    "from_name": (CODE_IMAGE,),
}


@dataclass(frozen=True)
class Asset:
    """What a run draws: cells of a body or gun sheet, or one image written whole (its `cell` then the cells
    inside it)."""
    name: str
    file: str
    width: int
    height: int
    cell: Optional[Cell] = None
    whole: bool = False
    roles: tuple = ()
    title: Optional[str] = None
    kind: str = "body"
    special: tuple = ()

    @property
    def cols(self) -> int:
        return self.width // self.cell.width

    @property
    def rows(self) -> int:
        return self.height // self.cell.height

    @property
    def frame_size(self) -> str:
        if self.whole or self.cell is None:
            return f"{self.width}x{self.height}"
        return f"{self.cell.width}x{self.cell.height}"

    @property
    def layer(self) -> str:
        return self.name.replace(" ", "-")


def image_asset(file: str, size, cell=None, name: Optional[str] = None) -> Asset:
    """An image only code loads: `size` [W, H], the whole image, and, when the code cycles frames, `cell`, as that
    code gives them."""
    width, height = size
    frame = Cell.of(cell) if cell is not None else None
    if frame == (width, height):
        frame = None
    return Asset(name or Path(file).stem, file, width, height, frame, whole=True, kind=CODE_IMAGE)


def asset_from_spec(spec: dict) -> Asset:
    """A code-loaded image ("image") takes "file", "size" [W, H], the whole image, "cell" (N or [W, H], its frame
    cell when its code cycles frames) and "name", its file's stem by default."""
    kind = spec.get("kind")
    if kind == "image":
        return image_asset(spec["file"], spec["size"], spec.get("cell"), spec.get("name"))
    raise ValueError(f"asset kind must be image, not {kind!r}")


@dataclass(frozen=True)
class Change:
    anim: str
    cells: tuple
    note: str
    ask: str
    facts: tuple
    keep: tuple
    references: str
    layers: str
    edit_layer: str
    check: str
    fault: str
    palette: str


@dataclass(frozen=True)
class Output:
    file: str
    what: str


def _template(name: str) -> str:
    return (TEMPLATES / name).read_text(encoding="utf-8")


def _part(part: str, /, **fields) -> str:
    return _template(f"parts/{part}.md").rstrip("\n").format(**fields)


def _render(template: str, /, **fields) -> str:
    return _template(f"{template}.md").format(**fields)


def _s(text: str, d: str) -> str:
    return text.replace("{d}", d)


def _frames(n: int) -> str:
    return "1 frame" if n == 1 else f"{n} frames"


def _runs(cells: Sequence[int]) -> list[str]:
    runs: list[list[int]] = []
    for c in cells:
        if runs and c == runs[-1][1] + 1:
            runs[-1][1] = c
        else:
            runs.append([c, c])
    return [str(a) if a == b else f"{a}-{b}" for a, b in runs]


def _join(items: Sequence[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def cell_list(cells: Sequence[int]) -> str:
    return _join(_runs(cells))


def cells_phrase(cells: Sequence[int]) -> str:
    return f"{'cell' if len(cells) == 1 else 'cells'} {cell_list(cells)}"


def _require(builder: str, asset: Asset, kinds: Mapping = KINDS) -> None:
    if asset.kind not in kinds[builder]:
        sheet = "one image" if asset.whole else f"a {asset.kind} sheet"
        what = f"a {asset.kind}" if asset.kind == CODE_IMAGE else sheet
        raise ValueError(f"{builder} draws {' or '.join(kinds[builder])} assets, and the {asset.name} is {what}")


def asset_block(asset: Asset, cells: Sequence[int]) -> str:
    """The prompt's statement of the image's size and layout."""
    common = dict(name=asset.name, file=asset.file, width=asset.width, height=asset.height)
    if asset.cell is None:
        return _part("asset_image", **common)
    cell = f"{asset.cell.width}x{asset.cell.height}"
    return _part("asset_image_grid", count=asset.cols * asset.rows, cols=asset.cols, cell=cell, **common)


def _numbered(items: Sequence[str], start: int = 1) -> str:
    return "\n".join(f"{i}. {text}" for i, text in enumerate(items, start))


def _files(d: str, files: Sequence[str]) -> tuple[str, str]:
    """The files named in backticks under the run's inputs, and the verb that agrees with them."""
    return _join([f"`{d}/inputs/{f}`" for f in files]), "shows" if len(files) == 1 else "show"


def _sizes(sizes) -> str:
    return _join([f"{w} px" if w == h else f"{w}x{h}" for w, h in sizes])


def image_sizes(d: str, crops: bool, scales: Optional[Mapping] = None) -> str:
    """The [Image sizes] block; `scales` maps each upscale factor inputs.py used to the image sizes it applied
    to, and defaults to every 32 px image at 8x."""
    if scales is None:
        scales = {inputs.SCALE: [(32, 32)]}
    groups = sorted(((int(f), [tuple(s) for s in sizes]) for f, sizes in scales.items()), reverse=True)
    clauses = [f"`{d}/inputs/{f}x/` holds every {_sizes(sizes)} input at {f}x under the same file name"
               for f, sizes in groups]
    factors = _join([f"{f}x" for f, _ in groups]) if groups else ""
    if crops:
        upscaled = "; ".join(clauses) + ". " if clauses else ""
        look = f"the {factors} files and the crops" if groups else "the crops"
        return _part("image_sizes", d=d, upscaled=upscaled, look=look) + "\n\n"
    upscaled = f" {'; '.join(clauses)}, nearest-neighbor. Look at the {factors} files to read pixels." if groups else ""
    return _part("image_sizes_no_crops", d=d, upscaled=upscaled) + "\n\n"


def _common(d: str, asset: Asset, cells: Sequence[int], scales, crops: bool, block: Optional[str] = None) -> dict:
    """The fields every template takes; `block` replaces the asset block asset_block writes."""
    count = 1 if asset.whole else len(cells)
    return dict(d=d, asset=asset_block(asset, cells) if block is None else block, size=asset.frame_size,
                frames=_frames(count), last_k=count - 1, alpha=_part("alpha"), departure=_part("departure"),
                image_sizes=image_sizes(d, crops, scales))


def _code_image_style(d: str, boards: Sequence[str], standing: Optional[str]) -> str:
    if not boards:
        raise ValueError("a code-loaded image needs the game's bros standing as style boards")
    files, show = _files(d, boards)
    own = _part("image_style_code_standing", d=d, standing=standing) if standing else ""
    return _part("image_style_code", boards=files, show=show, standing=own)


def small_change(d: str, asset: Asset, stem: str, change: Change, scales: Optional[Mapping] = None,
                 owner: Optional[str] = None, reads: Optional[str] = None) -> str:
    """Small changes to a finished image, from the person's note verbatim. `owner` names whose image it is and
    `reads` what it must still read as; without them it is the image and must read as the image."""
    _require("small_change", asset)
    return adjust_image(d, asset, stem, change, scales, owner, reads)


def adjust_image(d: str, asset: Asset, stem: str, change: Change, scales: Optional[Mapping] = None,
                 owner: Optional[str] = None, reads: Optional[str] = None, block: Optional[str] = None) -> str:
    """small_change's prompt for any whole image; `block` replaces the asset block."""
    keep = [_s(k, d) for k in change.keep] + [_part("every_pixel")]
    fields = dict(sheet=asset.name, file=asset.file, note=change.note, ask=_s(change.ask, d),
                  facts=_numbered([_s(f, d) for f in change.facts]), keep=_numbered(keep, 2),
                  references=_s(change.references, d), layers=_s(change.layers, d), stem=stem,
                  check=_s(change.check, d), palette=_s(change.palette, d), edit_layer=change.edit_layer,
                  fault=_s(change.fault, d), **_common(d, asset, change.cells, scales, False, block))
    return _render("adjust_image", owner=f"{owner}'s" if owner else "the", reads=reads or f"the {asset.name}",
                   **fields)


def from_name(d: str, asset: Asset, stem: str, source: str, description: str, what: Optional[str] = None,
              cells: Sequence[int] = (0,), boards: Optional[Sequence[str]] = None, style: Optional[str] = None,
              layers: Optional[str] = None, outputs: Optional[Sequence[Output]] = None, compare: Optional[str] = None,
              reference_layer: Optional[str] = "vanilla", scales: Optional[Mapping] = None,
              standing: Optional[str] = None, whose: str = WHOSE) -> str:
    """From the name alone. `boards` are the game's bros standing as style boards; style, layers, outputs and
    compare default to one drawing layer. `standing` names the standing frame under inputs/ of the bro the image
    belongs to, when there is one, and `whose` the words before the image's name in the prompt's first line."""
    _require("from_name", asset)
    return name_image(d, asset, stem, source, description, what=what, cells=cells, boards=boards, style=style,
                      layers=layers, outputs=outputs, compare=compare, reference_layer=reference_layer,
                      scales=scales, standing=standing, whose=whose)


def name_image(d: str, asset: Asset, stem: str, source: str, description: str, what: Optional[str] = None,
               cells: Sequence[int] = (0,), boards: Optional[Sequence[str]] = None, style: Optional[str] = None,
               layers: Optional[str] = None, outputs: Optional[Sequence[Output]] = None,
               compare: Optional[str] = None, reference_layer: Optional[str] = "vanilla",
               scales: Optional[Mapping] = None, standing: Optional[str] = None, whose: str = WHOSE,
               art: str = "art", look: Optional[str] = None, block: Optional[str] = None) -> str:
    """from_name's prompt for any whole image: `art` heads the style section, `look` replaces the code-loaded
    image's look line and `block` the asset block."""
    size = asset.frame_size
    if outputs is not None:
        out = "\n".join(f"- `frames/{o.file}`: exactly {size}, {_s(o.what, d)}." for o in outputs)
    else:
        out = _part("name_outputs_image", stem=stem, size=size, layer=asset.layer)
    style = _s(style, d) if style is not None else _code_image_style(d, boards or (), standing)
    if layers is not None:
        layers = _s(layers, d)
    else:
        reference = (_part("name_reference_image", layer=reference_layer, plural=f"{asset.name}s")
                     if reference_layer else "")
        layers = _part("name_layers_image", layer=asset.layer, reference=reference)
    compare = _s(compare, d) if compare is not None else _part("name_compare_image", name=asset.name)
    fields = dict(what=what or asset.name, description=_s(description, d), style=style, layers=layers, source=source,
                  outputs=out, compare=compare,
                  reference_layer=_part("name_reference_layer", layer=reference_layer) if reference_layer else "",
                  **_common(d, asset, cells, scales, False, block))
    return _render("name_image", unit=f"{size} image", art=art, whose=whose,
                   look=look if look is not None else _part("name_look_code_image"), **fields)


def feedback(d: str, critique: str, round_dir: str) -> str:
    """The message that resumes a run as a fork: the person's critique verbatim and where the revision goes."""
    return _render("feedback", critique=critique, d=d, round=round_dir)


BUILDERS = {
    "small_change": small_change,
    "from_name": from_name,
    "feedback": feedback,
}
SPEC_TYPES = {"change": Change}


def _tuples(value):
    if isinstance(value, list):
        return tuple(_tuples(v) for v in value)
    return value


def spec_kwargs(spec: dict, asset_from=asset_from_spec, types: Mapping = SPEC_TYPES) -> dict:
    """A builder's keyword arguments from its JSON spec: the asset through `asset_from`, each key of `types` as
    its type."""
    kwargs = dict(spec)
    if "asset" in kwargs:
        kwargs["asset"] = asset_from(kwargs["asset"])
    for key, kind in types.items():
        if key in kwargs:
            kwargs[key] = kind(**{k: _tuples(v) for k, v in kwargs[key].items()})
    if kwargs.get("outputs") is not None:
        kwargs["outputs"] = [Output(**o) for o in kwargs["outputs"]]
    if "boards" in kwargs:
        kwargs["boards"] = tuple(kwargs["boards"])
    return kwargs


def build_from_spec(builder: str, spec: dict) -> str:
    if builder not in BUILDERS:
        raise ValueError(f"builder must be one of {', '.join(BUILDERS)}, not {builder!r}")
    return BUILDERS[builder](**spec_kwargs(spec))


def main(argv=None, builders: Mapping = BUILDERS, build=build_from_spec, prog: str = "prompts.py") -> int:
    parser = argparse.ArgumentParser(description="Render a drawing run's prompt.")
    parser.add_argument("builder", choices=sorted(builders))
    parser.add_argument("spec", help="JSON file of the builder's keyword arguments")
    parser.add_argument("-o", "--output", help="write the prompt here instead of printing it")
    args = parser.parse_args(argv)
    try:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
        prompt = build(args.builder, spec)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"{prog}: {exc}", file=sys.stderr)
        return 2
    if args.output:
        Path(args.output).write_text(prompt, encoding="utf-8")
    else:
        sys.stdout.write(prompt)
    return 0


if __name__ == "__main__":
    sys.exit(main())
