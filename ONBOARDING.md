# Getting started with Broforce modding

If you're new to Broforce modding, or you're an AI agent that was given this page's URL, start here. This page lists the repos and wikis Broforce modding uses, how to set up and build your first mod, and how to set up a coding agent to work in them.

## The repos and wikis

### Libraries

- **[Unity Mod Manager](https://github.com/Broforce-Modding/unity-mod-manager)** is the mod loader every Broforce mod runs through. It's a fork of [newman55's Unity Mod Manager](https://github.com/newman55/unity-mod-manager), and it's what the UMM package on Thunderstore installs.
- **[RocketLib](https://github.com/Broforce-Modding/RocketLib)** is the shared modding library, with menus, settings, custom triggers, fixes to the game's multiplayer RPCs, loggers and UI. Most mods use it.
- **[Bro-Maker](https://github.com/Broforce-Modding/Bro-Maker)** has BroMakerLib, the library custom bros are made with, which installs as the BroMaker mod. It handles abilities, cutscenes, unlocks and loading the bros into the game.

### Tools

- **[Broforce-Templates](https://github.com/Broforce-Modding/Broforce-Templates)** (this repo) has the templates for mods, bros, bros with no code and DresserMod wardrobes, the shared build files (`BroforceModBuild.targets` and `Makefile.common`), and `bt`, a Python CLI that sets up a repo for the build files, creates projects from the templates, packages them for Thunderstore and installs Thunderstore packages into an r2modman profile.
- **[r2modman](https://github.com/ebkr/r2modmanPlus)** is the mod manager for Thunderstore. It installs mods and keeps the Broforce profiles that your builds install into.
- **[unity-inspector-mcp](https://github.com/Broforce-Modding/unity-inspector-mcp)** is an MCP server that lets an AI agent inspect and control the game through the [Unity Inspector Mod](https://github.com/alexneargarder/BroforceMods/tree/master/Unity%20Inspector%20Mod).
- **[Broforce-Source](https://github.com/Broforce-Modding/Broforce-Source)** has a script that decompiles your own copy of the game into a C# source tree with folder docs and an IL dump.

### Mod collections

- **[BroforceMods](https://github.com/alexneargarder/BroforceMods)** has alexneargarder's custom bros and mods.
- **[Mods-Broforce](https://github.com/Gorzontrok/Mods-Broforce)** is Gorzontrok's mod collection.
- **[CustomBros](https://github.com/Gorzontrok/CustomBros)** has Gorzontrok's custom bros.
- **[VojkanSE87/BroforceMods](https://github.com/VojkanSE87/BroforceMods)** has VojkanSE87's custom bros and mods.
- **[BroforceOverhaulProject](https://github.com/Gorzontrok/BroforceOverhaulProject)** has more of Gorzontrok's mods.

### Docs

- **[BroforceMods wiki](https://github.com/alexneargarder/BroforceMods/wiki)** covers general modding: setting up, writing a Unity Mod Manager mod, patching with Harmony, the build system and `bt`, reading the game's code, debugging, multiplayer and releasing on Thunderstore. It also has guides to RocketLib's main features.
- **[Bro-Maker wiki](https://github.com/Broforce-Modding/Bro-Maker/wiki)** covers making custom bros with BroMaker, either in C# or from a JSON file, along with spritesheets, cutscenes and unlocks.
- **[Broforce-Docs](https://github.com/Broforce-Modding/Broforce-Docs)** has XML docs for some of the game's classes. BroforceMods' `libs/` already has a copy of its `Assembly-CSharp.xml`, so the docs show up as tooltips in your editor. The [Broforce-Docs wiki](https://github.com/Broforce-Modding/Broforce-Docs/wiki) has the same docs as a page per class.

### How they depend on each other

Unity Mod Manager loads the mods in your r2modman profile's `UMM/Mods/` folder when the game starts. RocketLib and BroMaker are mods in that folder too, and a mod that uses one of them needs it installed there as well. BroMaker needs RocketLib. Custom bros aren't Unity Mod Manager mods, BroMaker loads them from `UMM/BroMaker_Storage/` instead.

A build compiles against the game, Unity and Harmony DLLs in the `libs/` folder of the BroforceMods clone next to your repo, and against the RocketLib and BroMakerLib installed in your r2modman profile when your project uses them. It installs your mod into that profile too.

Players install mods from Thunderstore's [Broforce community](https://thunderstore.io/c/broforce/) with r2modman. Every mod package there depends on the UMM package, mods that use RocketLib depend on RocketLib, and custom bros depend on BroMaker, so r2modman installs those along with the mod.

## Setting up

The flags for each `bt` command below are on the BroforceMods wiki's [Using the broforce-tools Script](https://github.com/alexneargarder/BroforceMods/wiki/Using-the-broforce-tools-Script) page.

1. Install the Required Tools for your OS from [Setting Up a Development Environment](https://github.com/alexneargarder/BroforceMods/wiki/Setting-Up-a-Development-Environment), plus Git, Python 3.9 or newer and pipx, which the same page links in its Broforce-Templates entry under Optional Tools.

2. Make a parent folder for your clones, and clone these into it side by side:

   ```bash
   git clone https://github.com/Broforce-Modding/Broforce-Templates.git
   git clone https://github.com/alexneargarder/BroforceMods.git
   git clone https://github.com/Broforce-Modding/RocketLib.git
   git clone https://github.com/Broforce-Modding/Bro-Maker.git
   git clone https://github.com/alexneargarder/BroforceMods.wiki.git
   git clone https://github.com/Broforce-Modding/Bro-Maker.wiki.git
   ```

   Broforce-Templates has `bt` and the build files, and BroforceMods has the `libs/` folder your projects compile against. RocketLib and Bro-Maker are the source of the two libraries, so you can read how their APIs work. `BroforceMods.wiki/` and `Bro-Maker.wiki/` are the two wikis as repos of Markdown files, so an agent can search the guides locally instead of fetching pages. The other repos above are optional, so only clone the ones you're working on. Clone VojkanSE87/BroforceMods as `VojkanBroforceMods`, since you already have a `BroforceMods` folder.

3. Install `bt` from the parent folder, then open a new terminal so it's on your PATH:

   ```bash
   pipx install ./Broforce-Templates/Scripts
   pipx ensurepath
   ```

   This installs the `bt` and `broforce-tools` commands, which are the same thing.

4. Install Unity Mod Manager into r2modman's Default profile, along with RocketLib and BroMaker if your mod uses them. [Setting Up Your Profile and Repo](https://github.com/alexneargarder/BroforceMods/wiki/Setting-Up-a-Development-Environment#setting-up-your-profile-and-repo) on Setting Up a Development Environment goes over doing that in r2modman.

   If you're an agent, or you're only using a terminal, install Unity Mod Manager with `bt` instead when the Default profile doesn't have it yet, which means its `UMM` folder is missing or has no `Core` folder in it:

   ```bash
   bt install UMM-UMM
   ```

   `bt init-repo` in the next step looks for that `UMM` folder.

5. Pick the repo your mods will go in. It can be a new one of your own, holding one mod or several like the collections above, or one you already have, cloned into the parent folder. If you want to change a mod or library someone else maintains, fork its repo on GitHub, push your changes to your fork and open a pull request from it. For a repo you already cloned from its owner, add your fork as a remote of that clone with `git remote add fork <your fork's URL>`.

   Then set up the repo for the build system:

   ```bash
   bt init-repo <parent>/<repo>
   ```

   It works on a new folder, a repo you already have or a fork, and creates the folder if it doesn't exist. It adds the shared build files under `Scripts/` and at the repo root, a `Makefile`, the `.gitignore` lines the build needs and `LocalBroforcePath.props`, which points the build at your r2modman profile's `UMM` folder. It never overwrites a file that's already there. It doesn't run `git init` or create a project, so run `git init` yourself in a new folder. To build into a profile other than Default, pass that profile's `UMM` folder with `--game-path`. If `bt`'s `repos_parent`, the folder it looks for your repos in, isn't set yet, it sets it to `<parent>`.

   When the repo doesn't have a license file, `bt init-repo` also adds a `LICENSE` with the GPL-3.0 text, and `bt create` does the same. Neither touches a repo that already has one, `bt` leaves the `LICENSE` out by itself in a repo with commits by anyone else, such as a fork, and `--no-license` on either command skips it. The permission at the end of [Broforce-Templates' `LICENSE`](https://github.com/Broforce-Modding/Broforce-Templates/blob/master/LICENSE) lets your repo use any license for the files `bt` adds to it, apart from the parts it leaves out. If you want a different license, pass `--no-license` (or replace the `LICENSE`) and add your own.

   Check a repo's license before you copy its code into your mod, since it sets the terms for using that code.

6. Check the setup from inside your repo before you build anything:

   ```bash
   bt doctor
   ```

   A new profile gets a warning that `UMM` has no `Mods` folder, which doesn't stop the build.

7. To make a mod, run these in your repo:

   ```bash
   bt create -t mod -n "<Name>" -a "<Author>" --no-thunderstore -y
   make <target>
   bt init-thunderstore "<Name>" -n "<Namespace>" -d "<Description>" -y
   bt package "<Name>" -y
   ```

   - `bt create` makes the `<Name>/` folder with the solution, the project and its `Main.cs`, and starts `Releases/<Name>/Changelog.md`. Add `-r` if your mod uses RocketLib, since `-y` leaves it out. It prints the build command for your OS when it's done.
   - `make <target>`, with the target from the build command `bt create` printed, builds the mod and installs it into the profile's `UMM/Mods/<Name>/`. On Windows, run the build command `bt create` printed instead. [The Build System](https://github.com/alexneargarder/BroforceMods/wiki/The-Build-System) covers the build's options. Start the game from r2modman with Start modded to try it.
   - Use your Thunderstore team name as `bt init-thunderstore`'s namespace, which can only have letters, digits and `_`.
   - `bt package` writes the zip you upload to Thunderstore into `Releases/<Name>/`. [Releasing on Thunderstore](https://github.com/alexneargarder/BroforceMods/wiki/Releasing-on-Thunderstore) covers the team you need and the upload. `bt package` warns that `website_url` is empty unless you gave `bt init-thunderstore` a URL with `-w`.

8. To make a bro, run step 7's commands with `-t bro`. `make` installs it into the profile's `UMM/BroMaker_Storage/<Name>/` instead. It builds against BroMakerLib 2.7.0 or later in the profile your repo builds into.

9. If you don't program, you can make a bro with no code. Run step 7's commands with `-t json-bro` and leave out `make`, since there's nothing to build. Before `bt package`, set up the bro in the `.json` file `bt create` names (the [Bro-Maker wiki](https://github.com/Broforce-Modding/Bro-Maker/wiki/Creating-a-Bro-Via-a-JSON-File) has the format), and replace the placeholder PNGs next to it with your own sprites. You can skip `bt init-repo` and `bt doctor` for a bro like this, but then make your repo's folder yourself and set `repos_parent` before `bt create`, with `bt config set repos_parent <parent>`.

## In-game testing

If you want an AI agent to read and edit the game's objects, take screenshots and run C# code in the running game, you can use the [unity-inspector-mcp](https://github.com/Broforce-Modding/unity-inspector-mcp) MCP server. The server works with the Unity Inspector Mod, which is a Unity Mod Manager mod. You can install the mod through r2modman the same way you installed Unity Mod Manager in step 4. If you're an agent or on a terminal-only setup, use this instead:

```bash
bt install AlexN-Unity_Inspector_Mod
```

To set up the server, follow its [README](https://github.com/Broforce-Modding/unity-inspector-mcp#readme).

## Debugging

Unity Mod Manager writes its own log and what each mod logs through its logger to `Log.txt` in your profile. Run `bt log` in your repo to print it:

```bash
bt log --tail 50
bt log --mod <Id> -f
```

`--tail N` only prints the last N lines, and `--mod <Id>` only prints what the mod with that `Id` in its `Info.json` logged, along with its stack traces. `-f` keeps printing new lines until you press Ctrl-C, even across game restarts. To read a different r2modman profile's log, add `--profile <name>`. When the game crashes, or `Log.txt` is missing or doesn't explain the problem, read Unity's player log, whose path `bt log` prints on stderr.

[Debugging and Logs](https://github.com/alexneargarder/BroforceMods/wiki/Debugging-and-Logs) on the BroforceMods wiki covers both logs and how to use RuntimeUnityEditor to inspect the game's objects while it's running.

## Reading the game's code

Broforce doesn't have a modding API, so you'll be reading the game's code to find what your mod needs to patch. [Viewing Broforce's Code](https://github.com/alexneargarder/BroforceMods/wiki/Viewing-Broforce's-Code) on the BroforceMods wiki covers decompiling your copy of the game, either with the Broforce-Source script, which generates a source tree you can open in VS Code, or with a decompiler like dnSpyEx or ILSpy.

## Setting up an agent

If your work is in one repo, start the agent inside that repo. If it spans several, start it in the parent folder that holds your clones side by side.

A session started in the parent folder doesn't load the repos' own `AGENTS.md` files at the start, so save this as `AGENTS.md` in the parent folder, keeping the lines for the repos you cloned:

```markdown
# Broforce modding repos

Before working in one of these repos, read its root `AGENTS.md`. Where the repo has `AGENTS.md` files in its folders, the root one's index names them.

- `Broforce-Templates/AGENTS.md`: mod and bro templates, the shared build files and the `bt` CLI
- `BroforceMods/AGENTS.md`: custom bros and mods, the Unity Inspector Mod, and the game DLLs in `libs/`
- `RocketLib/AGENTS.md`: RocketLib, the shared modding library
- `Bro-Maker/AGENTS.md`: BroMakerLib, the library for making custom bros
- `unity-mod-manager/AGENTS.md`: the Unity Mod Manager fork every mod loads through
- `unity-inspector-mcp/AGENTS.md`: MCP server for inspecting and controlling the game
- `Broforce-Source/AGENTS.md`: the script that decompiles the game into `Source/`, and the folder docs for the game's code
- `BroforceMods.wiki/`: the guides for setup, Unity Mod Manager, RocketLib's features, logs and debugging, multiplayer testing and releasing on Thunderstore, which the code can't show. Search its Markdown files. Its `AGENTS.md` only has the rules for editing the wiki
- `Bro-Maker.wiki/`: the guides for making custom bros with BroMakerLib. Search its Markdown files
```

If your own repo has an `AGENTS.md`, add a line for it too.

If you use Claude Code and have a `CLAUDE.md`, `CLAUDE.local.md` or `.claude/CLAUDE.md` in the parent folder or any folder above it, Claude Code reads that by default and skips every `AGENTS.md`. Your `~/.claude/CLAUDE.md` doesn't count. To load both, run `/config` and set **Project instructions** to `claude-md-and-agents-md`, or add this to `~/.claude/settings.json` (Claude Code ignores it in a project's settings files):

```json
{
  "pluginConfigs": {
    "cc-plugin-agents-md@builtin": {
      "options": { "instructionFiles": "claude-md-and-agents-md" }
    }
  }
}
```

Broforce-Templates, RocketLib and unity-inspector-mcp have agent skills in `.claude/skills/`, which Claude Code picks up when you work inside that repo:

- [Broforce-Templates](https://github.com/Broforce-Modding/Broforce-Templates/tree/master/.claude/skills) has four:
  - `harmony-patch-reference` is for writing and debugging Harmony patches in a Broforce mod.
  - `broforce-modding` is for what the game's code doesn't show about its runtime, Unity Mod Manager, the Unity engine, building and releasing, logs and crashes, multiplayer testing, and assets and sprites.
  - `pixel-art` is for drawing or changing a mod's pixel-art image in the game's style through a headless Claude run in Aseprite.
  - `thunderstore-release` is for releasing a mod on Thunderstore, from its icon and README to a preview of its page.
- `rocketlib-custom-menus`, `rocketlib-custom-triggers` and `rocketlib-networking` in [RocketLib](https://github.com/Broforce-Modding/RocketLib/tree/main/.claude/skills) cover in-game menus, level-editor trigger actions and multiplayer RPCs through the game's networking.
- `unity-inspector-test-scripts` in [unity-inspector-mcp](https://github.com/Broforce-Modding/unity-inspector-mcp/tree/master/.claude/skills) is for writing the JSON test scripts the server runs against the game.

To use them anywhere else, or with a different agent, install them with the `skills` CLI. It needs Node.js. Run this once for each repo:

```bash
npx skills add https://github.com/<owner>/<repo> -g --copy -y
```

To update everything you've installed:

```bash
npx skills update -g
```

A skill a repo adds later doesn't come in through `update`, so run `npx skills add` for that repo again.

## Community

If you get stuck, you can ask on the [Free Lives Discord](https://discord.gg/freelives).
