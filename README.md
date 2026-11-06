# Broforce Templates

Templates and tools for creating Broforce mods and custom bros.

## Setup

Create a props file to configure paths for the build system.

### Option 1: LocalBroforcePath.props (per-repo)
Copy `Scripts/LocalBroforcePath.example.props` to your repo's root directory as `LocalBroforcePath.props` and edit it:
```xml
<?xml version="1.0" encoding="utf-8"?>
<Project xmlns="http://schemas.microsoft.com/developer/msbuild/2003">

  <!--
    Copy this file to LocalBroforcePath.props in your repo root and configure for your system.
    This file is git-ignored and contains your personal build settings.

    Import chain: BroforceModBuild.targets imports BroforceGlobal.props from the repos
    parent directory first, then LocalBroforcePath.props from the repo root. Settings here
    override the global ones. Do not import BroforceGlobal.props from this file - the
    targets file already does it, and a second import warns MSB4011 on every build.
  -->

  <PropertyGroup>

    <!-- REQUIRED: Broforce installation directory - UPDATE THIS PATH -->
    <!-- For Thunderstore/r2modman installs on Windows, replace YourName with your Windows username: -->
    <BroforcePath>C:/Users/YourName/AppData/Roaming/r2modmanPlus-local/Broforce/profiles/Default/UMM</BroforcePath>

    <!-- For Thunderstore/r2modman installs on Linux: -->
    <!-- <BroforcePath>$(HOME)/.config/r2modmanPlus-local/Broforce/profiles/Default/UMM</BroforcePath> -->

    <!-- For UMM installs without r2modman: -->
    <!-- <BroforcePath>C:/Program Files (x86)/Steam/steamapps/common/Broforce</BroforcePath> -->

    <!-- LibPath (uncomment to override - default points to BroforceMods/libs) -->
    <!-- <LibPath>$(MSBuildThisFileDirectory)../BroforceMods/libs</LibPath> -->

    <!-- BroMakerLibPath and RocketLibPath (uncomment only to override - by default the build looks
         under BroforcePath/Mods for both the source-built and the Thunderstore layout) -->
    <!-- <BroMakerLibPath>$(BroforcePath)/Mods/BroMaker-BroMaker/BroMakerLib/BroMakerLib.dll</BroMakerLibPath> -->
    <!-- <RocketLibPath>$(BroforcePath)/Mods/RocketLib-RocketLib/RocketLib/RocketLib.dll</RocketLibPath> -->
    <!-- If building from source repos: -->
    <!-- <BroMakerLibPath>$(MSBuildThisFileDirectory)../Bro-Maker/BroMakerLib/_ModContent/BroMakerLib.dll</BroMakerLibPath> -->
    <!-- <RocketLibPath>$(MSBuildThisFileDirectory)../RocketLib/RocketLib/_ModContent/RocketLib.dll</RocketLibPath> -->

    <!-- Build Options (uncomment to override - values shown are defaults) -->
    <!-- <CloseBroforceOnBuild>true</CloseBroforceOnBuild> -->
    <!-- <LaunchBroforceOnBuild>false</LaunchBroforceOnBuild> -->
    <!-- <UseHardLinksForInstall>false</UseHardLinksForInstall> (Windows only) -->
    <!-- <VerboseBuildOutput>false</VerboseBuildOutput> -->

  </PropertyGroup>
</Project>
```

### Option 2: BroforceGlobal.props (shared across repos)
Create this file in your repos parent directory with the same structure.

See `Scripts/LocalBroforcePath.example.props` and `Scripts/BroforceGlobal.example.props` for templates.

### Extending the build on one machine
You can add two more files next to `BroforceGlobal.props`, and every repo below that folder picks them up. `BroforceGlobal.targets` is imported at the very end of `BroforceModBuild.targets`, so it can override properties and redefine targets. `BroforceGlobal.mk` is included by `Makefile.common` once it has worked out its flags, so it can add to those and define extra make targets.

## broforce-tools

Tool for creating projects, setting up Thunderstore metadata, and packaging mods.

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

### create

Create a new mod or bro project from templates.

```bash
# Interactive
bt create

# Command line
bt create -t mod -n "My Mod" -a "YourName"
bt create -t bro -n "My Bro" -a "YourName" -o "BroforceMods"
```

Options:
- `-t, --type` - Project type: `mod`, `bro`, or `wardrobe`
- `-n, --name` - Project name
- `-a, --author` - Author name
- `-o, --output-repo` - Target repository, a name under `repos_parent` or a path (defaults to current)
- `-r, --with-rocketlib` - Add a RocketLib reference to a mod
- `--no-thunderstore` - Don't offer to set up Thunderstore metadata
- `-y, --non-interactive` - Don't prompt. Missing values come from the configured defaults or fail the command

Creates source files and a Changelog.md in `Releases/<Name>/` (or `Release/<Name>/` when the repo only has a `Release` folder), then prints the steps to build and test it. A repo without `Scripts/BroforceModBuild.targets` also gets the shared build files (`Scripts/BroforceModBuild.targets`, `Scripts/Makefile.common`, `Scripts/BroforceMods.DotSettings`, `LocalBroforcePath.example.props`, `.editorconfig`) and a `Makefile`, each only if missing.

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

### unreleased

List projects with unreleased changelog entries and optionally package them.

```bash
bt unreleased              # Current repo only
bt unreleased --all-repos  # All configured repos
```

`--all-repos` works the same way on `init-thunderstore`, `package` and the `changelog` commands.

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

## Building Projects

The build targets file (`BroforceModBuild.targets`) automatically:
- Detects project type (mod or bro) from metadata files
- Copies DLL to `_ModContent` folder
- Installs to game directory on build
- Optionally closes/launches Broforce

Build in Visual Studio or with MSBuild.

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
