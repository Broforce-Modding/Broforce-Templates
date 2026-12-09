I want to use Aseprite to draw a pixel image {whose} {what}, on one {unit}.

{asset}

The whole description: {description}

[The game's {art}]
{style}

Must keep
1. Every element reads as the thing it is at game size. Look at the image at its real size as well as upscaled.
2. No part is a plain filled rectangle where the game's art shapes that part. {look}

{image_sizes}Way of working
1. Use the Aseprite MCP tools (`mcp__aseprite__*`) to draw; do not use scripts to automatically generate or transform pixels of the drawing. `run_lua_script` is fine for setup, export and inspection, not for producing the drawing's pixels.
2. {layers}
3. Work only in `{d}/out/`. The source file to edit is `{d}/out/{source}.aseprite` ({frames}, {size}{reference_layer}). Do not open anything outside `{d}/`.

Pixel rules: {alpha}, and a small palette of your own choosing.

Acceptance must provide (all under `{d}/out/`)
{outputs}
- `compare_strip.png`: {compare}
- `notes.md` holding:
  - how you drew each part and why;
  - a check of transparent seams, stray pixels, semi-transparent pixels and cropping;
  - the final palette as hex values.

If something really cannot be drawn within these rules, I am not available to choose: make the smallest departure that works, and declare it in `notes.md`.

This time make only the {what}, and deliver the source file and the files above.
