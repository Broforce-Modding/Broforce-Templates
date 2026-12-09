A small adjustment to {owner} finished {sheet}, `{file}`.

{asset}

The user's note about this image: "{note}"

{ask} This is a small adjustment to finished art: change only what the fault needs, and list every pixel changed.

Facts about this image
{facts}

Must keep
1. Its size and layout above, and where each element sits in it: nothing moves as a whole.
{keep}

{image_sizes}Way of working
1. First look at the original (layer `original` of the source file, also `{d}/inputs/original.png`) at real size and upscaled. Then look at {references}.
2. Use the Aseprite MCP tools (`mcp__aseprite__*`). `run_lua_script` is fine for setup, export and inspection.
3. {layers} Keep the references hidden; they must not appear in any export.
4. Work only in `{d}/out/`. The source file to edit is `{d}/out/{stem}.aseprite` ({frames}, {size}). Do not open anything outside `{d}/`.
5. Before delivering, look at the image at real size and at 4x, and write in `notes.md` whether it still reads as {reads} and whether {check}. Change it again if either fails.

Pixel rules: {alpha}, and {palette}.

Acceptance must provide (all under `{d}/out/`)
- `frames/{stem}.png`: exactly {size}, the `{edit_layer}` layer only.
- `compare_strip.png`: original, then adjusted, upscaled, labeled.
- `notes.md` holding:
  - what you judged {fault}, and what you changed to fix it;
  - every changed pixel, with coordinates (x,y from the top-left, 0-based) and its color before and after (or transparent), or "none";
  - the read from step 5;
  - a check that every other pixel is identical to the original, and a check of seams, stray pixels, semi-transparent pixels and cropping;
  - the final palette as hex values.

{departure}

This time make only this change, and deliver the source file and the files above.
