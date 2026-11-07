# Broforce Templates

Templates and tools for creating Broforce mods and custom bros.

## Setup

Create a props file to configure paths for the build system. `bt init-repo` writes one for you, or you can make it by hand with one of the options below.

### Option 1: LocalBroforcePath.props (per-repo)
Copy `Scripts/LocalBroforcePath.example.props` to your repo's root directory as `LocalBroforcePath.props` and set `BroforcePath` to your r2modman profile's `UMM` folder (or the game folder if you don't use r2modman). For the Default profile that's:

```
# Windows
C:/Users/<you>/AppData/Roaming/r2modmanPlus-local/Broforce/profiles/Default/UMM
# Linux
$(HOME)/.config/r2modmanPlus-local/Broforce/profiles/Default/UMM
```

The other settings are in the example file, commented out with their defaults. Don't import `BroforceGlobal.props` from this file, the targets file already does and a second import warns MSB4011 on every build.

### Option 2: BroforceGlobal.props (shared across repos)
Create this file in your repos parent directory with the same settings, starting from `Scripts/BroforceGlobal.example.props`. A repo's `LocalBroforcePath.props` overrides it.

### Extending the build on one machine
You can add two more files next to `BroforceGlobal.props`, and every repo below that folder picks them up. `BroforceGlobal.targets` is imported at the very end of `BroforceModBuild.targets`, so it can override properties and redefine targets. `BroforceGlobal.mk` is included by `Makefile.common` once it has worked out its flags, so it can add to those and define extra make targets.

## broforce-tools

Tool for setting up repos, creating projects, setting up Thunderstore metadata, packaging mods and installing Thunderstore packages.

### Installation

**Windows/Other (pipx):**
```bash
pipx install path/to/Broforce-Templates/Scripts
pipx ensurepath
```
Requires Python 3.9+. `pipx ensurepath` puts pipx's bin folder on your PATH, open a new shell afterwards. The templates directory is auto-detected from `repos_parent` config or `BROFORCE_TEMPLATES_DIR` env var.

**NixOS:**
```nix
# In flake.nix inputs
broforce-tools.url = "github:alexneargarder/Broforce-Templates?dir=Scripts";

# In your nixosSystem modules
broforce-tools.nixosModules.default

# Enable in configuration
programs.broforce-tools.enable = true;
```

Both methods install `bt` and `broforce-tools` commands globally.

### Updating

**pipx:**
```bash
pipx install --force path/to/Broforce-Templates/Scripts
```

**NixOS:** Rebuild after updating flake inputs.

### Running the Tool

```bash
bt
```

Running without arguments opens interactive mode with a menu.

### Configuration

Run the setup wizard for first-time configuration:
```bash
bt config init
```

Or set values individually:
```bash
bt config set repos_parent D:/GitHub
bt config add-repo BroforceMods
bt config add-repo ~/other/MyMods
bt config set defaults.namespace YourName
```

Config file location:
- **Windows:** `%APPDATA%\broforce-tools\config.json`
- **Linux/NixOS:** `~/.config/broforce-tools/config.json`

Config commands:
```bash
bt config show          # Print config path and contents
bt config path          # Print just the config file path
bt config edit          # Open config in $EDITOR
bt config set <key> <value>  # Set a value (empty string to clear)
bt config add-repo [name|path]    # Add a repo (auto-detects from cwd)
bt config remove-repo <name|path> # Remove a repo
bt config init          # Interactive setup wizard
```

Available config keys:
- `repos_parent` - Parent directory containing all repos
- `release_dir` - Central directory to copy release zips after packaging
- `templates_dir` - Path to Broforce-Templates repo (override for non-standard layouts)
- `defaults.namespace` - Pre-filled namespace for init-thunderstore
- `defaults.website_url` - Pre-filled URL for init-thunderstore

Without `repos_parent`, bt uses the folder that holds your Broforce-Templates checkout, and errors when its templates come from an install instead.

`bt config add-repo` stores a repo directly under `repos_parent` by name and any other repo by its absolute path.

Additional config file keys (edit manually or via NixOS module):
- `repos` - Repositories to search for projects
- `ignore` - Per-repo lists of project names to hide from selection menus

### init-repo

Sets up a new or existing repo for the build system. It writes the shared build files, a `Makefile`, `.gitignore` and `LocalBroforcePath.props`, and adds the repo to bt's config. It never overwrites a file.

```bash
bt init-repo
bt init-repo ../MyMods --game-path "C:/Users/<you>/AppData/Roaming/r2modmanPlus-local/Broforce/profiles/Default/UMM"
```

- `--game-path PATH` - The game's `UMM` folder, used as `BroforcePath`. Defaults to r2modman's Default profile, otherwise it asks

Then run `bt doctor` in the repo.

### create

Create a new mod, bro, wardrobe or JSON bro project from templates.

```bash
# Interactive
bt create

# Command line
bt create -t mod -n "My Mod" -a "YourName"
bt create -t bro -n "My Bro" -a "YourName" -o "BroforceMods"
bt create -t json-bro -n "My Bro" -a "YourName"
```

Options:
- `-t, --type` - Project type: `mod`, `bro`, `wardrobe` or `json-bro`
- `-n, --name` - Project name
- `-a, --author` - Author name
- `-o, --output-repo` - Target repository, a name under `repos_parent` or a path (defaults to current)
- `-r, --with-rocketlib` - Add a RocketLib reference to a mod or bro
- `--no-thunderstore` - Don't offer to set up Thunderstore metadata
- `-y, --non-interactive` - Don't prompt. Missing values come from the configured defaults or fail the command
- `--game-path PATH` - `BroforcePath` for a repo new to the build system. Defaults to r2modman's Default profile, if it exists

Creates source files and a Changelog.md in `Releases/<Name>/` (or `Release/<Name>/` when the repo only has a `Release` folder), then prints the steps to build and test it. A mod or bro created in a repo without `Scripts/BroforceModBuild.targets` also gets the files `bt init-repo` writes, each only if missing.

A JSON bro has no code and nothing to build. You define it in `<Name>.json` (the format is on [this Bro-Maker wiki page](https://github.com/Gorzontrok/Bro-Maker/wiki/Creating-a-Bro-Via-a-JSON-File)) and replace its placeholder sprites.

### doctor

Checks that the current repo is set up to build and prints the fix for each problem it finds. It doesn't change anything, and exits 1 if a check fails.

```bash
bt doctor
```

It reads the props files but not `BroforceGlobal.targets`, so it won't see paths you set there.

### update-build-files

Updates the current repo's shared build files from bt's copy, which is your Broforce-Templates checkout under `repos_parent` if you have one and otherwise the templates installed with bt.

```bash
bt update-build-files --dry-run
bt update-build-files
```

- `--dry-run` - Print the diffs and write nothing
- `--overwrite` - Also replace a file at the same revision whose content differs
- `--force` - Write even when a file has uncommitted changes

Without `--overwrite`, a file only gets replaced when bt's copy has a higher `Revision:` number.

### init-thunderstore

Set up Thunderstore metadata for an existing project.

```bash
# Interactive (select from available projects)
bt init-thunderstore

# Specify project
bt init-thunderstore "Project Name"
```

Creates in the project's release folder:
- `manifest.json` - Package metadata with auto-detected dependencies
- `README.md` - Template readme
- `icon.png` - Placeholder icon (replace before publishing)
- `Changelog.md` - If not already present

New metadata goes in the project's own `Releases/<Name>/` folder (`Release/<Name>/` when the repo only has `Release`). An existing flat `Release/manifest.json` is still read, for the one project in the repo that has no folder of its own.

`init-thunderstore` refuses a project that already has a `manifest.json`. The namespace (`-n`) and package name (`-p`) may only contain letters, digits and `_`.

Dependencies are detected by scanning the project's .csproj for RocketLib/BroMakerLib references.

### package

Create a Thunderstore-ready ZIP package.

```bash
# Interactive (select from projects with metadata)
bt package

# Specify project
bt package "Project Name"

# Override version
bt package "Project Name" --version 2.0.0
```

The package version is the highest of the changelog's top header (`## v1.0.0` or `## v1.0.0 (unreleased)`), `version_number` in manifest.json, and `Version` in Info.json/.mod.json. The other two files are then synced to it. If the changelog is lower you get asked before packaging, and with `-y` it's an error unless you pass `--allow-outdated-changelog`. `--version` must be `Major.Minor.Patch`.

Nothing is written, and the command fails, if icon.png isn't a 256x256 PNG, if manifest.json breaks Thunderstore's rules (package name, a description over 250 characters, a dependency that isn't `Namespace-Name-x.y.z`), if a bro's `BroMakerVersion` is higher than the BroMaker version it depends on, or if a wardrobe's `Wearer` is empty.

By default, the `(unreleased)` tag is removed from the source Changelog.md when packaging. Use `--keep-unreleased` to preserve it for test packages.

Output: `{Namespace}-{PackageName}-{Version}.zip` in the project's release folder.

`--check` runs the same checks without packaging. It writes nothing and exits 1 if a check fails.

```bash
bt package "Project Name" --check
bt package --check --all-repos
```

### unreleased

List projects with unreleased changelog entries and optionally package them.

```bash
bt unreleased              # Current repo only
bt unreleased --all-repos  # All configured repos
```

`--all-repos` works the same way on `init-thunderstore`, `package`, `list` and the `changelog` commands.

### changelog

Manage project changelogs.

```bash
# Add entry (interactive project selection)
bt changelog add "Fixed spawn bug"

# Add entry to specific project
bt changelog add "Project Name" "Fixed spawn bug"

# Show latest entries
bt changelog show
bt changelog show "Project Name"

# Open in editor
bt changelog edit "Project Name"
```

### deps

Show dependency versions (cached from Thunderstore API).

```bash
bt deps              # Show cached versions
bt deps --refresh    # Force re-fetch from API
```

### list

Lists every project in the current repo, with or without Thunderstore metadata, one line each with its type, paths and versions.

```bash
bt list
bt list --all-repos
```

### search

Lists the Broforce packages on Thunderstore with their latest version, description and dependencies. Give it some text to only show packages whose name or description contains it.

```bash
bt search
bt search rocketlib
```

### install

Installs a Thunderstore package and its dependencies into an r2modman profile the way r2modman does, so r2modman can update or uninstall it later. If r2modman is open, the package shows up once you switch profiles.

```bash
bt install RocketLib-RocketLib
bt install BroMaker-BroMaker --profile Testing
```

- `--version VERSION` - Version to install, the latest by default
- `--profile NAME` - Install into this profile. Defaults to the one `BroforcePath` points to, or `Default`

### log

Prints Unity Mod Manager's `Log.txt` for the game at `BroforcePath`. It also prints where Unity's player log is, on stderr.

```bash
bt log --tail 50
bt log --mod RocketLib -f
```

- `--tail N` - Only the last N lines
- `--mod ID` - Only the lines the mod with this UMM `Id` logged, with their stack traces
- `-f, --follow` - Keep printing new lines until Ctrl-C, across game restarts
- `--profile NAME` - Read this r2modman profile's log instead

### compat-check

Shows which published mods a fresh build of your library would break. It scans the published mods' DLLs for references into the library that your build no longer has, then repeats the scan against the published library, so the report separates mods this build breaks from mods that were already broken.

```bash
bt compat-check RocketLib
bt compat-check BroMakerLib --with path/to/RocketLib.dll
```

- `--corpus DIR` - Scan the mods in this directory (r2modman's cache layout) instead of downloading them from Thunderstore. Can be repeated.
- `--with PATH` - Use this `RocketLib.dll`, `BroMakerLib.dll` or `dnlib.dll` instead of the published one. Can be repeated.
- `--libs DIR` - Directory of game assemblies, `BroforceMods/libs` by default.

It exits 1 when something new breaks. On Linux it needs `mono` and either `mcs` or `csc`.

To run it with `make` in a repo that builds one solution, set `COMPAT_PROJECT := RocketLib` in the repo's Makefile before the include, then run `make compat-check`. It builds without installing or launching anything, then runs `bt`. `CORPUS=`, `WITH=` and `LIBS=` pass through, and `CORPUS` and `WITH` take comma-separated paths.

### Global Flags

- `--clear-cache` - Clear the dependency version cache
- `--version` - Show tool version

### Scripts and agents

A command that would prompt needs a terminal. Without one (stdin is a pipe or a file), it exits 1 and names the flag or argument that answers the prompt, so pass the project name, `-y`, or the flags it names. `bt changelog edit` and `bt config edit` don't open an editor then, so use `bt changelog add` and `bt config set` instead. Colors are off when stdout isn't a terminal or `NO_COLOR` is set.

`--json` on `list`, `search`, `doctor`, `deps`, `unreleased` and `package` prints one JSON document on stdout, with everything else on stderr, and never prompts.

## Building Projects

The build targets file (`BroforceModBuild.targets`) automatically:
- Detects project type (mod or bro) from metadata files
- Copies DLL to `_ModContent` folder
- Installs to game directory on build
- Optionally closes/launches Broforce

Build in Visual Studio or with MSBuild. On Windows, MSBuild run outside Visual Studio and `make` needs `-restore`, as in `msbuild -restore "<csproj>"`, or the build fails with MSB3644 and MSB3645. On Windows with only the .NET SDK installed, use `dotnet build "<csproj>"`, or `make <target> MSBUILD="dotnet msbuild -restore"`.

### Project Structure

```
<repo>/
├── ProjectName/
│   ├── ProjectName/
│   │   ├── _ModContent/     # Metadata folder (name auto-detected)
│   │   │   ├── Info.json    # Mod metadata (mods)
│   │   │   └── *.mod.json   # Bro metadata (bros)
│   │   └── ProjectName.csproj
│   └── ProjectName.sln
└── Releases/                # Or Release/
    └── ProjectName/
        ├── manifest.json
        ├── README.md
        ├── icon.png
        └── Changelog.md
```

The metadata folder can be named anything (`_ModContent`, `_Mod`, etc.) - the tool finds it by looking for `Info.json` or `*.mod.json`.

## Optional Setup

### Tab Completion

After installation, enable shell completion:

```bash
# PowerShell
bt --install-completion powershell

# Bash
bt --install-completion bash

# Zsh
bt --install-completion zsh

# Fish
bt --install-completion fish
```

Restart your shell after installing completion.
