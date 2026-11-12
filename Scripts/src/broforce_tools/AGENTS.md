# broforce-tools (`bt`)

## Conventions

- Consolidate similar logic into one function that handles every case.
- Pass `Project` objects (the dataclass in `project`) between functions, never `(project_name, repo)` pairs or raw path strings.
- `cli` holds thin Typer commands and menus that resolve a `Project` and delegate; no packaging or versioning logic there. Only `prompts` calls questionary.
- The other modules: `project` (identity, discovery, paths), `thunderstore` (packaging, changelogs, the API), `templates` (project files, props resolver), `sync` (synced build files, revisions, the copy), `doctor`, `r2modman` (`bt install`), `umm_log` (`bt log`), `stamp` (`bt stamp`), `output` (`--json`), `compat`, `config`, `paths`.
- Running `bt` with no arguments opens a menu that calls the same functions as the commands, asking through `prompts` for what a command takes; add no interactive-only code path. `compat-check` and `stamp` are not in it.
- Every prompt goes through `prompts` and passes a hint naming the flag or argument that answers it, printed when stdin is not a terminal.
- `run()` sets stdout's `errors` to `replace`, so a character the console's code page can't encode prints as `?`. Every command calls `init_colors()`. Commands that write files run under `exit_on_os_error()`, as do `deps`, `unreleased`, `list`, `search`, `doctor`, `install`, `log` and `stamp`; `search` and `install` also turn `CommunityListingUnavailable` and `PackageDownloadFailed` into an `Error:` line and exit 1.
- Copy a file out of the templates with `copy_file()` or `copyanything()`: the Nix `bt`'s templates are a read-only store copy, and `shutil.copy`/`copy2` carry that mode into the user's repo.
- A new command or flag goes into both completion scripts in `Scripts/completions/`. A change to installing or updating `bt`, or to enabling its tab completion, updates the README.

## JSON output

- `--json` is on `list`, `search`, `doctor`, `deps`, `unreleased` and `package`, and never on `log`, `create`, `init-thunderstore`, `install`, `config show` or `changelog show`. `run()` looks for it in argv itself, since Click reports a usage error before any command runs, and runs the app through `output.run_json()`: `sys.stdout` and `sys.stderr` both go to stderr and `Colors` is off, so `output.emit()` writes the one document to the real stdout.
- Exit codes don't change, and `doctor` and `package --check` emit their document when a check fails too. A failure that emitted nothing prints `{"error": ...}` holding the last `Error:` line, else the exception or usage message.
- Under `--json`, `prompts.has_terminal()` returns False, so a prompt fails naming its flag even with a terminal attached.
- A document carries the fields the command's plain output prints.

## Paths and config

