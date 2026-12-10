---
name: pixel-art
description: Draw or change one pixel-art image for a Broforce mod in the game's style, through a headless Claude run in Aseprite that the person judges; use whenever one is wanted, even if this skill isn't named.
---

# Pixel Art

Every script path is relative to this skill's directory. `config.py`, `requirements.py` and `run.py` run on `python3`; `extract.py` runs as `uv run --with UnityPy --with pillow --with numpy scripts/extract.py`, and every other script as `uv run --with pillow scripts/<script>.py`. Each script's usage docstring (`--help`) is the authority for its arguments.

## Entry

Run this before staging a case in a conversation that hasn't run it, and step 4 again on its triggers. The first reply it sends carries the sandbox statement under Drawing runs, step 1's location question included.

1. Run `python3 scripts/requirements.py` and report each requirement line it prints by name, a found one as `found` and any other with the line's text after the name. For each of `aseprite`, `aseprite-mcp server` and `game data folder` reported `not found` whose location the request does not give, ask the person for its location in one message, offering the defaults in Requirements, with the install steps for anything not installed, and any `uv` or `claude code` line reported `not found` with its install.
2. Store each location the request gives or the person answers: `python3 scripts/config.py set aseprite <file> server <dir> game_data <dir>`, naming only those keys. Never write the config file by hand.
3. Once step 2 has stored a location, run `python3 scripts/requirements.py` again and report its lines as step 1 says, after step 1's. Plan no run until its latest output reads `6 of 6 requirements found`. Until it does, a reply carries, beside what an invoking skill's own entry requires, only the requirement lines, the sandbox statement and, for each item still not found, step 1's ask with the item's `not found (...)` detail: no description of the run to come and no other question. Then return to step 2.
4. Run `extract.py` when a stage fails with `no extraction index`, when the game data folder has changed since the last extraction, and when the person says the game updated. Report its `missing <kind> <key>` lines to the person.

## Requirements

| Requirement | Install | Location |
| --- | --- | --- |
| Aseprite | The paid build from aseprite.org, Steam or itch.io, 19.99 US dollars. The trial cannot save, so it cannot run a drawing. | Config `aseprite`, then `ASEPRITE_PATH`, then `PATH`. Linux: the `.deb` or AppImage, or Steam's `~/.steam/debian-installation/steamapps/common/Aseprite/aseprite`. Windows: `C:\Program Files\Aseprite\Aseprite.exe`, or Steam's `C:\Program Files (x86)\Steam\steamapps\common\Aseprite\Aseprite.exe`. |
| aseprite-mcp server | `git clone https://github.com/diivi/aseprite-mcp <dir>`, `git -C <dir> checkout a89b205`, then `uv sync` in `<dir>` before the first run. | Config `server`: the checkout, at `a89b205`, with its `.venv` |
| uv | Astral's installer | `PATH` |
| Game data folder | The person's own Broforce install | Config `game_data`: the folder holding `StreamingAssets/sharedtextures.assetbundle`. Windows `C:\Program Files (x86)\Steam\steamapps\common\Broforce\Broforce_beta_Data\`, native Linux `~/.local/share/Steam/steamapps/common/Broforce/Broforce_Data/` (`Broforce_beta_Data` under Proton) |
| Claude Code | 2.1.302 or later, signed in to a Pro, Max, Ultra, Team or Enterprise plan or given an API key; the free plan has no Claude Code | `claude` on `PATH` |

Windows is untested. Under WSL, install Aseprite on the side `claude` runs on.

## Drawing runs

`run.py` launches each run as a separate headless `claude -p` on Opus 5.5 at `xhigh`, whose only tools are the Aseprite server's, from the case directory. It loads no settings files, CLAUDE.md, rules, skills, agents or hooks, so everything a run needs is in its prompt and its case directory.

- **Credentials.** Because no settings file loads, a run authenticates only from the environment `run.py` starts in: a signed-in Claude Code, or the provider's variables exported (`ANTHROPIC_API_KEY`, or the Bedrock or Vertex ones). An `apiKeyHelper` or an `env` block in a settings file never reaches it. Signed in to a plan, runs draw on that plan's limits; a set `ANTHROPIC_API_KEY` bills the key instead. A run that cannot authenticate fails in seconds, `run.py` removes its files and prints what to fix, and the same command runs again once it is fixed.
- **Sandbox statement**, sent as Entry says: the server's `run_lua_script` tool runs unrestricted Lua, with file and OS access, on this machine, and Claude Code's sandbox does not confine MCP servers, so nothing sandboxes a drawing run; on native Windows Claude Code has no sandbox at all.

## Input rights and cost

Send both to the person before a case's first launch, or with the command a held launch hands over, unless they have already agreed to both for the work the case belongs to. Launch only once they agree.

- **Input rights.** Every image given to a run as input, the base game's frames included, goes to Anthropic as model input, and the person warrants they hold the rights to it.
- **Cost.** 1.63–9.90 US dollars and 5–42 minutes per run, API-equivalent.

## A single image

1. **Stage.** Write the stage JSON at `<project>/pixel-art-runs/<case>.stage.json`, `<project>` being the folder holding the image, and run `case.py stage <stage json>`. It carries `start` (`from_name` or `small_change`), `project`, `case` (letters, digits, `.`, `_`, `-`) and `asset`: `{"kind": "image", "file": <path relative to the project>, "size": [W, H]}`, with `"cell": N | [W, H]`, its frame size, when the code that loads the image cycles frames, the cells numbered as a sheet's, and `"name"` where the file's stem doesn't say what it is. `size` is the whole image: its frame size or, when its code cycles frames, `cell` times the columns and rows those frames fill; read it from the code that loads the image or the size the place showing it takes, and for a drawing scaled up, from An image larger than its pixel art. Per starting point (`case.py`'s `Unit` names every field):
   - `small_change`: the image exists. `references`, frames of the image the person likes, as `{"name", "cells"}`, each name letters, digits, `_` or `-`, only for an image with `cell`; `edit_layer`, default `edit`.
   - `from_name`: nothing more.

   It prints the case directory and the next commands. A refusal exits 2 naming its cause, a missing Aseprite or a failed source build included, and leaves no case directory: correct it and stage again.
