# broforce-tools (`bt`)

## Conventions

- Consolidate similar logic into one function that handles every case.
- Pass `Project` objects (the dataclass in `project`) between functions, never `(project_name, repo)` pairs or raw path strings.
- `cli` holds thin Typer commands and menus that resolve a `Project` and delegate; no packaging or versioning logic there. Only `prompts` calls questionary.
- Running `bt` with no arguments opens a menu that calls the same functions as the commands; add no interactive-only code path.
- Every prompt goes through `prompts` and passes a hint naming the flag or argument that answers it, printed when stdin is not a terminal.
- Every command calls `init_colors()`. Commands that write files run under `exit_on_os_error()`.
- A new command or flag goes into both completion scripts in `Scripts/completions/`. A user-facing feature or an installation or config change updates the README.

## Paths and config

- `get_repos_parent()`: `BROFORCE_REPOS_PARENT`, else the config's `repos_parent`, else the parent of the Broforce-Templates checkout the templates come from (for a worktree, of its main checkout); else it raises `ReposParentNotFound`.
- Config merges `config.nix.json` (written by the flake's NixOS module) over `config.json` (written by `bt config`, only keys the user set). `bt config` refuses to write a key `config.nix.json` holds; the key-to-option map in `config` must match the flake's `programs.broforce-tools.*` options.
- `detect_current_repo()` returns `<repo>/.worktrees/<name>` with cwd inside a worktree, and `Project.repo` holds that relative path, so paths resolve inside the worktree; `repo_name_of()` gives the repo name for config lookups.

## Projects

- `find_mod_metadata_dir()` searches up to 3 levels under the project for a folder of any name holding the type's metadata: mod `Info.json`, bro `*.mod.json`, wardrobe `*.fa.json` or `*.ac.json`.
- Release folder, `Releases` or `Release` by what is on disk: a project's own `<folder>/<project>/` holding the file sought wins; the flat `<folder>/` counts only when it holds the file and this is the repo's one project without its own `<folder>/<project>/`. New metadata goes in `<folder>/<project>/`, under `Releases` unless only `Release` exists.

## bt create

- A name must match `^[A-Za-z0-9][A-Za-z0-9 ._-]*$` and not end in `.`: an apostrophe breaks the targets' shell commands and `Makefile.common`'s help. It is refused when its make target (lowercase, spaces to hyphens) matches a top-level directory's or a `Makefile.common` target.
- For a type with code, a repo without `Scripts/BroforceModBuild.targets` gets the shared build files it lacks, and an auto-discover `Makefile` and a `.gitignore` where missing, from `<repos_parent>/Broforce-Templates` when present, else the templates in use. A repo that has the targets file gets none of them.

## Dependencies and bt package

- Dependency versions come from the Thunderstore API, cached in `<cache_dir>/dependency_cache.json`; there is no hardcoded fallback, so with no cache and no network a command needing versions raises `DependencyVersionsUnavailable`.
- `bt package` offers upgrades of manifest dependencies to the latest published version, never downgrades, and adds missing ones. The RocketLib/BroMakerLib versions the project's DLL was compiled against (its AssemblyRef table) and a bro's `BroMakerVersion` raise a lower dependency, capped at the latest published; `BroMakerVersion` itself is never rewritten.
- It packages the highest of the changelog's top header, `manifest.json`'s `version_number` and `Version` in `Info.json`/`*.mod.json`, then syncs the other two to it; `--version X` overrides.
- Nothing is written until every check in `package_failures()` passes; the zip is built as `.<zip>.partial` and renamed into place last.
- Inside the zip the mod sits in `UMM/<install_subdir>/<InstallFolderName>`, the csproj's `InstallFolderName` when set, else the project name.

## Compatibility check

- `bt compat-check PROJECT` names the published Thunderstore mods a build of BroMakerLib or RocketLib breaks; a second scan with the published copy of the library separates what this build breaks from what was already broken. Exit 0 when nothing new breaks, 1 when something does or the check can't run.
- The C# 5 runner in this folder is compiled on first use into `<cache_dir>/compat-runner/<source sha>/` and calls `RocketLib.Utils.ReferenceScanner` by reflection through `Assembly.GetType`, never `GetTypes()`, which throws on RocketLib's Unity types.

## Adding things

- New project type: an entry in `PROJECT_TYPES`, a `<Type> Template/` folder at the repo root (also in `setup.py`'s `TEMPLATE_DIRS`), any type-specific packaging in `do_package()`, and both completion scripts.
- New dependency: an entry in `THUNDERSTORE_PACKAGES`, plus `CSPROJ_LIBRARY_DEPENDENCIES` if a `.csproj` reference should pull it in, or `extra_dependencies` for a type-level one.
- New config option: a getter in `config`, its use, the option and the `settings` attribute in `Scripts/flake.nix`, and the key-to-option map in `config`.