- `get_repos_parent()`: `BROFORCE_REPOS_PARENT`, else the config's `repos_parent`, else the parent of the Broforce-Templates checkout the templates come from (for a worktree, of its main checkout); else it raises `ReposParentNotFound`.
- Config merges `config.nix.json` (written by the flake's NixOS module) over `config.json` (written by `bt config`, only keys the user set). `bt config` refuses to write a key `config.nix.json` holds; the key-to-option map in `config` must match the flake's `programs.broforce-tools.*` options.
- `detect_current_repo()` returns `<repo>/.worktrees/<name>` with cwd inside a worktree, and `Project.repo` holds that relative path, so paths resolve inside the worktree; `repo_name_of()` gives the repo name for config lookups.

## Projects

- `find_mod_metadata_dir()` searches up to 3 levels under the project for a folder of any name holding the type's metadata: mod `Info.json`, bro and JSON bro `*.mod.json`, wardrobe `*.fa.json` or `*.ac.json`. Between bro and JSON bro, `detect_project_type()` picks `bro` when a `.csproj` sits anywhere under the project folder, else `json-bro`.
- Release folder, `Releases` or `Release` by what is on disk: a project's own `<folder>/<project>/` holding the file sought wins; the flat `<folder>/` counts only when it holds the file and this is the repo's one project without its own `<folder>/<project>/`. New metadata goes in `<folder>/<project>/`, under `Releases` unless only `Release` exists.

## bt create

- `bt create` checks before writing that the template holds every placeholder its type's `anchors` lists (and `rocketlib_anchors` with `-r`), and `bt init-thunderstore` checks `ThunderstorePackage/README.md` for `README_ANCHORS`; a miss prints an `Error:` naming the template and placeholder and exits 1 with nothing written.
- A name must match `^[A-Za-z0-9][A-Za-z0-9 ._-]*$` and not end in `.`: an apostrophe breaks the targets' shell commands and `Makefile.common`'s help. It is refused when its make target (lowercase, spaces to hyphens) matches a top-level directory's or a `Makefile.common` target.
- For a type with code, a repo without `Scripts/BroforceModBuild.targets` is seeded by `_seed_build_system()`, which `bt init-repo` runs too: the shared build files it lacks, an auto-discover `Makefile` where missing, and the default `.gitignore` lines it lacks, plus a `LocalBroforcePath.props` line when git reports that file unignored. `create` writes `LocalBroforcePath.props` only with `--game-path` or when r2modman's Default profile exists, never asks for it, and overwrites no file.
- `_shared_build_file_source()` takes each shared file from `<repos_parent>/Broforce-Templates` when that checkout has it, else the templates in use; `create`, `doctor` and `update-build-files` all use it.
- After seeding, `bt` names `bt doctor`.
- A repo that has the targets file gets no seeding: each shared file it has is compared with its source by the revision rule (`Scripts/AGENTS.md`), and a differing one is left with a warning naming `bt update-build-files`, `--overwrite` for a same-revision copy, or for a higher-revision copy updating the checkout or reinstalling bt. `--game-path` in such a repo prints a note that it went unused.
- Next steps name `bt init-repo` when the props resolver finds no props file above `<repo>/Scripts`, and on Windows Visual Studio, `msbuild -restore` from a Developer PowerShell for VS and `dotnet build`, plus, with a `Makefile`, `make` from Git Bash with msbuild on PATH or `MSBUILD="dotnet msbuild -restore"`. A JSON bro's say to edit `<Name>.json` and the sprites; there is nothing to build.
- For each library in the type's `min_library_versions` the new project references (RocketLib only with `-r`), `create` reads the `Version` in the `Info.json` beside the resolved `<Library>Path` the way `doctor` does. Below the minimum it prints a `Warning:` naming the version, DLL and minimum; below it, or with the DLL or its version missing, the next steps say to install `<Library> <minimum> or later` through `bt install`.

## Props resolver

- `templates.resolve_build_props(start_dir)` returns a `BuildProps` of the properties the targets would see: the nearest `BroforceGlobal.props`, then `LocalBroforcePath.props`, at or above `start_dir`, top-level `PropertyGroup` properties only, with `$(...)` expanded from earlier properties, `MSBuildThisFileDirectory` and the environment, and the Condition forms the build files use (quoted `==`/`!=`, `Exists()`, `!`, `and`, `or`, parentheses). A property under another Condition goes in `skipped`, an unparsable file in `parse_errors`; the targets' defaults then fill `BroforcePath`, `LibPath`, `BroMakerLibPath` and `RocketLibPath`, a `LibPath` equal to the environment's `LIBPATH` (which a Developer PowerShell for VS sets) counting as unset, and `is_set_by_props()` tells a props value from a default.
- `create` passes `<repo>/Scripts`, where the targets' `GetPathOfFileAbove` starts; `doctor`, `install` and `log` pass the cwd. It never reads `BroforceGlobal.targets`.
- A change to a default or to the props search in `BroforceModBuild.targets` changes the resolver with it.

## bt init-repo and bt doctor

- `bt init-repo [path]` runs `_seed_build_system()` on the folder, creating it if missing, with prompts allowed. `LocalBroforcePath.props` is the synced example without its `Revision:` line, with `BroforcePath` (forward slashes) from `--game-path`, else the Default profile's `UMM` folder under r2modman's standard root, else a prompt whose no-terminal hint names `bt install UMM-UMM` and `--game-path`. With a BroforceMods or Broforce-Templates clone holding `libs/` beside the repo, `LibPath` is that `libs` relative to `MSBuildThisFileDirectory`; a resolved `LibPath` that doesn't exist prints `BRO0003`'s fix.
- It then sets `repos_parent` to the repo's parent when neither `BROFORCE_REPOS_PARENT` nor the config sets it, and registers the repo as `bt config add-repo` does; a nix-managed `repos` prints the refusal as a warning and the command exits 0.
- `bt doctor` is read-only. Its checks, in order: `config` (files parse, `repos_parent` exists), `repo` (registered), `LibPath`, `BroforcePath` (a props file is found and the path exists; a missing `Mods/` only warns), `props`, `BroMakerLib` and `RocketLib` where a project references one, `toolchain`, then one per shared build file the repo has. Each warning or failure prints its fix; any failure exits 1.
- A props file that won't parse fails `props` and drops the `LibPath`, `BroforcePath` and library checks; a skipped property warns. A library passes when its DLL has an `Info.json` beside it holding a `Version`, whatever the version: no minimum applies to existing projects. A missing targets file fails with `bt init-repo`.
- The `LibPath` check treats a `LibPath` as user-set from the resolver's `_LibPathUserSet`, which leaves out an environment `LIBPATH`.
- The toolchain check takes `msbuild` on PATH on Windows, else Visual Studio's or Build Tools' MSBuild through `vswhere -products *` (the `amd64\MSBuild.exe` beside the one found, when it exists; its message advises `make` from Git Bash with that folder on PATH, or `msbuild -restore` from a Developer PowerShell for VS), else `dotnet` whose `--version` names an SDK (reported in the message). Elsewhere it takes the command `MSBUILD` names (default `msbuild`), on WSL with `MSBUILD` unset the path in the repo's `Scripts/Makefile.common` `ifdef IS_WSL` block.

## bt list and bt search

- `bt list` never prompts and lists every project, with or without metadata, in the repos `get_repos_to_search()` picks (`--all-repos` widens it). Each line is the name, then tab-separated `type=`, `csproj=`, `metadata=`, `release=`, `versions=changelog:<v>,manifest:<v>,metadata:<v>` and `state=` (which of `Changelog.md`, `manifest.json`, `README.md`, `icon.png` exist), with absolute paths. `--json` adds `repo`.
- `bt search [text]` reads the community listing through `fetch_community_listing()`, uncached. The endpoint ignores query parameters, so `bt` filters by `Owner-Name` and the latest version's description, ignoring case, and leaves deprecated packages out. Plain output collapses description whitespace; `--json` keeps it.

## bt install

`r2modman` reimplements r2modman 3.2.20's install (`ebkr/r2modmanPlus` tag `v3.2.20`); a change to r2modman's install rules, cache layout or `mods.yml` format has to follow into it.

- Profile: `--profile <name>`, else the profile a `BroforcePath` ending `profiles/<name>/UMM` names, with that path's root, else `Default` when no props file sets `BroforcePath`. The standard root (`standard_root()`, also used by `init-repo` and `log`) is `%APPDATA%/r2modmanPlus-local/Broforce` on Windows, else `r2modmanPlus-local/Broforce` under `XDG_CONFIG_HOME` (default `~/.config`) when that `r2modmanPlus-local` exists or `~/.var/app/io.github.ebkr.r2modman` doesn't, else Flatpak r2modman's `~/.var/app/io.github.ebkr.r2modman/config/r2modmanPlus-local/Broforce`. A `BroforcePath` outside a profile without `--profile` exits 1; a missing profile folder is created only under the standard root.
- Resolving uses `fetch_community_listing()`, deprecated packages included: the named package at `--version`, else its latest, and every dependency, recursively, at its latest whatever the pin. The walk goes through dependencies `mods.yml` lists and skips only those, and a dependency the listing lacks is dropped. An unknown package or version exits 1 naming `bt search`, with nothing written.
- Every package reaches `<root>/cache/<Owner-Name>/<version>/` through `download_package()` before the profile is touched; an existing cache folder is used as it is. A download also writes the marker `<root>/cache/_state/online/<Owner-Name>-<version>`, which makes the entry's `onlineSource` true.
- Files: `UMM-UMM` copies `UMM/Core`, `doorstop_config.ini`, `winhttp.dll`, `.doorstop_version`, `doorstop_libs` and `run_umm.sh` to the profile root. For any other package, a folder named `Mods`, `BroMaker_Storage` or `DM_Wardrobes`, in any case at any depth, copies into `UMM/<that name>/<Owner-Name>/`, and every other file lands flat in `UMM/Mods/<Owner-Name>/`. Nothing goes into the game folder.
- Each package is uninstalled before it is copied, its entry and `<Owner-Name>` folders included, so a reinstall at any version leaves one entry and no old file. The entry goes back at its old index, a disabled mod stays disabled, a disabled plugin's files are renamed `.old`, and entries `bt` didn't write are left alone.
- `mods.yml` is a list of r2modman `ManifestV2` entries in that class's key order, written through a temporary file chmoded to the umask's mode, as are the package cache folder and the listing cache; a profile without `_state/installation_state.yml` gets one.

## bt log

- The log is `<BroforcePath>/Core/Log.txt` when a props file sets `BroforcePath` and no `--profile` is given, else `UMM/Core/Log.txt` of the profile `bt install`'s rule picks. The Unity player log's paths go to stderr.
- `--mod <Id>` keeps the lines UMM prefixes `[<Id>] ` and the unprefixed lines after each, up to the next prefixed line, and filters before `--tail`.
- `-f` polls every 0.25 s and follows the file by name, since UMM deletes and rewrites `Log.txt` at every game start: a file whose inode changed or that shrank is read from its start, an absent one is waited for, and `--tail` applies only to the file present at the first poll.
- No handle stays open between polls. On Windows the file is opened through `CreateFileW` with `FILE_SHARE_DELETE`, because a handle that blocks UMM's delete stops UMM writing that session's log.

## bt stamp

- `resolve` looks for the stamp's `repo` under `get_repos_parent()` and prints the SHA alone on stdout, with `<stamped> → <SHA>` on stderr when they differ. A commit still in the repo, reachable or not, is the answer; once it is gone, only a commit on a local or remote-tracking branch with the stamp's `patchId` and `sourceHash` is. Several such hold the same code, so one is taken: the lowest SHA on the stamp's `branch`, else on the default branch, else of all.
- Every failure exits 1. A stamp's own failure, naming no commit included, is `Error: <stamp>: <reason>`; with no matching copy the reason lists the commits that have the `patchId` but another `sourceHash`. `remap` prints a line per stamp it changes, skips stamps naming no commit and exits 1 after the rest when any failed.
- `remap` changes only the `commit` value, or inserts a missing `patchId` and `sourceHash`, in place: the inode and mtime stay, since an install over a copy without `.install-manifest` carries over only files newer than `.build-stamp.json`. It rewrites under `<root>/.install.lock` when that exists and never creates it, then pins a commit it rewrote a stamp to as `refs/build-stamps/<SHA>`; a failed pin is its own `Error:` line after the stamp's change line.
- `reconcile` creates `refs/build-stamps/<full SHA>` in a stamp's repo for each commit a stamp names that the repo has, then, in every git checkout directly under `get_repos_parent()` (checkouts sharing a git dir counted once), deletes each such ref whose SHA no stamp's `commit` names, as written or resolved, whatever repo the stamp says. It lists the refs before reading the stamps, deletes only those, and re-creates one a second read finds named. A stamp whose repo or commit is missing is named in an `Error:` line and the run exits 1 after the rest. A missing path, or a folder or stamp it can't read or parse, deletes nothing, so the caller passes every root holding stamps; a checkout whose refs can't be listed stops it before any change. It prints a line per ref created or deleted.
- `bt stamp` takes paths and knows no install locations.

## Dependencies and bt package

- Dependency versions come from the Thunderstore API, cached in `<cache_dir>/dependency_cache.json`; there is no hardcoded fallback, so with no cache and no network a command needing versions raises `DependencyVersionsUnavailable`.
- `detect_dependencies()` adds UMM, RocketLib or BroMaker per library `CSPROJ_LIBRARY_DEPENDENCIES` finds referenced in a `.csproj` up to two levels down, and the type's `extra_dependencies` (a wardrobe always gets DresserMod, a JSON bro BroMaker).
- `bt package` offers upgrades of manifest dependencies to the latest published version, never downgrades, and adds missing ones. The RocketLib/BroMakerLib versions the project's DLL was compiled against (its AssemblyRef table) and a bro's or JSON bro's `BroMakerVersion` raise a lower dependency, capped at the latest published; one above the BroMaker its package depends on fails in every mode, and `BroMakerVersion` itself is never rewritten.
- It packages the highest of the changelog's top header, `manifest.json`'s `version_number` and `Version` in `Info.json`/`*.mod.json`, then syncs the other two to it; `--version X` overrides.
- Nothing is written until every check in `package_failures()` passes; a project with code must have its DLL in the metadata folder (`AssemblyName` from `Info.json`, `Assemblies` from `*.mod.json`, else the csproj's `AssemblyName`, else `<project>.dll`). The zip is built as `.<zip>.partial` and renamed into place last.
- A JSON bro has no DLL: it is zipped under `UMM/BroMaker_Storage/`, depends on BroMaker through `extra_dependencies` and gets the bro's `BroMakerVersion` rule and dependency floor.
- `bt package --check` runs `check_package()`, the read-and-check half of `do_package()`: it never prompts, writes nothing and takes `-y`'s answers, so an outdated changelog without `--allow-outdated-changelog` and a missing author are failure entries while the project's other checks still run; any other stop is a failure entry that ends that project's checks. It needs a project name or `--all-repos` (every project with metadata; a file error is that project's failure), and exits 1 when a check fails.
- Warnings never stop a package: the placeholder icon, README placeholder text (`*Describe your mod's features here*` or a leftover `_PLACEHOLDER`), an empty `website_url`, and a file matching the type's `placeholder_files`. Every `Warning:` line the checks reach lands in `--check --json`'s `warnings`.
- `--json` emits `{"packages": [{"project", "version", "zip"}]}`, or with `--check` `{"projects": [{"project", "failures", "warnings"}]}`, and `{"error"}` only when the checks can't run.
- Inside the zip the mod sits in `UMM/<install_subdir>/<InstallFolderName>`, the csproj's `InstallFolderName` when set, else the project name.

## Compatibility check

- `bt compat-check PROJECT` names the published Thunderstore mods a build of BroMakerLib or RocketLib breaks; a second scan with the published copy of the library separates what this build breaks from what was already broken. Exit 0 when nothing new breaks, 1 when something does or the check can't run.
- The C# 5 runner in this folder is compiled on first use into `<cache_dir>/compat-runner/<source sha>/` and calls `RocketLib.Utils.ReferenceScanner` by reflection through `Assembly.GetType`, never `GetTypes()`, which throws on RocketLib's Unity types.
- The corpus takes every package that declares any dependency, and DLLs are picked by AssemblyRef, never by declared dependency: a mod can reference RocketLib or BroMakerLib without declaring its package.

## Adding things

- New project type: an entry in `PROJECT_TYPES` (including `anchors` and `rocketlib_anchors`, `placeholder_files` for one without code, `min_library_versions` for one that builds against a library: the lowest version its template compiles against, which `create` checks for the project it makes), a `<Type> Template/` folder at the repo root (also in `setup.py`'s `TEMPLATE_DIRS`), any type-specific packaging in `do_package()`, and both completion scripts. A type sharing another's metadata pattern needs `detect_project_type()` to tell them apart.
- New dependency: an entry in `THUNDERSTORE_PACKAGES`, plus `CSPROJ_LIBRARY_DEPENDENCIES` if a `.csproj` reference should pull it in, or `extra_dependencies` for a type-level one.
- New config option: a getter in `config`, its use, the option and the `settings` attribute in `Scripts/flake.nix`, and the key-to-option map in `config`.
