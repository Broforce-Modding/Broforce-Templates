# Build files and `bt` packaging

The five canonical build files are `Scripts/BroforceModBuild.targets`, `Scripts/Makefile.common`, `Scripts/BroforceMods.DotSettings`, `Scripts/LocalBroforcePath.example.props` and the root `.editorconfig`. Synced repos (BroforceMods, Bro-Maker, RocketLib and others) carry copies at the same paths, except `LocalBroforcePath.example.props` at their root. Edit them only here in [Broforce-Templates](https://github.com/alexneargarder/Broforce-Templates): never edit a synced copy or make a repo-specific change to any of the five. Per-machine or per-repo configuration goes in `BroforceGlobal.props` or `LocalBroforcePath.props`.

## Changing the build files

1. Edit the canonical copy, preview with `Scripts/sync-targets.sh --dry-run`, then sync one repo with `--repo <name>` and build at least one mod and one bro project there.
2. Sync the rest and commit the copies in each synced repo; the script never commits. Sync a repo whose checkout is on another branch into a worktree cut from its default branch with `--repo-path`.

- The script refreshes only files a repo already has (a missing one is reported, never created), and refuses a checkout where a file it would overwrite has uncommitted changes, or a shared checkout off `origin/HEAD`'s branch. Re-syncing after another canonical edit needs `--force`, since the earlier sync's uncommitted copies count.
- Adding or moving one of the five changes `SYNC_PATHS` in `sync-targets.sh`, bt's `SHARED_BUILD_FILES` and `setup.py`'s `EXTRA_FILES` together.

## BroforceModBuild.targets

- The targets find `BroforceGlobal.props`, then `LocalBroforcePath.props` (which overrides it), by walking up from their own location, so a worktree builds like the main checkout. `LocalBroforcePath.props` must not import `BroforceGlobal.props` (MSB4011 on every build).
- Use forward slashes in property paths.
- With `CLAUDECODE` set, the close and launch targets never run, whatever the props or `/p:` say: the check is in each target's condition. A Windows `MSBuild.exe` started from WSL sees `CLAUDECODE` only when `WSLENV` forwards it.
- `_ModContent/Info.json` makes a mod, installed to `<root>/Mods/<InstallFolderName>/`; `_ModContent/*.mod.json` a bro, installed to `<root>/BroMaker_Storage/<InstallFolderName>/`.
- The built DLL is copied into `_ModContent` even under `SkipInstall=true`, so `bt package` packages it. The old DLL there is deleted first, so a hard-linked install keeps its old inode. Linux always copies `_ModContent` into the install, so editing it in place never reaches an install.
- Mods compile against the RocketLib and BroMakerLib the game loads from `$(BroforcePath)/Mods/`, i.e. the library build installed last; a library built with `INSTALL=no` leaves that copy stale.
- The build takes a lock, `obj/.build-owner`; a marker naming another live process from the last 10 minutes fails the build with `BRO0013`, an older or dead one is taken over.
- MSBuild runs a target's `BeforeTargets`/`AfterTargets` hooks even when its condition skips it, so the close and launch targets check `SkipInstall` themselves. `AfterTargets` hooks run in declaration order (the Linux kill is declared above the launch). A failed `InstallToGame` runs none of its `AfterTargets`.
- Pass paths to Linux shell commands through environment variables. `Exec` rewrites every backslash in a command to a forward slash. A Windows command calls `find` as `%SystemRoot%\System32\find.exe`: Git Bash puts GNU `find` first on PATH.

### Install

- Linux copies into `<root>/.install-staging/` and renames into place under `<root>/.install.lock`. Into `BroforcePath`, the previous copy moves to `$(BroforceInstallBackupRoot)/<key>/<folder>/` (default root `~/.local/share/broforce-install-backup`, one generation), where `<key>/.root` names the install root. To revert, take the lock, `rm -rf` the installed folder, then `mv` the backup back; a bare `mv` nests it inside.
- Files the game wrote into the installed copy carry over to the new one (`*.cache` excepted); `.install-manifest` lists the build's files. A build whose files match the install reinstalls nothing, so `.build-stamp.json`'s `buildId` changes only when the installed bytes do.
- Windows copies straight into the install folder, with no staging or backup, deleting the files the previous `.install-manifest` lists that the new build lacks.
- An earlier install of the same mod under another folder name (same UMM `Id`, or same `.mod.json` name) is removed when it has `.build-stamp.json` or `.install-manifest`, else left and named in `BRO0014`.
- A test project importing these targets still finds any `BroforceGlobal.props` above it: pin `BroforcePath`, `BroforceInstallBackupRoot` and `CloseBroforceOnBuild=false` as `/p:` globals, since the close step kills every running Broforce whatever the install root.

## Makefile.common

- A `.sln` as `SOLUTION`, auto-discover and explicit-list builds build with launching off, then launch once through `msbuild <first project> -t:LaunchOnly`; a single `.csproj` as `SOLUTION` closes and launches from its own build.
- Every msbuild in the multi-project loops runs with `</dev/null`: the loop reads its project list from a pipe that msbuild would drain.
- Pass MSBuild switches in dash form (`-p:`, `-t:`): MSYS rewrites a leading-slash argument to a native program as a path. Recipes need a POSIX shell (Git Bash or MSYS2 on Windows). Windows-native make collapses `\\` in recipes, so write a literal backslash in `sed` as `[\]`.
- `LOCAL_HELP`, like `EXTRA_HELP`, is a `define … endef` of `@echo` lines.
- A machine-local `BroforceGlobal.mk` beside `BroforceGlobal.props` is included after `LAUNCH_FLAGS`, `INSTALL_FLAGS`, `LAUNCH_ARGS_FLAGS`, `_BUILD_ONLY_FLAGS`, `_NO_LAUNCH_FLAGS` and `_POST_FLAGS` are computed and before `_DO_POST_BUILD` is read; it may set those and `_INSTALL_VALUES`, `_BUILTIN_TARGETS`, `_FORCE_POST_BUILD`, `LOCAL_HELP`. Keep their names and that order. A `BroforceGlobal.targets` there is imported just before `</Project>`.
- bt's `_MAKEFILE_COMMON_TARGETS` (project names `bt create` refuses) mirrors `_BUILTIN_TARGETS`; change both together.

### Cleanup

`make cleanup` and `make cleanup-changed` run ReSharper's `jb cleanupcode` with the `BroforceMods` profile.

- `jb` on a bare `.csproj` only reformats, so each project needs a `.sln` in its directory or its parent that lists it.
- Each solution is compiled first, and a failed compile stops the target: an unresolved reference makes optimize-usings delete live `using` lines.
- `cleanup-changed` keeps only `jb`'s hunks touching or bordering a changed line (plus the `using` and bracket-partner hunks they need), then recompiles and restores the files if that fails.
- `jb` skips generated code only by `CLEANUP_EXCLUDE` (set in the repo's `Makefile`) or a first line `// <auto-generated/>`, not the editorconfig `generated_code` key.

## Formatting configuration

- The root `.editorconfig` holds the C# style (spaces inside parentheses: `Foo( x )`). A synced repo keeping its own style adds a second `.editorconfig` without `root = true` in its project directory.
- The `BroforceMods` profile never converts a field to a property, makes a field `readonly` or drops a setter: each breaks reflection, Traverse or Harmony access by name, and `readonly` also stops Unity serializing the field.
- The `var` cleanup step is the profile's `ArrangeVarStyle` attribute; jb ignores the older `<CSUseVar>` element.
- `.editorconfig` wins over a `<Solution>.sln.DotSettings`; the `--settings` file `make cleanup*` passes wins over `.editorconfig`.
- Rider doesn't load `BroforceMods.DotSettings`: its cleanup uses Rider's global copy of the profile, kept matching by hand.

## bt packaging

- `setup.py`'s `build_py` copies the four template folders and the five build files into `src/broforce_tools/templates/`. A non-Python file ships only when `[tool.setuptools.package-data]` names it; dotfiles such as `templates/.editorconfig` need naming explicitly.
- The flake's `bt` sets `BROFORCE_TEMPLATES_DIR` to that bundle, so an installed `bt` never reads the live checkout. `nix develop` in `Scripts/` gives a `bt` running the live source; after `nix build .`, delete the `result` link.
- Project and repo names in the completions come from the hidden `bt __complete <mode>`.

## bt tests

- Run `pytest Scripts/tests/` inside `nix develop`; the compat-runner tests skip without mono and a C# compiler.
- Never run `bt` against real project files while developing; point it at the fixtures:
  ```bash
  cd Scripts
  export BROFORCE_CONFIG_DIR=$(pwd)/test-fixtures
  export BROFORCE_REPOS_PARENT=$(pwd)/test-fixtures/repos
  export BROFORCE_CACHE_DIR=$(mktemp -d)
  ```
