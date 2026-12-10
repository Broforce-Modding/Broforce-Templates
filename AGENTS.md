# Broforce-Templates

Templates: `Bro Template/` (uses BroMakerLib), `Mod Template/`, `Wardrobe Template/`, `JSON Bro Template/` (no code; its bro uses BroMakerLib), `ThunderstorePackage/`. `Scripts/` holds the build files synced to the repos on this build system (`python3 Scripts/src/broforce_tools/sync.py`, or `bt update-build-files` into the current repo) and the `bt` CLI, which sets up repos for the build system, creates projects from the templates, packages them for Thunderstore and installs Thunderstore packages into an r2modman profile. Mods ship as Thunderstore packages installed through r2modman.

Setup, Unity Mod Manager, logs and debugging, multiplayer testing and Thunderstore releases are documented in the [BroforceMods wiki](https://github.com/alexneargarder/BroforceMods/wiki); clone `https://github.com/alexneargarder/BroforceMods.wiki.git` to search it locally.

## Templates

- `bt create` replaces, in the files matching the type's `file_patterns` (`PROJECT_TYPES`), the folder name (`Mod Template`), its underscore form (`Mod_Template`), the class prefix (`ModTemplate`, `BroTemplate`, `WardrobeTemplate`, `JSONBroTemplate`) and `AUTHOR_NAME`, and gives files and folders named after the template or prefix the new name. Template edits use only these placeholders.
- Before writing anything, `bt create` checks the template holds every placeholder in its type's `anchors` (and `rocketlib_anchors` with `-r`), and `bt init-thunderstore` checks `ThunderstorePackage/README.md` for `README_ANCHORS`; a miss exits 1 with nothing written, so a placeholder removed from a template comes out of that list too.
- `bt create -r` inserts the RocketLib reference before the project file's `<Reference Include="UnityModManager">` line at that line's indentation, its `<HintPath>` at the next line's, and leaves a file already referencing RocketLib; keep that line in the Mod and Bro templates, with its child element on the next line.
- A wardrobe's or JSON bro's placeholder images are listed in its type's `placeholder_files`, and `bt package` warns while a project still holds one unchanged; renaming or adding one changes that list.
- Templates resolve references through `$(LibPath)` (the building checkout's own `libs/` when it holds `Assembly-CSharp.dll`, else a props or environment value, else BroforceMods' `libs/`) and `$(BroMakerLibPath)`. This repo's `libs/` is a copy that builds in this repo use, and that `bt` points another repo's `LibPath` at only when that repo has no such `libs/` of its own and no BroforceMods clone sits beside it. Neither `libs/` has subfolders: put a DLL a template references, or one a referenced DLL depends on, directly in both.
- Test a template change outside any real repo: with the live `bt` from `nix develop` in `Scripts/` (an installed `bt` uses its bundled templates), run `bt create -t <type> -n <name> -a <author> -o <absolute path of an existing empty dir> --game-path <a UMM folder, with BroMaker installed for a bro> -y --no-thunderstore`, then `make <target> INSTALL=no LibPath=<this repo>/libs` there.
- The additional permission at the end of the root `LICENSE`, after the GPL-3.0 text, lists the files `bt` copies or writes into a repo, apart from the `LICENSE` it writes, and names the template parts that aren't the copyright holder's own work: a change that adds, renames or removes such a part, or such a file, updates it.
- Install a mod built from source only through its build, never by copying a DLL by hand into `_ModContent/` or the game.

## Logging

- Never call `UnityEngine.Debug.Log`: its output never reaches the Unity Mod Manager (UMM) log.
- Log through `Main.mod.Logger.Log(...)` in a UMM mod, `this.Log(...)` (BroMakerLib's `ICustomHero` extension) in a BroMaker bro's hero class and `BMLogger.Log(...)` in its other classes.
- For file logging, extend RocketLib's logger; never write ad-hoc file output in a mod.

## Logs

- **UMM log** (UMM's and every mod logger's output): `UMM/Core/Log.txt` in the r2modman profile the game ran with, under `%AppData%\r2modmanPlus-local\Broforce\profiles\<profile>\` on Windows, and on Linux `~/.config/r2modmanPlus-local/Broforce/profiles/<profile>/` for native r2modman or `~/.var/app/io.github.ebkr.r2modman/config/r2modmanPlus-local/Broforce/profiles/<profile>/` for Flatpak r2modman.
- `bt log` prints the UMM log, `<BroforcePath>/Core/Log.txt` from the props (for a game folder, `Log.txt` in `Managed/UnityModManager/` under its data folder when Unity Mod Manager's `UnityModManager.dll` is there), or with `--profile <name>` (or no `BroforcePath`, then `Default`) that profile's, under Windows r2modman's folder (`%APPDATA%`) on Windows and WSL, else under the native folder (`$XDG_CONFIG_HOME`, default `~/.config`) when its `r2modmanPlus-local` exists, else the Flatpak one when Flatpak r2modman is installed. `--mod <Id>` keeps that mod's lines and the unprefixed lines after them, `--tail N` the last N, `-f` follows across game starts.
- **Unity player log** (the engine's log from process start, overwritten each launch): read it when the UMM log is missing or doesn't record the failure being traced. Windows `%USERPROFILE%\AppData\LocalLow\Free Lives\Broforce\output_log.txt`; native Linux `~/.config/unity3d/Free Lives/Broforce/Player.log`, or `~/.var/app/com.valvesoftware.Steam/.config/unity3d/Free Lives/Broforce/Player.log` for Flatpak Steam and `~/snap/steam/common/.config/unity3d/Free Lives/Broforce/Player.log` for Snap Steam; Proton `<Steam library>/steamapps/compatdata/274190/pfx/drive_c/users/steamuser/AppData/LocalLow/Free Lives/Broforce/output_log.txt`.

## In-game testing

- Before reporting a game run, account for every crash, error, exception and BroMaker Issues entry its log holds: trace it to its cause in source, or show it in a vanilla or default-branch run of the same steps.
- Never crash the game on purpose, or drive it with a load normal play doesn't produce.

## Code style

- Comment only a genuinely complex algorithm or an engine or runtime gotcha the code can't show: at most two lines, at the point of use, never wrapped to a column width. No labels, rationale, ordering or coupling notes, contracts, restatements, deletions or history; keep existing label comments.
- No doc blocks, except a one-sentence XML `///` comment on a public API another project calls.

## Commits

- A commit is one subject line with no body: an imperative verb first, naming at most its two largest changes, with no trailing period.

## Changelogs

- `Changelog.md` in the project's release folder, normally `Releases/<ProjectName>/`; `bt`'s rule for finding it is in `Scripts/src/broforce_tools/AGENTS.md`. Headers are `## vX.Y.Z`, newest first; `(unreleased)` on the topmost marks a version not yet packaged. Keep that header at the version being worked on: `bt package` packages the highest of it, `manifest.json`'s `version_number` and `Info.json`/`.mod.json`'s `Version`.
- Entries are `-` bullets, each a change a player would notice in one short, non-technical clause of at most 20 words, never a list of symptoms, names or implementation detail. A branch adds at most one bug-fix line: one clause saying what its fixes change for a player.
- Write a branch's lines once its changes are complete, covering the whole branch.
- Versioning: `v1.0.X` for minor features, non-breaking changes and small fixes; `v1.X.0` for breaking changes, significant features and BroMaker compatibility updates; `vX.0.0` for major rewrites or major new features.

## Docs

- Repo docs (`AGENTS.md` files, READMEs, tool descriptions, changelogs) state the current contract only: no other project's defects, transitional caveats or fixes in progress.
- A change to what a modder runs, sets or reads in `bt` or the build files updates the BroforceMods wiki's [`bt` page](https://github.com/alexneargarder/BroforceMods/wiki/Using-the-broforce-tools-Script) or [The-Build-System](https://github.com/alexneargarder/BroforceMods/wiki/The-Build-System), in the same change. Anything else stays off the wiki and goes in this repo's `AGENTS.md` files and, for a `bt` command or flag no modder runs, its `--help`.
- A change to `bt`, the templates or the build files updates what `ONBOARDING.md` says about them in the same PR.

## Releases

- Unity Mod Manager comes from Thunderstore as a dependency of every mod package: never point install instructions at a Nexus Mods UMM page or a manual UMM install.
- Mod READMEs and Thunderstore pages, `ThunderstorePackage/README.md` included, link the end-user setup guide: https://steamcommunity.com/sharedfiles/filedetails/?id=2434812447

## Index

- `Scripts/`: the synced build files (MSBuild targets, `Makefile.common`, props, formatting), `src/broforce_tools/sync.py`, and `bt`'s packaging, tests and fixtures.
- `Scripts/src/broforce_tools/`: the `bt` CLI's conventions and behavior.
- `.claude/skills/pixel-art/scripts/`: the pixel-art skill's scripts; test them from the repo root with `uv run --with pytest --with pillow python -m pytest .claude/skills/pixel-art/scripts/tests`.
