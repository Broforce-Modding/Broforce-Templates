# Build and Release

## r2modman profile folders

r2modman keeps Broforce profiles under:

- Windows: `%APPDATA%\r2modmanPlus-local\Broforce\profiles\<name>\`
- Native Linux r2modman: `~/.config/r2modmanPlus-local/Broforce/profiles/<name>/`, with `$XDG_CONFIG_HOME` replacing `~/.config` when set.
- Flatpak 3.2.16 and later: `~/.var/app/io.github.ebkr.r2modman/config/r2modmanPlus-local/Broforce/profiles/<name>/`; 3.2.12 to 3.2.15 used the app ID `com.github.ebkr.r2modman`.

A custom data folder replaces the whole `r2modmanPlus-local`. The profile is `Default` unless another is chosen, and mods live under its `UMM/`. `UMM/` appears once the UMM package is installed through r2modman, and `UMM/Mods` when r2modman installs a mod package (bro packages go to `UMM/BroMaker_Storage`, wardrobes to `UMM/DM_Wardrobes`), else at UMM's first modded start.

## Building under Mono

Under Mono, Roslyn's compiler-server client never sees a running server, so every build that compiles starts a new compiler server (VBCSCompiler), and some of those hang forever at exit with every thread-pool worker stuck in Mono's `ThreadPool.RequestWorkerThread`. Build with `UseSharedCompilation=false`, as a property or an environment variable.

## Building on Windows

- Run make from Git Bash: a Developer PowerShell has no `sh` on PATH, so native make falls back to `cmd.exe` and can't run a POSIX makefile.
- A Visual Studio Build Tools install puts no `msbuild` on PATH: add the 64-bit `MSBuild\Current\Bin\amd64` folder, which `vswhere -products *` finds.
- Git Bash resolves a bare `msbuild` to the `MSBuild\` folder beside `MSBuild.exe` and reports it not found: call it `msbuild.exe`.
- MSYS rewrites a leading-slash argument such as `/p:` into a path: use `-p:` and `-t:`.
- Native make silently cuts a recipe command at about 8,000 characters and exits 0.

## Thunderstore dependencies

r2modman installs a mod's Thunderstore dependencies at their latest version whatever the manifest pins, skips any dependency already in the profile at any version (per its `mods.yml`), and never downgrades or auto-updates; only a modpack install uses its exact pins, downgrades included. Thunderstore dependency strings are exact `Owner-Name-X.Y.Z`, with no ranges, and must name a version already published, else the upload fails with `No matching package found for reference`. Only a UMM `Requirements` minimum in `Info.json` (`"RocketLib-2.4.3"`) makes players update a library, so publish the library before the dependent mod.

## AI-use disclosure

- Thunderstore's Global Rules ask for an `AI Generated` category only where a community has one, and Broforce has no `AI Generated` category.
- Nexus Mods requires a mod that used generative AI for any file, asset or page text to declare it at upload with one tag for the whole mod: `AI-Generated Content` when AI made most of the mod's code or in-game assets, `AI Media` when it made only art or text outside the game, and `AI Assisted` for limited AI involvement in the mod itself, whose main mod page must also list the AI tools or models used and the AI output in the mod.
