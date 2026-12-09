I want to use Aseprite to draw a pixel image for a bro for Broforce: his bolt, on one 48x32 image.

[The asset]
The bolt, `projectiles/bolt.png`, is one 48x32 image, drawn and written whole: 6 frames of 16x16, 3 to a row, numbered from 0, left to right and top to bottom.

The whole description: An iron bolt, point to the right.

[The game's art]
`/project/pixel-art-runs/bolt/inputs/vanilla_standing_composites_1.png` shows the game's own bros standing. Use them for how this game draws: how few pixels a piece of gear takes, how outlines and shading are placed. No shape is copied from them. `/project/pixel-art-runs/bolt/inputs/standing.png` is the bro this image belongs to: its colors come from him.

Must keep
1. Every element reads as the thing it is at game size. Look at the image at its real size as well as upscaled.
2. No part is a plain filled rectangle where the game's art shapes that part. Look at how the art above shapes gear and edges before you draw this.

[Image sizes]
Files directly in `/project/pixel-art-runs/bolt/inputs/` are at real size: use them to look at game size.

Way of working
1. Use the Aseprite MCP tools (`mcp__aseprite__*`) to draw; do not use scripts to automatically generate or transform pixels of the drawing. `run_lua_script` is fine for setup, export and inspection, not for producing the drawing's pixels.
2. Keep the drawing on one editable layer, `bolt`.
3. Work only in `/project/pixel-art-runs/bolt/out/`. The source file to edit is `/project/pixel-art-runs/bolt/out/bolt.aseprite` (1 frame, 48x32). Do not open anything outside `/project/pixel-art-runs/bolt/`.

Pixel rules: binary alpha only (every pixel fully opaque or fully transparent), no anti-aliasing, no semi-transparency, and a small palette of your own choosing.

Acceptance must provide (all under `/project/pixel-art-runs/bolt/out/`)
- `frames/bolt.png`: exactly 48x32, the `bolt` layer.
- `compare_strip.png`: the finished bolt at real size and upscaled, labeled.
- `notes.md` holding:
  - how you drew each part and why;
  - a check of transparent seams, stray pixels, semi-transparent pixels and cropping;
  - the final palette as hex values.

If something really cannot be drawn within these rules, I am not available to choose: make the smallest departure that works, and declare it in `notes.md`.

This time make only the bolt, and deliver the source file and the files above.
