# Build files and `bt` packaging

The five canonical build files are `Scripts/BroforceModBuild.targets`, `Scripts/Makefile.common`, `Scripts/BroforceMods.DotSettings`, `Scripts/LocalBroforcePath.example.props` and the root `.editorconfig`. Synced repos (BroforceMods, Bro-Maker, RocketLib and others) carry copies at the same paths, except `LocalBroforcePath.example.props` at their root. Edit them only here in [Broforce-Templates](https://github.com/alexneargarder/Broforce-Templates); they reach the repos in `sync.py`'s `SYNCED_REPOS` through `python3 Scripts/src/broforce_tools/sync.py`, and any other repo through `bt update-build-files`. Never edit a synced copy or make a repo-specific change to any of the five. Per-machine or per-repo configuration goes in `BroforceGlobal.props` or `LocalBroforcePath.props`.

## Changing the build files

1. Raise the edited file's `Revision:` comment.
2. Edit the canonical copy, preview with `python3 Scripts/src/broforce_tools/sync.py --dry-run`, then sync one repo with `--repo <name>` and build at least one mod and one bro project there.
3. Sync the rest and commit the copies in each synced repo; neither sync command commits. Sync a repo whose checkout is on another branch into a worktree cut from its default branch with `--repo-path`.

- `src/broforce_tools/sync.py` runs with plain `python3`, so it imports only the standard library and no package-relative module. It holds `SYNCED_FILES` and `SYNCED_REPOS` (where a new synced repo is added); running it and `bt update-build-files` both copy through its `sync_tree()`.
- A file is refreshed only where the target already has a copy: a missing one is reported `missing`, never created, and a synced repo not checked out is reported `absent`.
- A copy without a `Revision:` comment is revision 0. A lower-revision copy is written, a higher one is reported `newer` and left, and one at the same revision with other content is reported `edited` and left unless `--overwrite`.
- `--check` exits 1 for a lower-revision or `edited` copy, not a `newer` one. `--dry-run` prints each differing file's diff; `--check` doesn't.
- The script refuses a checkout, writing nothing, where a file the run would write has uncommitted changes, or a shared checkout (no `--repo-path`) off `origin/HEAD`'s branch; a real run then exits 1, `--dry-run` and `--check` print `would refuse`. The uncommitted-edit check is skipped outside a git work tree or without `git` on PATH. Re-syncing after another canonical edit needs `--force`, since the earlier sync's uncommitted copies count.
- A synced repo's other worktrees are never written; those holding a copy that needs a sync are listed, without affecting `--check`.
- `bt update-build-files` syncs the current repo, which needs `Scripts/BroforceModBuild.targets`, taking each file from `<repos_parent>/Broforce-Templates` when that checkout has it, else from bt's bundled templates. It has `--dry-run`, `--overwrite` and `--force`, refuses only uncommitted edits (never a branch) and lists no other worktrees. A `newer` copy's line names the fix: updating the Broforce-Templates checkout when the source came from it, else reinstalling bt.
- Adding or moving one of the five changes `sync.py`'s `SYNCED_FILES`, which bt, `setup.py` and `sync.py`'s own command line all read, and the targets' `sourceHash` `awk` filter, which names the five paths itself.

## BroforceModBuild.targets

- The targets find `BroforceGlobal.props`, then `LocalBroforcePath.props` (which overrides it), by walking up from their own location, so a worktree builds like the main checkout. `LocalBroforcePath.props` must not import `BroforceGlobal.props` (MSB4011 on every build).
- Use forward slashes in property paths.
- `BRO0001`, `BRO0002`, `BRO0003` and `BRO0020` end with ` Setup guide: $(_BroforceSetupGuide)`, the onboarding guide's URL, held only in that property; `Makefile.common` holds it in `_SETUP_GUIDE` for its msbuild check. No build message assumes `bt` is installed.
- `BRO0020` warns, before compiling a build that installs into `BroforcePath` (`InstallTarget` `default`, not `SkipInstall`), when `BroforcePath` is the targets' default, set by no props file, `/p:` or the environment, naming the Steam default it installs into and, when a props file was found, the nearest one (`LocalBroforcePath.props` before `BroforceGlobal.props`) as the place to set it; when a set `BroforcePath` doesn't exist, which the install then creates; and when it is an r2modman profile's `UMM` folder (`.../profiles/<name>/UMM`) without `Core/UnityModManager.dll`. Both existence checks are evaluated before any target runs.
- On Windows with only the .NET SDK, `dotnet build "<csproj>"` builds a project. Visual Studio's MSBuild outside make needs `msbuild -restore "<csproj>"`, or the net35 reference assemblies stay unresolved (MSB3644/MSB3645).
- A `LibPath` equal to the `LIBPATH` environment variable (a Developer PowerShell for VS sets it) is cleared before the default applies, so it never counts as user-set.
- After the default applies, `LibPath` ends in a separator, so a reference may be written `$(LibPath)X.dll` or `$(LibPath)\X.dll`. A `-p:LibPath=` global keeps its own value.
- `CopyXmlDocToModContent` (default `false`) ships a library's XML doc: with `DocumentationFile` unset the targets set it to `$(OutputPath)$(AssemblyName).xml`, add `1591` to `NoWarn` and set `_DocumentationFileProduced`, which Microsoft.Common computes before the import, so `Clean` removes the XML.
- On Linux the targets point `FrameworkPathOverride` at mono's `2.0-api`; on every OS they add the `Microsoft.NETFramework.ReferenceAssemblies.net35` package reference.
- With `CLAUDECODE` set, the close and launch targets never run, whatever the props or `/p:` say: the check is in each target's condition. A Windows `MSBuild.exe` started from WSL sees `CLAUDECODE` only when `WSLENV` forwards it.
- `_ModContent/Info.json` makes a mod, installed to `<root>/Mods/<InstallFolderName>/`; `_ModContent/*.mod.json` a bro, installed to `<root>/BroMaker_Storage/<InstallFolderName>/`.
- The built DLL is copied into `_ModContent` even under `SkipInstall=true`, so `bt package` packages it. The old DLL there is deleted first, so a hard-linked install keeps its old inode. Linux always copies `_ModContent` into the install, so editing it in place never reaches an install.
- Mods compile against the RocketLib and BroMakerLib the game loads from `$(BroforcePath)/Mods/`, i.e. the library build installed last; a library built with `INSTALL=no` leaves that copy stale.
- The build takes a lock, `obj/.build-owner`; a marker naming another live process from the last 10 minutes fails the build with `BRO0013`, an older or dead one is taken over. Clean and Build each take the lock through their own target (`_AcquireProjectCleanLock`, `_AcquireProjectBuildLock`): MSBuild runs a target once per build, so one shared target would leave the build half of `Rebuild` unlocked.
- A project imports `BroforceModBuild.targets` after `Microsoft.CSharp.targets`, as its last import: an earlier import has its `BuildDependsOn`/`CleanDependsOn` additions (the build lock) overwritten without a warning.
- MSBuild runs a target's `BeforeTargets`/`AfterTargets` hooks even when its condition skips it, so the close and launch targets check `SkipInstall` themselves. `AfterTargets` hooks run in declaration order (the Linux kill is declared above the launch). A failed `InstallToGame` runs none of its `AfterTargets`.
- Pass paths to Linux shell commands through environment variables. `Exec` rewrites every backslash in a command to a forward slash. A Windows command calls `find` as `%SystemRoot%\System32\find.exe`: Git Bash puts GNU `find` first on PATH.

### Install

- Linux copies into `<root>/.install-staging/` and renames into place under `<root>/.install.lock`, replacing the previous copy. An install into `BroforcePath` writes `.build-stamp.replaced.json`: the replaced copy's stamp, `{}` when it had none, or `null` when nothing was replaced. A build whose stamp names the same `session` as the installed copy's keeps the existing file.
- `.build-stamp.json` names the build's `repo`, `branch` and `commit` and whether the checkout was `dirty`, all `null` outside a git checkout. Its `patchId` (`git patch-id --stable` of the commit's diff against its first parent, `null` for an empty diff) and `sourceHash` (a hash of the commit's `ls-tree` without the synced build files) are computed by the targets and by `stamp.py`: change both together, and the targets' `awk` filter with `SYNCED_FILES`' consumer paths.
- `bt stamp resolve <stamp>` prints the commit a stamp's build came from: its `commit` while the repo has it, else a commit on a branch with the same `patchId` and `sourceHash`. `bt stamp remap <path>...` rewrites stamps to that commit and adds the two fields where missing.
- Files the game wrote into the installed copy carry over to the new one (`*.cache` excepted); `.install-manifest` lists the build's files. A build whose files match the install reinstalls nothing, so `.build-stamp.json`'s `buildId` changes only when the installed bytes do.
- Windows copies straight into the install folder, with no staging, deleting the files the previous `.install-manifest` lists that the new build lacks.
- An earlier install of the same mod under another folder name (same UMM `Id`, or same `.mod.json` name) is removed when it has `.build-stamp.json` or `.install-manifest`, else left and named in `BRO0014`.
- A test project importing these targets still finds any `BroforceGlobal.props` above it: pin `BroforcePath` and `CloseBroforceOnBuild=false` as `/p:` globals, since the close step kills every running Broforce whatever the install root.

### Launch

- `LaunchBroforceOnBuild=true` launches through Steam after the install, passing `LaunchArgs`. A `BroforcePath` whose parent holds `mods.yml` is an r2modman profile's `UMM` folder and launches as r2modman's "Start modded" does: it copies the profile's files into the game folder, then runs Steam with `-applaunch 274190` and the doorstop switches for the profile's `.doorstop_version`, under Proton when the game runs there. On Linux the launch reads Steam's launch option for the game: with Flatpak r2modman's `web_start_wrapper.sh` it instead writes `wrapper_args.txt` as r2modman does and opens `steam://run/274190/`; with `linux_wrapper.sh` it passes the switches through `-applaunch`. The native game needs one of them; `linux_wrapper.sh`, and `web_start_wrapper.sh` for the native game, must belong to the r2modman install holding this `BroforcePath`'s profile, or `BRO0016` fires. Any other `BroforcePath` opens `steam://rungameid/274190`.
- `SteamPath` and `BroforceGamePath` set where Steam and the game are; by default they are found as r2modman finds them.
- A failed lookup or copy, and on Linux a profile path with a space launched through `-applaunch`, launches nothing and warns `BRO0016`; the build still succeeds. A failing Linux launch command warns `BRO0011`.

## Makefile.common

- A `.sln` as `SOLUTION`, auto-discover and explicit-list builds build with launching off, then launch once through `msbuild <first project> -t:LaunchOnly`; a single `.csproj` as `SOLUTION` closes and launches from its own build.
- Every msbuild in the multi-project loops runs with `</dev/null`: the loop reads its project list from a pipe that msbuild would drain.
- Every target that runs msbuild first checks that its command exists, by `command -v` on `MSBUILD`'s first word, or on the whole value when it ends in `.exe` (a Windows path with spaces), and skips the check when `MSBUILD` names an existing file. A miss prints the command it looked for, the per-platform install advice in `_MSBUILD_INSTALL` and the setup guide, and fails; `help` never checks.
- Default `MSBUILD` is `msbuild.exe` on Windows (Git Bash resolves a bare `msbuild` to the `MSBuild\` folder beside it) and make adds `-restore` to every msbuild run on Windows and WSL. Pass MSBuild switches in dash form (`-p:`, `-t:`): MSYS rewrites a leading-slash argument to a native program as a path. Recipes need a POSIX shell (Git Bash or MSYS2 on Windows); Windows make with no `sh.exe` on PATH stops with an error saying so. Windows-native make collapses `\\` in recipes, so write a literal backslash in `sed` as `[\]`.
- Native Windows make silently cuts a recipe command at about 8,000 characters, so the cleanup recipes' shell text and awk programs reach the shell as exported variables (the shell text exported only to the cleanup targets and run with `eval`), keeping each command make passes short whatever the project list. The cleanup recipes take those variables back out of the environment before they start any program, keeping the awk programs as shell variables: MSYS `xargs` stops working once the environment passes about 27,000 bytes.
- Outside Windows and WSL, `make` exports `UseSharedCompilation=false` as an environment default, so no build or cleanup compile it runs leaves a Roslyn compiler server, whichever targets the project imports; a props value, `-p:UseSharedCompilation=true` or `make UseSharedCompilation=true` turns it back on.
- `LOCAL_HELP`, like `EXTRA_HELP`, is a `define … endef` of `@echo` lines.
- A machine-local `BroforceGlobal.mk` beside `BroforceGlobal.props` is included after `LAUNCH_FLAGS`, `INSTALL_FLAGS`, `LAUNCH_ARGS_FLAGS`, `_BUILD_ONLY_FLAGS`, `_NO_LAUNCH_FLAGS` and `_POST_FLAGS` are computed and before `_DO_POST_BUILD` is read; it may set those and `_INSTALL_VALUES`, `_BUILTIN_TARGETS`, `_FORCE_POST_BUILD`, `LOCAL_HELP`. Keep their names and that order. A `BroforceGlobal.targets` there is imported just before `</Project>`.
- bt's `_MAKEFILE_COMMON_TARGETS` (project names `bt create` refuses) mirrors `_BUILTIN_TARGETS`; change both together.

### Cleanup

`make cleanup` and `make cleanup-changed` run ReSharper's `jb cleanupcode` with the `BroforceMods` profile.

- `jb` keeps each solution's cache in `obj/jb-caches` beside the solution, so it goes away with the checkout. Under WSL a cleanup run instead gives `jb.exe` a folder of its own in Windows' `%TEMP%` and deletes it when the run ends.
- `jb` on a bare `.csproj` only reformats, so each project needs a `.sln` in its directory or its parent that lists it.
- Each solution is compiled first, and a failed compile stops the target: an unresolved reference makes optimize-usings delete live `using` lines.
- `jb` and every compile get the properties `make build` gives msbuild: the `-p:`/`/p:`/`-property:` switches (any case) in `MSBUILD`, `MSBUILD_FLAGS` and `INSTALL_FLAGS`. `jb` joins the values of a repeated property name with `;`, so it gets each name once, with the last value as msbuild does.
- Outside Windows and WSL, `jb` gets mono's `2.0-api` as `FrameworkPathOverride` unless the build sets it: it loads projects through the .NET SDK, where a project that doesn't import `BroforceModBuild.targets` finds no .NET 3.5 framework. A project that imports the targets compiles against the `net35` reference package but is cleaned against mono's `2.0-api`.
- On WSL, `JB` defaults to the Windows `jb.exe` (installed from PowerShell or cmd), and a `JB` whose first word doesn't end in `.exe` is refused before any compile: a Linux jb loads the projects the Windows MSBuild restored with no framework and deletes live `using` lines. There, as on Windows, `jb` gets no `FrameworkPathOverride`. No path is translated but the cache folder, passed in its Windows form: every other path jb gets is relative to make's directory or the solution, as MSBuild.exe's are.
- In a git work tree, the files cleanup records, compares and puts back are the solution directory's `.cs` files git lists, tracked or untracked and not ignored, outside `obj/` and `bin/`, and in `cleanup-changed` the changed files among them; a nested checkout such as a `.worktrees/` worktree is left out. Outside one they come from `find`.
- Once `jb` has changed a file, the solution is compiled again after its last pass (in `cleanup-changed`, after the filtering below). When the cleaned result doesn't compile, every file the cleanup changed in that solution goes back to its bytes from before `jb`, each named, the errors of the first compile after `jb` are printed and the target fails.
- An interrupt (SIGINT, SIGTERM or SIGHUP) once `jb` has started on a solution puts that solution's changed files back the same way, names them and fails the target; one before `jb` starts changes nothing. A SIGTERM sent to make alone reaches the recipe's shell, which acts on it once the `jb` pass or compile then running ends; make doesn't pass on SIGINT or SIGHUP, so the cleanup then runs to its end. On Linux a Ctrl+C in the terminal reaches the whole process group and is put back at once; with Windows' native make a console Ctrl+C doesn't reach the recipe's shell, so the cleanup runs to its end, its own checks included.
- `cleanup-changed` keeps `jb`'s changes to the changed lines only. A token diff splits each of `jb`'s hunks into the smallest runs of corresponding lines; a run is kept when it holds a changed line, spans a deletion or lies between two changed lines that hold a bracket pair, and an inserted or blank-line run when it borders a changed line or a deletion. `using`-only runs and the runs holding a kept run's bracket partners follow, as does every run of a doc comment block (consecutive lines starting `///`, before or after `jb`) holding a changed line, a deletion between two of its lines or a line of a kept run, so the block takes `jb`'s reflow whole; then it recompiles. It then tries each plain `using N;` line `jb` added that it kept, one at a time in file and line order: the line stays out when the solution compiles without it, and goes back when it doesn't. Once a line's removal makes a failing solution compile, the lines that went back before it are tried once more. When neither the result nor any trial compiled, it compiles once with all of them left out; when that doesn't compile either, the files go back as above.
- `jb` skips generated code only by `CLEANUP_EXCLUDE` (set in the repo's `Makefile`) or a first line `// <auto-generated/>`, not the editorconfig `generated_code` key.

## Formatting configuration

- The root `.editorconfig` holds the C# style (spaces inside parentheses: `Foo( x )`) and cleanup's 180-column width: cleanup splits a longer C# line, joins a line split early that fits, rewraps doc comment text to the width and re-indents an off-level `///` line to the code's level. `xmldoc_max_line_length` is `max_line_length` less a type member's 8-column indent and `///`, and `xmldoc_linebreaks_inside_tags_for_elements_longer_than` is the highest value at which cleanup of the synced repos puts none of their doc lines past the width and splits no member's doc text that fits, so a width change edits all three, finding the last by running cleanup on them. A synced repo keeping its own style adds a second `.editorconfig` without `root = true` in its project directory.
- The `BroforceMods` profile never converts a field to a property, makes a field `readonly` or drops a setter: each breaks reflection, Traverse or Harmony access by name, and `readonly` also stops Unity serializing the field.
- The `var` cleanup step is the profile's `ArrangeVarStyle` attribute; jb ignores the older `<CSUseVar>` element.
- `.editorconfig` wins over a `<Solution>.sln.DotSettings`; the `--settings` file `make cleanup*` passes wins over `.editorconfig`.
- Rider doesn't load `BroforceMods.DotSettings`: its cleanup uses Rider's global copy of the profile, kept matching by hand.

## bt packaging

- `setup.py`'s `build_py` copies the five template folders (`TEMPLATE_DIRS`) and the five build files into `src/broforce_tools/templates/`. It loads `sync.py` by file path for the build-file list, so the package's `__init__.py` (which needs `typer` and `questionary`) never runs at build time. A non-Python file ships only when `[tool.setuptools.package-data]` names it; dotfiles such as `templates/.editorconfig` need naming explicitly.
- `src/broforce_tools/gpl-3.0.txt` is gnu.org's GPL-3.0 text, which `bt` writes as a repo's `LICENSE`; the root `LICENSE` is that text, byte for byte, followed by the template permission, and a test checks it.
- The flake's `bt` sets `BROFORCE_TEMPLATES_DIR` to that bundle, so an installed `bt` never reads the live checkout. `nix develop` in `Scripts/` gives a `bt` running the live source; after `nix build .`, delete the `result` link.
- Project and repo names in the completions come from the hidden `bt __complete <mode>`.

## bt tests

- Run `pytest Scripts/tests/` inside `nix develop`; outside Windows the compat-runner tests skip without mono and a C# compiler, and on Windows they compile with the .NET Framework's `csc`.
- The suite also runs natively on Windows and under WSL. An autouse fixture makes `bt` in process see plain Linux outside Windows and puts a failing `cmd.exe` first on `PATH`, so no test reads Windows' environment (`%APPDATA%`, `%USERPROFILE%`); a test that fakes WSL patches `paths.PROC_VERSION` itself. A test skips on Windows only for behavior that can't occur there, or that the test has no way to set up there, with a reason naming why.
- Never run `bt` against real project files while developing; point it at the fixtures:
  ```bash
  cd Scripts
  export BROFORCE_CONFIG_DIR=$(pwd)/test-fixtures
  export BROFORCE_REPOS_PARENT=$(pwd)/test-fixtures/repos
  export BROFORCE_CACHE_DIR=$(mktemp -d)
  ```
