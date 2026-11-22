# Broforce modding repos

Templates: `Bro Template/` (uses BroMakerLib), `Mod Template/`, `Wardrobe Template/`, `JSON Bro Template/` (no code; its bro uses BroMakerLib), `ThunderstorePackage/`. `Scripts/` holds the build files synced to the repos on this build system (`python3 Scripts/src/broforce_tools/sync.py`, or `bt update-build-files` into the current repo) and the `bt` CLI, which sets up repos for the build system, creates projects from the templates, packages them for Thunderstore and installs Thunderstore packages into an r2modman profile. Mods ship as Thunderstore packages installed through r2modman.

Setup, Unity Mod Manager, logs and debugging, multiplayer testing and Thunderstore releases are documented only in the [BroforceMods wiki](https://github.com/alexneargarder/BroforceMods/wiki); clone `https://github.com/alexneargarder/BroforceMods.wiki.git` to search it locally.

## Templates

- `bt create` replaces, in the files matching the type's `file_patterns` (`PROJECT_TYPES`), the folder name (`Mod Template`), its underscore form (`Mod_Template`), the class prefix (`ModTemplate`, `BroTemplate`, `WardrobeTemplate`, `JSONBroTemplate`), `AUTHOR_NAME`, and `BROMAKER_VERSION` in a bro's or JSON bro's JSON, and renames files and folders named after the template or prefix. Template edits use only these placeholders.
- Before writing anything, `bt create` checks the template holds every placeholder in its type's `anchors` (and `rocketlib_anchors` with `-r`), and `bt init-thunderstore` checks `ThunderstorePackage/README.md` for `README_ANCHORS`; a miss exits 1 with nothing written, so a placeholder removed from a template comes out of that list too.
- `bt create -r` inserts the RocketLib reference before the project file's `<Reference Include="UnityModManager">` line at that line's indentation, its `<HintPath>` at the next line's, and leaves a file already referencing RocketLib; keep that line in the Mod and Bro templates, with its child element on the next line.
- A wardrobe's or JSON bro's placeholder images are listed in its type's `placeholder_files`, and `bt package` warns while a project still holds one unchanged; renaming or adding one changes that list.
- Templates resolve references through `$(LibPath)` (default BroforceMods' `libs/`, which has no subfolders: put a new DLL directly in it) and `$(BroMakerLibPath)`. This repo's `libs/` is a copy no project references.
- Test a template change outside any real repo: with the live `bt` from `nix develop` in `Scripts/` (an installed `bt` uses its bundled templates), run `bt create -t <type> -n <name> -a <author> -o <absolute path of an existing empty dir> -y --no-thunderstore`, then `make <target> INSTALL=no LibPath=<this repo>/libs` there, adding `BroforcePath=<a UMM folder with BroMaker installed>` for a bro.
- Install a mod built from source only through its build, never by copying a DLL by hand into `_ModContent/` or the game.

## Ecosystem

- **[Unity Mod Manager fork](https://github.com/alexneargarder/unity-mod-manager)**: the loader; RocketLib, BroMakerLib and mods using neither reference `UnityModManager.dll` directly.
- **[RocketLib](https://github.com/Gorzontrok/RocketLib)**: shared library (menus, settings, custom triggers, fixes to the game's RPC handling, loggers, UI), on UnityModManager only.
- **[Bro-Maker](https://github.com/Gorzontrok/Bro-Maker)** (BroMakerLib): framework for custom playable bros, on RocketLib; guides in its [wiki](https://github.com/Gorzontrok/Bro-Maker/wiki).
- **[unity-inspector-mcp](https://github.com/alexneargarder/unity-inspector-mcp)**: MCP server for inspecting and controlling the running game, paired over TCP with BroforceMods' `Unity Inspector Mod`.
- **[r2modmanPlus fork](https://github.com/alexneargarder/r2modmanPlus)**: the mod manager whose local Broforce profiles builds install into.
- **[BroforceMods](https://github.com/alexneargarder/BroforceMods)**: mods laid out as `<Name>/<Name>/`, packages in `Releases/<Name>/`, reference DLLs in `libs/`.
- **[Mods-Broforce](https://github.com/Gorzontrok/Mods-Broforce)**: its `make build` covers the ten projects importing `BroforceModBuild.targets` (SkipIntro, ExpendablesBrosInGame, FilteredBros, 007_Patch, DresserMod, AutoEnterPassword, OnlyPockettedSpecialAmmo, SearchLocalCampaignFaster, SmallerHUD, ShowAvatarFaceHugger); the rest don't import it, most keeping hardcoded references, and its top-level `RocketLib/` holds stale release zips, not RocketLib source.
- **[CustomBros](https://github.com/Gorzontrok/CustomBros)**, **[VojkanBroforceMods](https://github.com/VojkanSE87/BroforceMods)**, **[BroforceOverhaulProject](https://github.com/Gorzontrok/BroforceOverhaulProject)**: other mod collections.
- **[Broforce-Source](https://github.com/alexneargarder/Broforce-Source)**: `decompile.py` decompiles the game's `Assembly-CSharp.dll` from a local install into a C# source tree with folder docs and an IL dump. Mods compile against the copy in each repo's `libs/`. [Broforce-Docs](https://github.com/alexneargarder/Broforce-Docs) holds XML API docs for the game classes, which the script inlines into the tree by default.

## Logging

- Never call `UnityEngine.Debug.Log`: its output never reaches the Unity Mod Manager (UMM) log.
- Log through `Main.mod.Logger.Log(...)` in a UMM mod, `this.Log(...)` (BroMakerLib's `ICustomHero` extension) in a BroMaker bro's hero class and `BMLogger.Log(...)` in its other classes.
- For file logging, extend RocketLib's logger; never write ad-hoc file output in a mod.

## Logs

- **UMM log** (UMM's and every mod logger's output): `UMM/Core/Log.txt` in the r2modman profile the game ran with, under `%AppData%\r2modmanPlus-local\Broforce\profiles\<profile>\` on Windows, and on Linux `~/.config/r2modmanPlus-local/Broforce/profiles/<profile>/` for native r2modman or `~/.var/app/io.github.ebkr.r2modman/config/r2modmanPlus-local/Broforce/profiles/<profile>/` for Flatpak r2modman.
- `bt log` prints the UMM log, `<BroforcePath>/Core/Log.txt` from the props, or with `--profile <name>` (or no `BroforcePath`, then `Default`) that profile's, under the native folder (`$XDG_CONFIG_HOME`, default `~/.config`) when its `r2modmanPlus-local` exists, else the Flatpak one when Flatpak r2modman is installed. `--mod <Id>` keeps that mod's lines and the unprefixed lines after them, `--tail N` the last N, `-f` follows across game starts.
- **Unity player log** (the engine's log from process start, overwritten each launch): read it when the UMM log is missing, for engine errors and for native crashes. Windows `%USERPROFILE%\AppData\LocalLow\Free Lives\Broforce\output_log.txt`; native Linux `~/.config/unity3d/Free Lives/Broforce/Player.log`; Proton `<Steam library>/steamapps/compatdata/274190/pfx/drive_c/users/steamuser/AppData/LocalLow/Free Lives/Broforce/output_log.txt`.

## In-game testing

- Before reporting a game run, account for every crash, error, exception and BroMaker Issues entry its log holds: trace it to its cause in source, or show it in a vanilla or default-branch run of the same steps.
- Never crash the game on purpose, or drive it with a load normal play doesn't produce.

## Code style

- Comment only a genuinely complex algorithm or an engine or runtime gotcha the code can't show: at most two lines, at the point of use, never wrapped to a column width. No labels, rationale, ordering or coupling notes, contracts, restatements, deletions or history; keep existing label comments.
- No doc blocks on files, classes, methods or fields, except a one-sentence XML `///` comment on a public API another project calls.

## Commits

- A commit is one subject line with no body: an imperative verb first, naming at most its two largest changes, with no trailing period.

## Changelogs

- `Changelog.md` in the project's release folder, normally `Releases/<ProjectName>/`; `bt`'s rule for finding it is in `Scripts/src/broforce_tools/AGENTS.md`. Headers are `## vX.Y.Z`, newest first; `(unreleased)` on the topmost marks a version not yet packaged. Keep that header at the version being worked on: `bt package` packages the highest of it, `manifest.json`'s `version_number` and `Info.json`/`.mod.json`'s `Version`.
- Entries are `-` bullets, each a change a player would notice in one short, non-technical clause of at most 20 words, never a list of symptoms, names or implementation detail. A branch adds at most one bug-fix line: one clause saying what its fixes change for a player.
- Write a branch's lines once its changes are complete, covering the whole branch.
- Versioning: `v1.0.X` for minor features, non-breaking changes and small fixes; `v1.X.0` for breaking changes, significant features and BroMaker compatibility updates; `vX.0.0` for major rewrites or major new features.

## Docs

- Repo docs (`AGENTS.md` files, READMEs, tool descriptions, changelogs) state the current contract only: no other project's defects, transitional caveats or fixes in progress.
- A change to a `bt` command, a flag or the build files' behavior updates the BroforceMods wiki's [`bt` page](https://github.com/alexneargarder/BroforceMods/wiki/Using-the-broforce-tools-Script) or [The-Build-System](https://github.com/alexneargarder/BroforceMods/wiki/The-Build-System) in the same change, except `bt stamp` and the `.build-stamp*.json` files, documented only in `bt stamp --help` and the `AGENTS.md` files under `Scripts/`.

## Releases

- Unity Mod Manager comes from Thunderstore as a dependency of every mod package: never point install instructions at a Nexus Mods UMM page or a manual UMM install.
- Mod READMEs and Thunderstore pages, `ThunderstorePackage/README.md` included, link the end-user setup guide: https://steamcommunity.com/sharedfiles/filedetails/?id=2434812447

## Index

- `Scripts/`: the synced build files (MSBuild targets, `Makefile.common`, props, formatting), `src/broforce_tools/sync.py`, and `bt`'s packaging, tests and fixtures.
- `Scripts/src/broforce_tools/`: the `bt` CLI's conventions and behavior.