2. **Complete `spec.json`** in the case directory with the text the builder's signature in `prompts.py` takes beyond what staging wrote:
   - `from_name`: `description`, the person's description of the image, with what each frame shows when the image has a `cell`. `whose`, the words before the image's name in the prompt's first line, defaults to `for Broforce: the`.
   - `small_change`: `change`, every field of `prompts.py`'s `Change`: `cells` `[0]`, its source being one frame of the image's size; the person's note verbatim; the change's facts in a sentence or two, and what each frame shows when the image has a `cell`, with no pixel size, position or frame-by-frame choreography of what is to be drawn; an ask that changes only what the fault needs, keeping poses, outfits and colors. `owner`, whose image it is, and `reads`, what it must still read as, are optional; without them it is the image and must read as the image.
3. **Render and check:** `prompts.py <start> <case>/spec.json -o <case>/prompt.md`, then `case.py check <case> <case>/prompt.md`. On exit 1 it lists each path the prompt names that staging did not write: correct the spec text and render again.
4. **Launch** `python3 scripts/run.py <case>` in the background, as Input rights and cost allows, and wait for its completion notification. When the request holds the launch, send the exact command, its paths absolute, and the case directory, saying a later request naming it resumes at judging once the run finishes, and stop; that request resumes at step 5 once `<case>/run.exit` exists. `run.py` exits with the session's exit code, or 2 naming a missing requirement or argument, and its last line names the session id, cost and time. It refuses a run that has finished or is still running, and relaunches one that died.
5. **Judging images:** `judging.py <case>/out`, which writes each image on a `#404040` backdrop at real size and enlarged, with `index.md`, into `<case>/out/judging/`.
6. **Judge at game size** in Judging's game-size shape. Your own look and any reviewer's settle nothing.
   - **Pass:** for an image larger than its pixel art, that section's scaling; otherwise return as What it returns says.
   - **Anything else:** the person's words go to Feedback verbatim.

## An image larger than its pixel art

1. For a 256×256 image, stage the drawing at 32×32 for a figure or prop, or 40×40 for a portrait, as its own file beside the image, and run A single image through step 6.
2. Once the person passes the drawing, `<case>/out[/<tag>]/frames/<stem>.png`, run `upscale.py <drawing> <case>/out[/<tag>]/<stem>_256.png --review <case>/out[/<tag>]/<stem>_review.png`. On exit 1, a drawing with no opaque pixel or one too large, report its message to the person.
3. Send Judging's review-sheet shape.
   - **Pass:** return as What it returns says.
   - **Anything else:** the person's words go to Feedback verbatim, and its round's passed drawing is scaled again from step 2.

## Judging

Game-size shape:

```
Judge at game size — <case directory>[/<tag>]: <image file>
Run: <starting point> — <the last line run.py printed>
Images, real size and enlarged:
- <judging dir>/<name>_1x.png and <name>_<N>x.png — <what index.md says it shows>
Declared departures: <each departure the round's notes.md declares, verbatim, or "none">

Answer: pass, or what is wrong in your own words, which go to the next round verbatim.
```

Review-sheet shape:

```
Judge the scaled image — <case directory>[/<tag>]: <256 file>
Review sheet: <review file> — on a dark and a light backdrop, the 256 image, smoothed to 64 and 32 px as a mod manager shows it, and the drawing at real size

Answer: pass, or what is wrong in your own words, which go to the next round verbatim.
```

## Feedback

Entry: the person rejected a result, or the invoking skill gives a finding on what the drawing shows.

1. Take the next unused tag, `feedback-<N>`, and write `<case>/<tag>.json` holding `{"d": <case directory, absolute>, "critique": <the person's words verbatim>, "round_dir": <tag>}`.
2. Run `prompts.py feedback <case>/<tag>.json -o <case>/<tag>.md`.
3. Launch `python3 scripts/run.py <case> --feedback <case>/<tag>.md --session <id> --tag <tag>` in the background, `<id>` the `session_id` in `run.json`, or in `run-<tag>.json` of the round being revised, and send the feedback round shape. A held launch goes as A single image's step 4 says, resuming at step 4 here once `<case>/run-<tag>.exit` exists.

   ```
   Feedback round — <case directory>/<tag>, forked from session <id>
   Sent verbatim: <the person's words>
   ```
4. Continue at A single image's step 5 with `<case>/out/<tag>` for `<case>/out`.

## What it returns

To the person or the invoking skill:

```
Image: <the passed drawing, absolute>
Scaled: <the 256×256 file, absolute>
Case: <case directory, absolute>
Drawn by: Claude Opus 5.5
```

`Scaled:` only for an image larger than its pixel art.

Send with the return: a mod uploaded to Nexus Mods declares its AI use, this image included, with the one tag `broforce-modding`'s [build-and-release.md](https://raw.githubusercontent.com/Broforce-Modding/Broforce-Templates/master/.claude/skills/broforce-modding/references/build-and-release.md) › AI-use disclosure gives for the whole mod, which is `AI Media` when the image is the mod's icon or page art and nothing else in the mod is AI-made.
