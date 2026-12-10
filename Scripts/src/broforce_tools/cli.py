"""CLI application using Typer."""
import contextlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import typer

from . import __version__, doctor, output, prompts, r2modman, stamp, sync, umm_log
from .colors import ARROW, CHECK, Colors, init_colors
from .compat import do_compat_check
from .paths import TemplatesDirNotFound, _checkout_parent
from .config import (
    config_file_problem,
    get_config_file,
    get_configured_repos,
    get_defaults,
    get_nix_config_file,
    load_config,
    load_user_config,
    nix_managed_option,
    save_config,
)
from .paths import get_repos_parent, get_templates_dir, get_config_dir, is_windows, is_wsl, shell_quote
from .project_types import PROJECT_TYPES, get_required_anchors, get_type_names
from .project import (
    Project,
    build_path,
    count_projects_in_repo,
    detect_current_repo,
    find_project_by_name,
    find_projects,
    get_repos_to_search,
    git_output,
    is_repo_path,
    local_path,
    repo_entry,
    repo_name_of,
    repos_for_named_lookup,
    same_repo_entry,
)
from .templates import (
    DEFAULT_LICENSE_ID,
    LICENSE_NAME,
    LICENSE_TEXT,
    LOCAL_PROPS_NAME,
    TemplateAnchorError,
    add_rocketlib_reference,
    copy_file,
    copy_template,
    ensure_local_props_ignored,
    find_replace,
    missing_anchors,
    regenerate_guids,
    local_props_text,
    own_libs_dir,
    resolve_build_props,
    sibling_libs_repo,
    write_default_gitignore,
)
from .thunderstore import (
    CACHE_DURATION,
    FETCH_RETRY_INTERVAL,
    DependencyVersionsUnavailable,
    PromptCanceled,
    add_changelog_entry,
    check_missing_required,
    check_package,
    check_readme_anchors,
    clear_cache,
    exit_on_os_error,
    fail_dependency_versions,
    fail_on_missing_anchors,
    do_init_thunderstore,
    do_package,
    format_age,
    is_closed_pipe,
    get_cache_file,
    get_dependency_versions,
    get_latest_version_entries,
    get_unreleased_entries,
    has_unreleased_version,
    next_unreleased_header,
)
from .thunderstore import (
    CSPROJ_LIBRARY_DEPENDENCIES,
    THUNDERSTORE_PACKAGES,
    CommunityListingUnavailable,
    PackageDownloadFailed,
    PackageInputError,
    compare_versions,
    fetch_community_listing,
    find_changelog,
    find_csproj_files,
    get_version_from_changelog,
    latest_version,
    read_json_file,
    read_version_metadata,
    referenced_libraries,
    validate_website_url,
    website_url_check,
)

app = typer.Typer(
    help="Tool for creating Broforce mods and packaging for Thunderstore",
    add_completion=True,
    context_settings={"help_option_names": ["-h", "--help"]},
)


def _get_repos_for_completion(repos_parent: str) -> list[str]:
    """Get repos to use for completion."""
    return get_repos_to_search(repos_parent)[0] or []


def _escape_for_completion(name: str) -> str:
    """Quote project names with spaces for shell completion display."""
    if ' ' in name:
        return f'"{name}"'
    return name


def _complete_project_names_without_metadata(incomplete: str) -> list[str]:
    """Autocompletion for project names (only projects WITHOUT Thunderstore metadata)."""
    try:
        repos_parent = str(get_repos_parent())
        repos = _get_repos_for_completion(repos_parent)
        projects = find_projects(repos_parent, repos, exclude_with_metadata=True)
        return [_escape_for_completion(p.name) for p in projects]
    except TemplatesDirNotFound:
        return []


def _complete_project_names_with_metadata(incomplete: str) -> list[str]:
    """Autocompletion for project names (only projects with Thunderstore metadata)."""
    try:
        repos_parent = str(get_repos_parent())
        repos = _get_repos_for_completion(repos_parent)
        projects = find_projects(repos_parent, repos, require_metadata=True)
        return [_escape_for_completion(p.name) for p in projects]
    except TemplatesDirNotFound:
        return []


def _complete_project_type(incomplete: str) -> list[str]:
    """Autocompletion for project type."""
    return [t for t in get_type_names() if t.startswith(incomplete.lower())]


def _complete_repos(incomplete: str) -> list[str]:
    """Autocompletion for repository names."""
    config = load_config()
    repos = config.get('repos', [])
    return [r for r in repos if r.lower().startswith(incomplete.lower())]


def _complete_none(incomplete: str) -> list[str]:
    """Return empty list to prevent file completion fallback."""
    return []


def _split_editor(editor: str, fallback: str = '') -> list[str]:
    """Split an EDITOR/VISUAL setting into argv without mangling Windows paths."""
    posix = not is_windows()
    tokens = shlex.split(editor, posix=posix)
    if not posix:
        tokens = [
            token[1:-1] if len(token) >= 2 and token[0] == token[-1] and token[0] in '"\''
            else token
            for token in tokens
        ]
    return tokens or [fallback]


def _error_text(e: BaseException) -> str:
    return str(e) or type(e).__name__


def _repos_parent() -> str:
    try:
        return str(get_repos_parent())
    except TemplatesDirNotFound as e:
        print(f"{Colors.FAIL}Error: {e}{Colors.ENDC}")
        raise typer.Exit(1)


def _optional_repos_parent() -> Optional[str]:
    try:
        return str(get_repos_parent())
    except TemplatesDirNotFound:
        return None


def _fail_no_repos() -> None:
    print(f"{Colors.FAIL}Error: No repos configured. Use 'bt config add-repo <path>' to add repos.{Colors.ENDC}")
    raise typer.Exit(1)


def _searched_repos_hold_one_project(repos_parent: str, repos: list[str]) -> bool:
    return sum(count_projects_in_repo(repos_parent, r) for r in repos) == 1


def _find_named_project(repos_parent: str, project_name: str) -> Project:
    repos = repos_for_named_lookup(repos_parent)
    project = find_project_by_name(repos_parent, project_name, repos=repos)
    if project:
        return project
    print(f"{Colors.FAIL}Error: Could not find project '{project_name}'{Colors.ENDC}")
    print(f"Searched: {', '.join(repos) if repos else f'no repos (none configured, none in {repos_parent})'}")
    print(f"If it is in another repo, register that repo: {Colors.CYAN}bt config add-repo <path>{Colors.ENDC}")
    raise typer.Exit(1)


def _run_batch(projects: list[Project], action, failures: Optional[list[str]] = None, **kwargs) -> None:
    """Run an action on multiple projects, continuing on failure."""
    failures = list(failures or [])
    skipped = []
    for index, project in enumerate(projects):
        if len(projects) > 1:
            print(f"\n{Colors.HEADER}{'='*50}{Colors.ENDC}")
        try:
            with exit_on_os_error():
                action(project, **kwargs)
        except PromptCanceled:
            print(f"\n{Colors.WARNING}Canceled; {len(projects) - index - 1} project(s) not attempted{Colors.ENDC}")
            break
        except typer.Exit as e:
            (failures if e.exit_code else skipped).append(project.name)
        except SystemExit as e:
            (failures if e.code else skipped).append(project.name)
        except Exception as e:
            print(f"{Colors.FAIL}Error: {_error_text(e)}{Colors.ENDC}")
            failures.append(project.name)
    if skipped:
        print(f"\n{Colors.CYAN}{len(skipped)} project(s) skipped: {', '.join(skipped)}{Colors.ENDC}")
    if failures:
        print(f"\n{Colors.WARNING}{len(failures)} project(s) failed: {', '.join(failures)}{Colors.ENDC}")
        raise typer.Exit(1)


def select_projects_interactive(
    repos_parent: str,
    mode: str,
    use_all_repos: bool = False,
    allow_batch: bool = True
) -> list[Project]:
    """Interactive project selection for commands; exits 1 when there is nothing to select."""
    repos, is_single_repo = get_repos_to_search(repos_parent, use_all_repos)
    if not repos:
        _fail_no_repos()

    if mode == 'package':
        projects = find_projects(repos_parent, repos, require_metadata=True)
        no_projects_msg = "No projects with Thunderstore metadata found"
        no_projects_hint = "Run: bt init-thunderstore"
        batch_label = "Package all"
        command = "bt package"
    else:
        projects = find_projects(repos_parent, repos, exclude_with_metadata=True)
        no_projects_msg = "No projects needing Thunderstore initialization found"
        no_projects_hint = "All projects already have metadata"
        batch_label = "Initialize all"
        command = "bt init-thunderstore"

    if not projects:
        print(f"{Colors.FAIL}Error: {no_projects_msg}{Colors.ENDC}")
        print(no_projects_hint)
        raise typer.Exit(1)

    if len(projects) == 1 and _searched_repos_hold_one_project(repos_parent, repos):
        print(f"{Colors.CYAN}Using project: {projects[0].name}{Colors.ENDC}")
        return [projects[0]]

    if allow_batch:
        choices = [f"{batch_label} ({len(projects)} projects)"]
    else:
        choices = []

    if is_single_repo:
        choices.extend([project.name for project in projects])
    else:
        choices.extend([f"{project.name} ({project.repo})" for project in projects])

    prompt = f"Select project:" if not is_single_repo else f"Select project from {repos[0]}:"
    names = ', '.join(p.name for p in projects)
    selection = prompts.select(prompt, choices, f'Pass the project name: {command} "<name>" ({names}).')

    if not selection:
        return []

    if allow_batch and selection.startswith(batch_label.split()[0]):
        return projects

    if is_single_repo:
        for p in projects:
            if p.name == selection:
                return [p]
        return []
    else:
        project_name = selection.rsplit(' (', 1)[0]
        for p in projects:
            if p.name == project_name:
                return [p]
        return []


_LICENSE_NAME_PREFIXES = ('license', 'licence', 'copying', 'unlicense')

NO_LICENSE_HELP = ("Skip the license in any repo. By default a repo with no LICENSE*, LICENCE*, COPYING* or "
                   "UNLICENSE* entry, in any case, at its root gets a GPL-3.0 LICENSE, and one with commits by "
                   "other authors is skipped by itself")

_PROJECT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]*$")

_MAKEFILE_COMMON_TARGETS = frozenset({
    'build', 'build-no-launch', 'clean', 'rebuild', 'cleanup', 'cleanup-changed', 'compat-check', 'help',
})

def _make_target_name(name: str) -> str:
    return name.lower().replace(' ', '-')


def _csharp_identifier(name: str, separator: str) -> str:
    ident = re.sub(r'[^A-Za-z0-9_]', separator, name)
    return f"_{ident}" if ident[:1].isdigit() else ident


def _makefile_uses_projects_list(repo_path: str) -> bool:
    try:
        with open(os.path.join(repo_path, 'Makefile'), encoding='utf-8', errors='replace') as f:
            return re.search(r'^\s*PROJECTS\s*[:?+]?=\s*\S', f.read(), re.MULTILINE) is not None
    except OSError:
        return False


def _shared_build_file_roots(template_dir: Optional[str], repos_parent: Optional[str]) -> list[tuple[str, bool]]:
    """Where shared build files are taken from, in order, each with whether it is a Broforce-Templates checkout."""
    running_checkout = template_dir is not None and _checkout_parent(Path(template_dir)) is not None
    roots = [(template_dir, True)] if running_checkout else []
    if repos_parent:
        roots.append((os.path.join(repos_parent, 'Broforce-Templates'), True))
    if template_dir and not running_checkout:
        roots.append((template_dir, False))
    return roots


def _shared_build_file_source(canonical_rel: str, template_dir: Optional[str],
                              repos_parent: Optional[str]) -> Optional[str]:
    for root, _ in _shared_build_file_roots(template_dir, repos_parent):
        path = os.path.join(root, *canonical_rel.split('/'))
        if os.path.isfile(path):
            return path
    return None


def _newer_copy_hint(source: str, canonical_rel: str, template_dir: Optional[str],
                     repos_parent: Optional[str]) -> str:
    """What brings source up to a repo copy at a higher revision than source's."""
    for root, checkout in _shared_build_file_roots(template_dir, repos_parent):
        if checkout and source == os.path.join(root, *canonical_rel.split('/')):
            return f"update the Broforce-Templates checkout at {root}"
    return "reinstall bt"


def _shared_build_files(repo_path: str, template_dir: Optional[str],
                        repos_parent: Optional[str]) -> list[doctor.SharedBuildFile]:
    return doctor.shared_build_files(repo_path, template_dir, repos_parent, _shared_build_file_source,
                                     _newer_copy_hint)


def _warn_build_file_drift(repo_path: str, template_dir: str, repos_parent: str) -> None:
    """Warn for each shared build file the repo has that differs from its source, naming the fix."""
    files = [f for f in _shared_build_files(repo_path, template_dir, repos_parent) if f.present]
    for f in files:
        if f.source is None:
            print(f"{Colors.WARNING}Warning: {f.file.templates} not found in Broforce-Templates or bt's templates, "
                  f"so {f.target} was not compared{Colors.ENDC}")
        elif f.differs:
            fix = f.fix if f.status == sync.NEWER else f"{f.fix} (run in {repo_path})"
            print(f"{Colors.WARNING}Warning: {f.target} differs and was left unchanged: {f.message}{Colors.ENDC}")
            print(f"{Colors.CYAN}    {ARROW} {fix}{Colors.ENDC}")
    if all(f.status == sync.UNCHANGED for f in files):
        print(f"{Colors.BLUE}Shared build files already up-to-date{Colors.ENDC}")


@dataclass
class SeedResult:
    """The repo-relative files _seed_build_system wrote, and those it left because they existed."""
    written: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)


def _normalize_game_path(path: str) -> str:
    if is_wsl() and re.match(r'^[A-Za-z]:[\\/]', path):
        return path.replace('\\', '/')
    return build_path(os.path.abspath(os.path.expanduser(path)).replace('\\', '/'))


def _default_profile_game_path() -> Optional[str]:
    umm = r2modman.standard_root() / 'profiles' / r2modman.DEFAULT_PROFILE / 'UMM'
    return build_path(umm.as_posix()) if umm.is_dir() else None


def _game_path_for_props(game_path: Optional[str], ask: bool) -> Optional[str]:
    """BroforcePath for a new LocalBroforcePath.props: game_path, else the Default profile's UMM folder,
    else with ask the user's answer, else None."""
    if game_path:
        return _normalize_game_path(game_path)
    found = _default_profile_game_path()
    if found or not ask:
        return found
    answer = prompts.text(
        "Broforce game folder for BroforcePath (an r2modman profile's UMM folder):",
        "Run bt install UMM-UMM to create r2modman's Default profile, or pass --game-path <the game's UMM folder>.")
    if answer is None:
        raise typer.Exit()
    if not answer.strip():
        print(f"{Colors.FAIL}Error: The game folder cannot be empty.{Colors.ENDC}")
        raise typer.Exit(1)
    return _normalize_game_path(answer.strip())


def _local_props_text(repo_path: str, broforce_path: str, template_dir: str, repos_parent: str) -> str:
    """The LocalBroforcePath.props to write, made from the synced example; exits 1 when the example is unusable."""
    example_rel = next(f.templates for f in sync.SYNCED_FILES if f.consumer == 'LocalBroforcePath.example.props')
    source = _shared_build_file_source(example_rel, template_dir, repos_parent)
    if source is None:
        print(f"{Colors.FAIL}Error: {example_rel} not found in Broforce-Templates or bt's templates, "
              f"so {LOCAL_PROPS_NAME} can't be written{Colors.ENDC}")
        raise typer.Exit(1)
    with open(source, encoding='utf-8-sig') as f:
        example = f.read()
    try:
        libs_repo = None if own_libs_dir(repo_path) else sibling_libs_repo(repo_path)
        return local_props_text(example, broforce_path, libs_repo)
    except TemplateAnchorError as e:
        print(f"{Colors.FAIL}Error: {source} has no {e.anchor} line to set, so {LOCAL_PROPS_NAME} "
              f"can't be written{Colors.ENDC}")
        raise typer.Exit(1)


def _license_entry(repo_path: str) -> Optional[str]:
    """The first entry at the repo's root, file or folder, named like a license; None when there is none."""
    return next((name for name in sorted(os.listdir(repo_path))
                 if name.lower().startswith(_LICENSE_NAME_PREFIXES)), None)


def _other_author(repo_path: str) -> Optional[str]:
    """An author of a commit reachable from HEAD matching neither git's user.name nor user.email, or None when
    every commit is the user's or repo_path isn't the top level of a git repo."""
    def git(*args: str) -> Optional[str]:
        return git_output(repo_path, *args)

    def normalized(path: str) -> str:
        return os.path.normcase(os.path.realpath(path))

    toplevel = git('rev-parse', '--show-toplevel')
    if toplevel is None or normalized(toplevel.strip()) != normalized(repo_path):
        return None
    name = (git('config', 'user.name') or '').strip().casefold()
    email = (git('config', 'user.email') or '').strip().casefold()
    for line in (git('log', '--no-show-signature', '--format=%an%x00%ae') or '').splitlines():
        author, _, author_email = line.partition('\0')
        if not ((name and author.casefold() == name) or (email and author_email.casefold() == email)):
            return author
    return None


def _write_license(repo_path: str, other_author: Optional[str]) -> bool:
    """Write the bundled GPL-3.0 text as repo_path's LICENSE, or with other_author say why none is written;
    return whether it was written."""
    if other_author is not None:
        print(f"{Colors.WARNING}No {LICENSE_NAME} written: {repo_path} has commits by {other_author}, "
              f"so its code isn't all yours to license.{Colors.ENDC}")
        return False
    copy_file(LICENSE_TEXT, os.path.join(repo_path, LICENSE_NAME))
    print(f"{Colors.GREEN}Created {LICENSE_NAME} ({DEFAULT_LICENSE_ID}){Colors.ENDC}")
    return True


def _seed_build_system(repo_path: str, repo_name: str, template_dir: str, repos_parent: str,
                       game_path: Optional[str] = None, ask_game_path: bool = False,
                       write_license: bool = False) -> SeedResult:
    """Seed a repo with the synced files, a Makefile, the default .gitignore lines, LocalBroforcePath.props,
    and with write_license the GPL-3.0 LICENSE when the repo has no license file and no other author's commits.

    The props are written only when a BroforcePath is found: game_path, the Default profile, or with
    ask_game_path the user's answer. No existing file is overwritten.
    """
    result = SeedResult()
    props_path = os.path.join(repo_path, LOCAL_PROPS_NAME)
    broforce_path = None if os.path.exists(props_path) else _game_path_for_props(game_path, ask_game_path)
    props_text = None
    if broforce_path:
        props_text = _local_props_text(repo_path, broforce_path, template_dir, repos_parent)

    scripts_dir = os.path.join(repo_path, 'Scripts')
    if not os.path.exists(scripts_dir):
        os.makedirs(scripts_dir)
        print(f"{Colors.GREEN}Created Scripts directory: {scripts_dir}{Colors.ENDC}")

    for synced in sync.SYNCED_FILES:
        dest = os.path.join(repo_path, *synced.consumer.split('/'))
        if os.path.exists(dest):
            result.kept.append(synced.consumer)
            continue
        source = _shared_build_file_source(synced.templates, template_dir, repos_parent)
        if source is None:
            print(f"{Colors.WARNING}Warning: {synced.templates} not found in template repo{Colors.ENDC}")
            continue
        copy_file(source, dest)
        result.written.append(synced.consumer)
        print(f"{Colors.GREEN}Copied {synced.consumer} to output repository{Colors.ENDC}")

    makefile = os.path.join(repo_path, 'Makefile')
    if os.path.exists(makefile):
        result.kept.append('Makefile')
    else:
        with open(makefile, 'w', encoding='utf-8') as f:
            f.write(f"PROJECT_NAME := {repo_name}\nAUTO_DISCOVER := 1\n\ninclude Scripts/Makefile.common\n")
        result.written.append('Makefile')
        print(f"{Colors.GREEN}Created Makefile (auto-discover mode){Colors.ENDC}")

    gitignore_existed = os.path.exists(os.path.join(repo_path, '.gitignore'))
    added = write_default_gitignore(repo_path)
    if not gitignore_existed:
        result.written.append('.gitignore')
        print(f"{Colors.GREEN}Created .gitignore{Colors.ENDC}")
    elif added:
        result.written.append(f".gitignore (added {', '.join(added)})")
        print(f"{Colors.GREEN}Added {', '.join(added)} to .gitignore{Colors.ENDC}")
    else:
        result.kept.append('.gitignore')

    if os.path.exists(props_path):
        result.kept.append(LOCAL_PROPS_NAME)
    elif props_text:
        with open(props_path, 'x', encoding='utf-8', newline='\n') as f:
            f.write(props_text)
        result.written.append(LOCAL_PROPS_NAME)
        print(f"{Colors.GREEN}Wrote {LOCAL_PROPS_NAME} with BroforcePath {broforce_path}{Colors.ENDC}")
        lib_path = resolve_build_props(scripts_dir).get('LibPath')
        if not lib_path or not os.path.isdir(local_path(lib_path)):
            print(f"{Colors.WARNING}Warning: LibPath {lib_path} does not exist, so the build will warn BRO0003. "
                  f"Clone BroforceMods beside this repo, or set LibPath in {LOCAL_PROPS_NAME} to the libs folder "
                  f"of a BroforceMods or Broforce-Templates clone.{Colors.ENDC}")

    if write_license:
        existing_license = _license_entry(repo_path)
        if existing_license:
            result.kept.append(existing_license)
        elif _write_license(repo_path, _other_author(repo_path)):
            result.written.append(LICENSE_NAME)

    print(f"{Colors.CYAN}Run bt doctor in {repo_path} to check that it is set up to build.{Colors.ENDC}")
    return result


def _print_next_steps(output_repo_path: str, name: str, template_type: str, type_info: dict,
                      thunderstore_done: bool) -> None:
    steps = []
    if type_info["has_code"]:
        build = resolve_build_props(os.path.join(output_repo_path, 'Scripts'))
        if not build.props_files:
            steps.append(f'Write {LOCAL_PROPS_NAME}: bt init-repo {shell_quote(output_repo_path)} --game-path <the game\'s UMM folder>, '
                         f'or run bt install UMM-UMM first and bt init-repo finds its profile')
        packages = dict(CSPROJ_LIBRARY_DEPENDENCIES)
        referenced = referenced_libraries(os.path.join(output_repo_path, name))
        for library, minimum in type_info.get("min_library_versions", {}).items():
            if library not in referenced:
                continue
            dll = local_path(build.get(f'{library}Path') or '')
            version = doctor.installed_version(dll)[0] if os.path.isfile(dll) else None
            if version is not None and compare_versions(version, minimum) >= 0:
                continue
            if version is not None:
                print(f"{Colors.WARNING}Warning: {library} {version} at {dll} is below {minimum}, the minimum the "
                      f"{template_type} builds against{Colors.ENDC}")
            package = '-'.join(THUNDERSTORE_PACKAGES[packages[library]])
            disabled = r2modman.disabled_in(build.get('BroforcePath') or '', package)
            if disabled:
                steps.append(f"Enable {package} in r2modman's {disabled.name} profile: the {template_type} builds "
                             f"against {library} {minimum} or later")
            else:
                steps.append(f"Install {library} {minimum} or later, which the {template_type} builds against: "
                             f"bt install {package}")
        csproj = '/'.join([name, name, f"{name}.csproj"])
        has_makefile = os.path.isfile(os.path.join(output_repo_path, 'Makefile'))
        if is_windows():
            target = _make_target_name(name)
            msbuild = f'build with msbuild -restore {shell_quote(csproj)} from a Developer PowerShell for VS'
            routes = (f'{msbuild}, or from Git Bash run make {target} with msbuild on PATH' if has_makefile
                      else f'or {msbuild}')
            steps.append(f'Build it in {output_repo_path}: open {name}/{name}.sln in Visual Studio, {routes}')
            make = f', or from Git Bash with make {target} MSBUILD="dotnet msbuild -restore"' if has_makefile else ''
            steps.append(f'With only the .NET SDK, build it in {output_repo_path} with dotnet build {shell_quote(csproj)}{make}')
        elif has_makefile:
            steps.append(f"Build it: make {_make_target_name(name)} in {output_repo_path}")
        else:
            steps.append(f'Build it: msbuild {shell_quote(csproj)} in {output_repo_path}')
        steps.append(f"The build installs it into BroforcePath; launch Broforce to test your {template_type}")
    elif template_type == "json-bro":
        pngs = ", ".join(type_info["placeholder_files"])
        steps.append(f"Edit {_csharp_identifier(name, '')}.json to set the bro's preset, parameters and cutscene")
        steps.append(f"Replace the placeholder sprites ({pngs}) with your own")
        steps.append("There is nothing to build. Install BroMakerLib, which loads the bro: bt install BroMaker-BroMaker")
    else:
        steps.append("Edit the .fa.json file to set the Wearer and sprite")
        steps.append("Replace placeholder.png with your sprite")
    if not thunderstore_done:
        steps.append(f'Run bt init-thunderstore {shell_quote(name)} when ready to publish')

    print(f"\n{Colors.CYAN}Next steps:{Colors.ENDC}")
    for number, step in enumerate(steps, 1):
        print(f"  {number}. {step}")


@exit_on_os_error()
def do_create_project(
    template_type: Optional[str],
    name: Optional[str],
    author: Optional[str],
    output_repo: Optional[str],
    non_interactive: bool = False,
    no_thunderstore: bool = False,
    with_rocketlib: bool = False,
    game_path: Optional[str] = None,
    no_license: bool = False,
) -> None:
    """Create a new project from templates."""
    template_dir = get_templates_dir()
    repos_parent = _repos_parent()

    # Collect missing required values for non-interactive mode
    missing: list[tuple[str, str]] = []

    if output_repo:
        output_repo_name = repo_entry(repos_parent, output_repo)
        print(f"{Colors.BLUE}Using output repository: {output_repo_name}{Colors.ENDC}")
    else:
        current_repo = detect_current_repo(repos_parent)

        if non_interactive:
            if current_repo:
                output_repo_name = current_repo
                print(f"{Colors.BLUE}Using output repository: {output_repo_name}{Colors.ENDC}")
            else:
                missing.append(("--output-repo / -o", "Target repository"))
                output_repo_name = ""
        else:
            configured_repos = get_configured_repos()

            choices = []

            if current_repo:
                choices.append(f"{current_repo} (current directory)")

            for repo in configured_repos:
                if repo != current_repo:
                    choices.append(repo)

            choices.append("Enter another repository name...")

            repo_hint = "Pass -o/--output-repo with a repo name or path."
            selection = prompts.select("Select output repository:", choices, repo_hint)

            if not selection:
                raise typer.Exit()

            if selection == "Enter another repository name...":
                output_repo_name = prompts.text("Enter repository name or path:", repo_hint)
                if output_repo_name is None:
                    raise typer.Exit()
                if not output_repo_name:
                    print(f"{Colors.FAIL}Error: Repository name cannot be empty.{Colors.ENDC}")
                    raise typer.Exit(1)
                output_repo_name = repo_entry(repos_parent, output_repo_name)
            elif selection.endswith(" (current directory)"):
                output_repo_name = current_repo
            else:
                output_repo_name = selection

            print(f"{Colors.BLUE}Using output repository: {output_repo_name}{Colors.ENDC}")

    if template_type:
        pass
    elif non_interactive:
        missing.append(("--type / -t", f"Project type ({', '.join(get_type_names())})"))
    else:
        type_choices = [
            prompts.Choice(
                title=info["display_name"],
                value=type_key,
                shortcut_key=info["display_name"][0].lower(),
            )
            for type_key, info in PROJECT_TYPES.items()
        ]
        choice = prompts.select("What would you like to create?", type_choices,
                                f"Pass -t/--type ({', '.join(get_type_names())}).", use_shortcuts=True)

        if not choice:
            raise typer.Exit()

        template_type = choice

    type_info = PROJECT_TYPES.get(template_type) if template_type else None
    if template_type and not type_info:
        print(f"{Colors.FAIL}Error: Invalid project type '{template_type}'{Colors.ENDC}")
        print(f"Valid types: {', '.join(get_type_names())}")
        raise typer.Exit(1)
    if type_info:
        source_template_name = type_info["template_dir_name"]
    else:
        source_template_name = ""

    templatePath = os.path.join(template_dir, source_template_name)
    output_repo_path = os.path.join(repos_parent, output_repo_name)

    if not os.path.exists(output_repo_path):
        print(f"{Colors.FAIL}Error: Output repository does not exist: {output_repo_path}{Colors.ENDC}")
        print(f"{Colors.WARNING}Create it with bt init-repo {shell_quote(output_repo_path)}, "
              f"or pass -o an existing repo's name or path.{Colors.ENDC}")
        raise typer.Exit(1)

    def release_folder_for(candidate: str) -> str:
        return Project(candidate, output_repo_name, candidate, repos_parent).get_releases_path(create=True)

    if not os.path.exists(templatePath):
        print(f"{Colors.FAIL}Error: Template directory not found: {templatePath}{Colors.ENDC}")
        print(f"Update the Broforce-Templates checkout at {template_dir}, or reinstall bt.")
        raise typer.Exit(1)

    projects_list_mode = _makefile_uses_projects_list(output_repo_path)

    def _name_conflicts(candidate: str) -> list[str]:
        """Return why this name can't be used, or []."""
        if not _PROJECT_NAME_RE.match(candidate) or candidate.endswith('.'):
            return ["names may contain only letters, digits, spaces and . _ -, "
                    "must start with a letter or digit, and must not end with '.'"]
        conflicts = []
        project_path = os.path.join(output_repo_path, candidate)
        release_path = release_folder_for(candidate)
        if os.path.exists(project_path):
            conflicts.append(f"project directory already exists: {project_path}")
        if os.path.exists(release_path):
            conflicts.append(f"release directory already exists: {release_path}")
        target = _make_target_name(candidate)
        for existing in sorted(os.listdir(output_repo_path)):
            if (existing != candidate and _make_target_name(existing) == target
                    and os.path.isdir(os.path.join(output_repo_path, existing))):
                conflicts.append(f"'{existing}' already has the make target '{target}'")
        if target in _MAKEFILE_COMMON_TARGETS:
            conflicts.append(f"'{target}' is a Makefile.common target")
        if projects_list_mode and ' ' in candidate:
            conflicts.append("this repo's Makefile lists projects in PROJECTS, which can't hold paths with spaces")
        return conflicts

    def _print_name_error(candidate: str, conflicts: list[str]) -> None:
        print(f"{Colors.FAIL}Error: can't create '{candidate}':{Colors.ENDC}")
        for c in conflicts:
            print(f"{Colors.FAIL}  - {c}{Colors.ENDC}")

    if name:
        newName = name.strip()
        if not newName:
            print(f"{Colors.FAIL}Error: Name cannot be empty.{Colors.ENDC}")
            raise typer.Exit(1)
        conflicts = _name_conflicts(newName)
        if conflicts:
            _print_name_error(newName, conflicts)
            raise typer.Exit(1)
    elif non_interactive:
        missing.append(("--name / -n", "Project name"))
        newName = ""
    else:
        while True:
            answer = prompts.text(f"Enter {template_type} name:", "Pass -n/--name.")
            if answer is None:
                raise typer.Exit()
            candidate = answer.strip()
            if not candidate:
                print(f"{Colors.FAIL}Error: Name cannot be empty.{Colors.ENDC}")
                continue
            conflicts = _name_conflicts(candidate)
            if conflicts:
                _print_name_error(candidate, conflicts)
                continue
            newName = candidate
            break

    newNameWithUnderscore = _csharp_identifier(newName, '_')
    newNameNoSpaces = _csharp_identifier(newName, '')

    if author:
        authorName = author
    else:
        default_author = get_defaults().get('namespace', '')
        if non_interactive:
            if default_author:
                authorName = default_author
            else:
                missing.append(("--author / -a", "Author name"))
                authorName = ""
        else:
            author_hint = "Pass -a/--author" + (", or -y to use the configured default." if default_author else ".")
            authorName = prompts.text("Enter author name:", author_hint, default=default_author)
            if authorName is None:
                raise typer.Exit()
            if not authorName:
                print(f"{Colors.FAIL}Error: Author name cannot be empty.{Colors.ENDC}")
                raise typer.Exit(1)

    # Check for missing required values in non-interactive mode
    check_missing_required(missing)

    # Optional: add RocketLib dependency for mods
    if not with_rocketlib and not non_interactive and template_type == "mod":
        with_rocketlib = prompts.confirm("Add RocketLib dependency?",
                                         "Pass -r/--with-rocketlib to add it, or -y to leave it out.", default=False)
        if with_rocketlib is None:
            raise typer.Exit()

    setup_thunderstore = False
    if not no_thunderstore and not non_interactive:
        setup_thunderstore = prompts.confirm("Set up Thunderstore metadata now?",
                                             "Pass --no-thunderstore or -y to skip it.", default=True)
        if setup_thunderstore is None:
            raise typer.Exit()

    newReleaseFolder = release_folder_for(newName)
    newRepoPath = os.path.join(output_repo_path, newName)

    if type_info:
        absent = missing_anchors(templatePath, get_required_anchors(type_info, with_rocketlib),
                                 type_info["file_patterns"])
        if absent:
            fail_on_missing_anchors(source_template_name, absent)
    if setup_thunderstore:
        check_readme_anchors(template_dir)

    seeded = False
    if type_info and type_info["has_code"] and os.path.realpath(output_repo_path) != os.path.realpath(template_dir):
        if not os.path.exists(os.path.join(output_repo_path, 'Scripts', 'BroforceModBuild.targets')):
            _seed_build_system(output_repo_path, os.path.basename(repo_name_of(output_repo_name)),
                               str(template_dir), repos_parent, game_path)
            seeded = True
        else:
            _warn_build_file_drift(output_repo_path, str(template_dir), repos_parent)

        if ensure_local_props_ignored(output_repo_path):
            print(f"{Colors.GREEN}Added {LOCAL_PROPS_NAME} to {os.path.join(output_repo_path, '.gitignore')}{Colors.ENDC}")

    if game_path and not seeded:
        print(f"{Colors.WARNING}Note: --game-path applies only to a repo new to the build system, so it was "
              f"not used here.{Colors.ENDC}")
        if not resolve_build_props(os.path.join(output_repo_path, 'Scripts')).props_files:
            print(f'{Colors.CYAN}To write {LOCAL_PROPS_NAME} here: bt init-repo {shell_quote(output_repo_path)} '
                  f'--game-path <the game\'s UMM folder>{Colors.ENDC}')

    write_license = not no_license and _license_entry(output_repo_path) is None
    license_author = _other_author(output_repo_path) if write_license else None

    try:
        os.makedirs(newReleaseFolder, exist_ok=True)
        copy_template(templatePath, newRepoPath,
                      [(source_template_name, newName), (type_info["class_prefix"], newNameNoSpaces)])

        fileTypes = type_info["file_patterns"]

        for fileType in fileTypes:
            find_replace(newRepoPath, source_template_name, newName, fileType)
            find_replace(newRepoPath, source_template_name.replace(' ', '_'), newNameWithUnderscore, fileType)
            find_replace(newRepoPath, type_info["class_prefix"], newNameNoSpaces, fileType)

            find_replace(newRepoPath, "AUTHOR_NAME", json.dumps(authorName, ensure_ascii=False)[1:-1], fileType)

        if type_info["has_code"]:
            regenerate_guids(newRepoPath)

        if with_rocketlib and type_info["has_code"]:
            csproj_path = None
            for root, dirs, files in os.walk(newRepoPath):
                for f in files:
                    if f.endswith('.csproj'):
                        csproj_path = os.path.join(root, f)
                        break
                if csproj_path:
                    break
            if csproj_path:
                if add_rocketlib_reference(csproj_path):
                    print(f"{Colors.GREEN}Added RocketLib reference{Colors.ENDC}")
                else:
                    print(f"{Colors.BLUE}The csproj already references RocketLib, so none was added{Colors.ENDC}")

        changelogPath = os.path.join(newReleaseFolder, 'Changelog.md')
        changelogContent = '''## v1.0.0 (unreleased)
- Initial release
'''

        with open(changelogPath, 'w', encoding='utf-8') as changelogFile:
            changelogFile.write(changelogContent)

        if write_license:
            _write_license(output_repo_path, license_author)

        print(f"\n{Colors.GREEN}{Colors.BOLD}Success! Created new {template_type} '{newName}'{Colors.ENDC}")
        if output_repo:
            print(f"{Colors.CYAN}Output repository:{Colors.ENDC} {output_repo_name}")
        print(f"{Colors.CYAN}Source files:{Colors.ENDC} {newRepoPath}")
        print(f"{Colors.CYAN}Releases folder:{Colors.ENDC} {newReleaseFolder}")
        if projects_list_mode and type_info["has_code"]:
            csproj_rel = '/'.join([newName, newName, f"{newName}.csproj"])
            print(f"\n{Colors.WARNING}This repo's Makefile builds only the projects in PROJECTS. Add:{Colors.ENDC}")
            print(f"  {_make_target_name(newName)}={csproj_rel}")
        if not any(same_repo_entry(repos_parent, r, repo_name_of(output_repo_name)) for r in get_configured_repos()):
            print(f"\n{Colors.CYAN}{repo_name_of(output_repo_name)} is not in bt's configured repos. To find its "
                  f"projects from any folder: bt config add-repo {shell_quote(os.path.abspath(os.path.join(repos_parent, repo_name_of(output_repo_name))))}{Colors.ENDC}")

        if setup_thunderstore:
            print()
            new_project = Project(
                name=newName,
                repo=output_repo_name,
                subdir=newName,
                repos_parent=repos_parent,
                project_type=template_type,
            )
            do_init_thunderstore(new_project)

        _print_next_steps(output_repo_path, newName, template_type, type_info, setup_thunderstore)

    except (SystemExit, typer.Exit):
        raise
    except Exception as e:
        if os.path.exists(newReleaseFolder):
            shutil.rmtree(newReleaseFolder)
        if os.path.exists(newRepoPath):
            shutil.rmtree(newRepoPath)
        if isinstance(e, OSError):
            raise
        if isinstance(e, TemplateAnchorError):
            fail_on_missing_anchors(source_template_name, [e.anchor])
        print(f"{Colors.FAIL}Error: Failed during file processing: {_error_text(e)}{Colors.ENDC}")
        import traceback
        traceback.print_exc()
        raise typer.Exit(1)


def _select_changelog_project(repos_parent: str, all_repos: bool, non_interactive: bool,
                              usage: str) -> tuple[Project, str]:
    repos, is_single_repo = get_repos_to_search(repos_parent, all_repos)
    if not repos:
        _fail_no_repos()

    candidates = []
    for p in find_projects(repos_parent, repos):
        changelog_path = p.get_changelog_path()
        if changelog_path:
            candidates.append((p, changelog_path))
    if not candidates:
        print(f"{Colors.FAIL}Error: No projects with a changelog found.{Colors.ENDC}")
        raise typer.Exit(1)

    if len(candidates) == 1 and _searched_repos_hold_one_project(repos_parent, repos):
        print(f"{Colors.CYAN}Using project: {candidates[0][0].name}{Colors.ENDC}")
        return candidates[0]

    if non_interactive:
        print(f"{Colors.FAIL}Error: Non-interactive mode requires a project name argument.{Colors.ENDC}")
        print(f"Usage: {usage}")
        print(f"\nAvailable projects:")
        for p, _ in candidates:
            print(f"  - {p.name}")
        raise typer.Exit(1)

    choices = []
    by_display: dict[str, tuple[Project, str]] = {}
    unreleased_set = set()
    for p, changelog_path in candidates:
        display = p.name if is_single_repo else f"{p.name} ({p.repo})"
        if has_unreleased_version(changelog_path)[0]:
            display += " *"
            unreleased_set.add(display)
        choices.append(display)
        by_display[display] = (p, changelog_path)
    choices.sort(key=lambda x: (x not in unreleased_set, x))

    names = ', '.join(p.name for p, _ in candidates)
    selection = prompts.select("Select project (* = unreleased):", choices,
                               f"Pass the project name: {usage} ({names}).")
    if not selection:
        raise typer.Exit()
    return by_display[selection]


def _changelog_of(project: Project) -> str:
    changelog_path = project.get_changelog_path()
    if changelog_path:
        return changelog_path
    print(f"{Colors.FAIL}Error: No changelog found for '{project.name}'{Colors.ENDC}")
    if project.has_thunderstore_metadata:
        print(f"Create Changelog.md in {project.get_releases_path()} with a header like: ## v1.0.0 (unreleased)")
    else:
        print(f'Run: bt init-thunderstore {shell_quote(project.name)} (it creates Changelog.md)')
    raise typer.Exit(1)


def _open_in_editor(path: str) -> None:
    fallback = 'notepad' if is_windows() else 'nano'
    editor = os.environ.get('EDITOR', os.environ.get('VISUAL', fallback))
    print(f"{Colors.CYAN}Opening {path} in {editor}...{Colors.ENDC}")
    command = _split_editor(editor, fallback) + [path]
    try:
        subprocess.run(command, check=True)
    except FileNotFoundError:
        print(f"{Colors.FAIL}Error: Editor '{command[0]}' not found{Colors.ENDC}")
        print(f"Set the EDITOR environment variable to your preferred editor")
        raise typer.Exit(1)
    except subprocess.CalledProcessError as e:
        print(f"{Colors.FAIL}Error: Editor exited with code {e.returncode}{Colors.ENDC}")
        raise typer.Exit(1)
    except OSError as e:
        # Windows reports a program it can't start without naming it
        if e.filename is None:
            e.filename = command[0]
        raise


def _require_menu_terminal(ctx: typer.Context, command: str) -> None:
    names = [n for n in ctx.command.list_commands(ctx) if not ctx.command.get_command(ctx, n).hidden]
    prompts.require_terminal(f"{command} with no command opens a menu that",
                             f"Run one of its commands: {', '.join(names)} ('{command} --help' describes them).")


def _version_callback(value: bool):
    if value:
        print(f"broforce-tools {__version__}")
        raise typer.Exit()


@app.callback(invoke_without_command=True)
def main_callback(
    ctx: typer.Context,
    version: bool = typer.Option(False, "--version", callback=_version_callback, is_eager=True, help="Show version"),
    clear_cache_flag: bool = typer.Option(False, "--clear-cache", help="Clear dependency version cache"),
):
    """Tool for creating Broforce mods and packaging for Thunderstore."""
    init_colors()

    if clear_cache_flag:
        cache_file = get_cache_file()
        if cache_file.exists():
            if clear_cache():
                print(f"{Colors.GREEN}Dependency cache cleared: {cache_file}{Colors.ENDC}")
                print(f"{Colors.WARNING}It was also the offline copy: until 'bt deps --refresh' reaches "
                      f"Thunderstore, commands that need dependency versions fail.{Colors.ENDC}")
            else:
                print(f"{Colors.FAIL}Error clearing cache{Colors.ENDC}")
                raise typer.Exit(1)
        else:
            print(f"{Colors.BLUE}Cache file does not exist: {cache_file}{Colors.ENDC}")
        raise typer.Exit()

    if ctx.invoked_subcommand is not None:
        return

    _require_menu_terminal(ctx, "bt")

    print(f"{Colors.HEADER}Broforce Mod Tools{Colors.ENDC}\n")

    types_label = ' / '.join(get_type_names())
    menu_hint = "Run a bt command instead (bt --help lists them)."
    choice = prompts.select(
        "What would you like to do?",
        [
            prompts.Choice(title="Init repo   set up a repo for the build system", value="init-repo", shortcut_key="r"),
            prompts.Choice(title="Doctor      check the repo is set up to build", value="doctor", shortcut_key="o"),
            prompts.Choice(title="Build files update the repo's shared build files", value="update-build-files", shortcut_key="b"),
            prompts.Choice(title=f"Create      new {types_label} project", value="create", shortcut_key="c"),
            prompts.Choice(title="List        list every project", value="list", shortcut_key="t"),
            prompts.Choice(title="Init        set up Thunderstore metadata", value="init", shortcut_key="i"),
            prompts.Choice(title="Package     build Thunderstore ZIP", value="package", shortcut_key="p"),
            prompts.Choice(title="Unreleased  list/package unreleased projects", value="unreleased", shortcut_key="u"),
            prompts.Choice(title="Changelog   add/show/edit changelog entries", value="changelog", shortcut_key="l"),
            prompts.Choice(title="Search      find Broforce packages on Thunderstore", value="search", shortcut_key="s"),
            prompts.Choice(title="Install     install a package into an r2modman profile", value="install", shortcut_key="n"),
            prompts.Choice(title="Deps        show dependency versions", value="deps", shortcut_key="d"),
            prompts.Choice(title="Log         show or follow the UMM log", value="log", shortcut_key="v"),
            prompts.Choice(title="Config      view or edit configuration", value="config", shortcut_key="g"),
            prompts.Choice(title="Help", value="help", shortcut_key="h"),
        ],
        menu_hint,
        use_shortcuts=True,
    )

    if not choice:
        raise typer.Exit()

    if choice == "help":
        print(ctx.get_help())
        raise typer.Exit()
    elif choice == "init-repo":
        _menu_init_repo()
    elif choice == "doctor":
        doctor_cmd(json_output=False)
    elif choice == "update-build-files":
        _menu_update_build_files()
    elif choice == "create":
        do_create_project(None, None, None, None)
    elif choice == "list":
        list_projects(all_repos=False, json_output=False)
    elif choice == "init":
        selected = select_projects_interactive(_repos_parent(), 'init', use_all_repos=False)
        if not selected:
            raise typer.Exit()
        _run_batch(selected, do_init_thunderstore)
    elif choice == "package":
        selected = select_projects_interactive(_repos_parent(), 'package', use_all_repos=False)
        if not selected:
            raise typer.Exit()
        _run_batch(selected, do_package)
    elif choice == "unreleased":
        unreleased(all_repos=False, non_interactive=False, package_all=False, package=None,
                   allow_outdated_changelog=False, overwrite=False, update_deps=None,
                   add_missing_deps=None, keep_unreleased=False, json_output=False)
    elif choice == "changelog":
        sub = prompts.select(
            "Changelog action:",
            [
                prompts.Choice(title="Add     new entry to unreleased version", value="add", shortcut_key="a"),
                prompts.Choice(title="Show    current entries", value="show", shortcut_key="s"),
                prompts.Choice(title="Edit    open in editor", value="edit", shortcut_key="e"),
            ],
            "Run bt changelog add, show or edit instead.",
            use_shortcuts=True,
        )
        if not sub:
            raise typer.Exit()
        if sub == "add":
            message = prompts.text("Enter changelog entry:", 'Run: bt changelog add "<project>" "<message>".')
            if not message:
                raise typer.Exit()
            changelog_add(arg1=message, arg2=None, all_repos=False, non_interactive=False)
        elif sub == "show":
            changelog_show(project_name=None, all_repos=False, non_interactive=False)
        elif sub == "edit":
            changelog_edit(project_name=None, all_repos=False, non_interactive=False)
    elif choice == "search":
        _menu_search()
    elif choice == "install":
        _menu_install()
    elif choice == "deps":
        deps(refresh=False, json_output=False)
    elif choice == "log":
        _menu_log()
    elif choice == "config":
        _interactive_config(_optional_repos_parent())


def _ask(answer):
    """The answer of a prompt, exiting when it was canceled."""
    if answer is None:
        raise typer.Exit()
    return answer


def _menu_init_repo() -> None:
    path = _ask(prompts.text("Repo folder:", "Run: bt init-repo [<path>].", default=os.getcwd()))
    init_repo(path=path.strip() or None, game_path=None, no_license=False)


def _menu_update_build_files() -> None:
    if _ask(prompts.confirm("Show what would change first (dry run)?",
                            "Run: bt update-build-files --dry-run.", default=True)):
        update_build_files(dry_run=True, force=False, overwrite=False)
    if _ask(prompts.confirm("Update the build files?", "Run: bt update-build-files.", default=True)):
        update_build_files(dry_run=False, force=False, overwrite=False)


def _menu_search() -> None:
    text = _ask(prompts.text("Search text (empty lists every package):", 'Run: bt search ["<text>"].'))
    search(text=text.strip() or None, json_output=False)


def _menu_install() -> None:
    names = [entry["name"] for entry in _search_entries(None) if entry["name"]]
    name = _ask(prompts.autocomplete("Package to install (Owner-Name):", names, "Run: bt install <Owner-Name>."))
    if not name.strip():
        raise typer.Exit()
    install(package_name=name.strip(), version=None, profile=None)


def _menu_log() -> None:
    follow = _ask(prompts.confirm("Follow the log until Ctrl-C?", "Run: bt log, or bt log -f to follow.",
                                  default=False))
    mod = _ask(prompts.text("Mod Id to show (empty for every line):",
                            "Run: bt log --mod <Id>, or without --mod for every line."))
    log_cmd(profile=None, tail=None, mod=mod.strip() or None, follow=follow)


@app.command("__complete", hidden=True)
def complete_helper(
    mode: str = typer.Argument(..., help="Completion list to emit: repos, init, or package"),
):
    """Emit shell-completion candidates, one per line."""
    from .completion_helper import emit_completions
    emit_completions(mode)


@app.command()
def create(
    type: Optional[str] = typer.Option(None, "-t", "--type", help=f"Project type: {', '.join(get_type_names())}", autocompletion=_complete_project_type),
    name: Optional[str] = typer.Option(None, "-n", "--name", help="Project name", autocompletion=_complete_none),
    author: Optional[str] = typer.Option(None, "-a", "--author", help="Author name", autocompletion=_complete_none),
    output_repo: Optional[str] = typer.Option(None, "-o", "--output-repo", help="Target repository", autocompletion=_complete_repos),
    non_interactive: bool = typer.Option(False, "-y", "--non-interactive", help="Fail instead of prompting for input"),
    no_thunderstore: bool = typer.Option(False, "--no-thunderstore", help="Skip Thunderstore metadata setup"),
    with_rocketlib: bool = typer.Option(False, "--with-rocketlib", "-r", help="Add RocketLib dependency"),
    game_path: Optional[str] = typer.Option(None, "--game-path", help="BroforcePath for the LocalBroforcePath.props a repo new to the build system gets: the game's UMM folder (default: r2modman's Default profile, when it exists)"),
    no_license: bool = typer.Option(False, "--no-license", help=NO_LICENSE_HELP),
):
    """Create a new project from templates, giving a repo with no license file and no other author's commits the GPL-3.0 LICENSE."""
    init_colors()
    do_create_project(type, name, author, output_repo, non_interactive, no_thunderstore, with_rocketlib, game_path,
                      no_license)


@app.command("init-thunderstore")
@exit_on_os_error()
def init_thunderstore_cmd(
    project_name: Optional[str] = typer.Argument(None, help="Project name (optional)", autocompletion=_complete_project_names_without_metadata),
    all_repos: bool = typer.Option(False, "--all-repos", help="Show projects from all configured repos"),
    non_interactive: bool = typer.Option(False, "-y", "--non-interactive", help="Fail instead of prompting for input"),
    namespace: Optional[str] = typer.Option(None, "-n", "--namespace", help="Thunderstore namespace/author", autocompletion=_complete_none),
    description: Optional[str] = typer.Option(None, "-d", "--description", help="Package description (max 250 chars)", autocompletion=_complete_none),
    website_url: Optional[str] = typer.Option(None, "-w", "--website-url", help="Website/GitHub URL", autocompletion=_complete_none),
    package_name: Optional[str] = typer.Option(None, "-p", "--package-name", help="Override package name", autocompletion=_complete_none),
):
    """Initialize Thunderstore metadata for an existing project."""
    init_colors()
    repos_parent = _repos_parent()

    # In non-interactive mode, project_name is required
    if non_interactive and not project_name:
        print(f"{Colors.FAIL}Error: Non-interactive mode requires a project name argument.{Colors.ENDC}")
        raise typer.Exit(1)

    if project_name:
        project = _find_named_project(repos_parent, project_name)
        do_init_thunderstore(
            project,
            namespace=namespace,
            description=description,
            website_url=website_url,
            package_name_override=package_name,
            non_interactive=non_interactive,
        )
    else:
        selected = select_projects_interactive(repos_parent, 'init', use_all_repos=all_repos)
        if not selected:
            raise typer.Exit()
        _run_batch(
            selected, do_init_thunderstore,
            namespace=namespace,
            description=description,
            website_url=website_url,
            package_name_override=package_name,
            non_interactive=non_interactive,
        )


@app.command()
def package(
    project_name: Optional[str] = typer.Argument(None, help="Project name (optional)", autocompletion=_complete_project_names_with_metadata),
    version: Optional[str] = typer.Option(None, "--version", help="Override version", autocompletion=_complete_none),
    all_repos: bool = typer.Option(False, "--all-repos", help="Show projects from all configured repos"),
    non_interactive: bool = typer.Option(False, "-y", "--non-interactive", help="Fail instead of prompting for input"),
    allow_outdated_changelog: bool = typer.Option(False, "--allow-outdated-changelog", help="Package even if changelog version is behind"),
    overwrite: bool = typer.Option(False, "--overwrite", help="Overwrite existing package ZIP"),
    update_deps: Optional[bool] = typer.Option(None, "--update-deps/--no-update-deps", help="Update outdated dependencies (default: yes in non-interactive)"),
    add_missing_deps: Optional[bool] = typer.Option(None, "--add-missing-deps/--no-add-missing-deps", help="Add missing dependencies (default: yes in non-interactive)"),
    keep_unreleased: bool = typer.Option(False, "--keep-unreleased", help="Don't strip '(unreleased)' tag from source changelog (for test packaging)"),
    check: bool = typer.Option(False, "--check", help="Run the checks only: never prompt, write nothing, exit 1 when a check fails"),
    json_output: bool = typer.Option(False, output.JSON_FLAG, help="Print one JSON document on stdout: the packages written, or with --check each project's failures and warnings"),
):
    """Create a Thunderstore-ready ZIP package."""
    init_colors()
    repos_parent = _repos_parent()

    if check:
        _check_packages(repos_parent, project_name, all_repos, json_output, version_override=version,
                        allow_outdated_changelog=allow_outdated_changelog,
                        update_deps=update_deps, add_missing_deps=add_missing_deps)
        return

    # In non-interactive mode, project_name is required
    if non_interactive and not project_name:
        print(f"{Colors.FAIL}Error: Non-interactive mode requires a project name argument.{Colors.ENDC}")
        raise typer.Exit(1)

    packaged = []

    def package_one(project: Project, **options) -> None:
        result = do_package(project, **options)
        packaged.append({"project": project.name, "version": result.version, "zip": result.zip_path})

    options = dict(
        version_override=version,
        non_interactive=non_interactive,
        allow_outdated_changelog=allow_outdated_changelog,
        overwrite=overwrite,
        update_deps=update_deps,
        add_missing_deps=add_missing_deps,
        keep_unreleased=keep_unreleased,
    )
    if project_name:
        package_one(_find_named_project(repos_parent, project_name), **options)
    else:
        selected = select_projects_interactive(repos_parent, 'package', use_all_repos=all_repos)
        if not selected:
            raise typer.Exit()
        _run_batch(selected, package_one, **options)
    if json_output:
        output.emit({"packages": packaged})


def _check_packages(repos_parent: str, project_name: Optional[str], all_repos: bool, json_output: bool,
                    **options) -> None:
    if project_name:
        projects = [_find_named_project(repos_parent, project_name)]
    elif all_repos:
        repos, _ = get_repos_to_search(repos_parent, True)
        if not repos:
            _fail_no_repos()
        projects = find_projects(repos_parent, repos, require_metadata=True)
        if not projects:
            print(f"{Colors.CYAN}No projects with Thunderstore metadata found.{Colors.ENDC}")
    else:
        print(f"{Colors.FAIL}Error: --check needs a project name argument (bt package \"<name>\" --check), "
              f"or --all-repos to check every project with Thunderstore metadata{Colors.ENDC}")
        raise typer.Exit(1)

    results = []
    for project in projects:
        print(f"\n{Colors.HEADER}Checking {project.name}{Colors.ENDC}")
        report = check_package(project, os_error_failures=not project_name, **options)
        results.append({"project": project.name, "failures": report.failures, "warnings": report.warnings})
        if report.failures:
            print(f"{Colors.FAIL}{project.name}: {len(report.failures)} check(s) failed{Colors.ENDC}")
        else:
            print(f"{Colors.GREEN}{CHECK} {project.name}: ready to package{Colors.ENDC}")

    failed = [r["project"] for r in results if r["failures"]]
    if len(results) > 1 and failed:
        print(f"\n{Colors.WARNING}{len(failed)} project(s) failed: {', '.join(failed)}{Colors.ENDC}")
    if json_output:
        output.emit({"projects": results})
    if failed:
        raise typer.Exit(1)


@app.command()
@exit_on_os_error()
def unreleased(
    all_repos: bool = typer.Option(False, "--all-repos", help="Show projects from all configured repos"),
    non_interactive: bool = typer.Option(False, "-y", "--non-interactive", help="Fail instead of prompting for input"),
    package_all: bool = typer.Option(False, "--package-all", help="Package all unreleased projects"),
    package: Optional[list[str]] = typer.Option(None, "--package", help="Package specific project(s)"),
    allow_outdated_changelog: bool = typer.Option(False, "--allow-outdated-changelog", help="Package even if changelog version is behind"),
    overwrite: bool = typer.Option(False, "--overwrite", help="Overwrite existing package ZIP"),
    update_deps: Optional[bool] = typer.Option(None, "--update-deps/--no-update-deps", help="Update outdated dependencies (default: yes in non-interactive)"),
    add_missing_deps: Optional[bool] = typer.Option(None, "--add-missing-deps/--no-add-missing-deps", help="Add missing dependencies (default: yes in non-interactive)"),
    keep_unreleased: bool = typer.Option(False, "--keep-unreleased", help="Don't strip '(unreleased)' tag from source changelog (for test packaging)"),
    json_output: bool = typer.Option(False, output.JSON_FLAG, help="List as one JSON document on stdout, without prompting"),
):
    """List projects with unreleased changes and optionally package them."""
    init_colors()
    if json_output and (package_all or package):
        print(f"{Colors.FAIL}Error: --json only lists; run without it to use --package or --package-all{Colors.ENDC}")
        raise typer.Exit(1)
    package_options = dict(
        allow_outdated_changelog=allow_outdated_changelog,
        overwrite=overwrite,
        update_deps=update_deps,
        add_missing_deps=add_missing_deps,
        keep_unreleased=keep_unreleased,
    )
    repos_parent = _repos_parent()

    repos, is_single_repo = get_repos_to_search(repos_parent, all_repos)
    if not repos:
        _fail_no_repos()

    projects = find_projects(repos_parent, repos, require_metadata=True)
    if not projects:
        print(f"{Colors.CYAN}No projects with Thunderstore metadata found.{Colors.ENDC}")
        if json_output:
            output.emit({"projects": []})
        raise typer.Exit()

    unreleased_by_repo: dict[str, list[tuple[Project, str, list[str]]]] = {}

    for project in projects:
        changelog_path = project.get_changelog_path()
        if not changelog_path:
            continue

        is_unreleased, version = has_unreleased_version(changelog_path)
        if is_unreleased:
            _, entries = get_unreleased_entries(changelog_path)
            if project.repo not in unreleased_by_repo:
                unreleased_by_repo[project.repo] = []
            unreleased_by_repo[project.repo].append((project, version, entries))

    if not unreleased_by_repo:
        print(f"{Colors.CYAN}No projects with unreleased changes found.{Colors.ENDC}")
        if json_output:
            output.emit({"projects": []})
        raise typer.Exit()

    def print_unreleased_list(show_details: bool):
        print(f"{Colors.HEADER}Projects with unreleased changes:{Colors.ENDC}\n")
        all_projects: list[Project] = []
        for repo_name in sorted(unreleased_by_repo.keys()):
            print(f"{Colors.BLUE}{repo_name}:{Colors.ENDC}")
            for project, version, entries in sorted(unreleased_by_repo[repo_name], key=lambda x: x[0].name):
                print(f"  {project.name} (v{version})")
                all_projects.append(project)
                if show_details and entries:
                    for entry in entries:
                        print(f"    {Colors.CYAN}{entry}{Colors.ENDC}")
            print()
        return all_projects

    all_unreleased: list[Project] = []
    for repo_name in sorted(unreleased_by_repo.keys()):
        for project, version, entries in sorted(unreleased_by_repo[repo_name], key=lambda x: x[0].name):
            all_unreleased.append(project)

    # Handle non-interactive mode
    if non_interactive or package_all or package or json_output:
        print_unreleased_list(False)

        if json_output:
            output.emit({"projects": [
                {"name": project.name, "repo": repo_name, "version": version, "entries": entries}
                for repo_name in sorted(unreleased_by_repo.keys())
                for project, version, entries in sorted(unreleased_by_repo[repo_name], key=lambda x: x[0].name)
            ]})
        elif package_all:
            _run_batch(all_unreleased, do_package, non_interactive=True, **package_options)
        elif package:
            project_names = {p.name for p in all_unreleased}
            to_package: list[Project] = []
            not_found = []
            for proj in package:
                if proj not in project_names:
                    print(f"{Colors.FAIL}Error: '{proj}' is not among the unreleased projects{Colors.ENDC}")
                    not_found.append(proj)
                    continue
                for p in all_unreleased:
                    if p.name == proj:
                        to_package.append(p)
                        break
            _run_batch(to_package, do_package, failures=not_found, non_interactive=True, **package_options)
        return

    # Interactive mode
    menu_hint = "Pass --package NAME or --package-all to package, or -y to list only."
    show_details = False
    all_unreleased = print_unreleased_list(show_details)
    total_count = len(all_unreleased)

    while True:
        toggle_title = ("Toggle      hide changelog entries" if show_details
                        else "Toggle      show changelog entries")
        choices = [
            prompts.Choice(title="Package     selected projects only", value="select", shortcut_key="p"),
            prompts.Choice(title=f"All         package every unreleased project ({total_count})", value="all", shortcut_key="a"),
            prompts.Choice(title=toggle_title, value="toggle", shortcut_key="t"),
            prompts.Choice(title="Exit", value="exit", shortcut_key="x"),
        ]

        selection = prompts.select("What would you like to do?", choices, menu_hint, use_shortcuts=True)

        if not selection or selection == "exit":
            raise typer.Exit()

        if selection == "toggle":
            show_details = not show_details
            print()
            all_unreleased = print_unreleased_list(show_details)
            continue

        break

    if selection == "all":
        _run_batch(all_unreleased, do_package, **package_options)
    else:
        if is_single_repo:
            project_choices = [p.name for p in all_unreleased]
        else:
            project_choices = [f"{p.name} ({p.repo})" for p in all_unreleased]

        selected = prompts.checkbox("Select projects to package:", project_choices, menu_hint)

        if not selected:
            print(f"{Colors.CYAN}No projects selected.{Colors.ENDC}")
            raise typer.Exit()

        to_package: list[Project] = []
        for sel in selected:
            if is_single_repo:
                for p in all_unreleased:
                    if p.name == sel:
                        to_package.append(p)
                        break
            else:
                proj_name = sel.rsplit(' (', 1)[0]
                for p in all_unreleased:
                    if p.name == proj_name:
                        to_package.append(p)
                        break

        _run_batch(to_package, do_package, **package_options)


@app.command("compat-check")
@exit_on_os_error()
def compat_check(
    project_name: str = typer.Argument(..., help="The library project: RocketLib or BroMakerLib", autocompletion=_complete_project_names_with_metadata),
    corpus: Optional[list[str]] = typer.Option(None, "--corpus", help="Directory of <Namespace-Name>/<version>/ packages to use instead of downloading from Thunderstore, taking each package's highest version Thunderstore lists (repeatable)"),
    with_dlls: Optional[list[str]] = typer.Option(None, "--with", help="RocketLib.dll, BroMakerLib.dll or dnlib.dll to use instead of the published one in both scans (repeatable)"),
    libs: Optional[str] = typer.Option(None, "--libs", help="Directory holding the game assemblies (default: the build's LibPath)"),
):
    """Name the published mods a fresh library build would break."""
    init_colors()
    project = _find_named_project(_repos_parent(), project_name)
    do_compat_check(project, corpus or [], with_dlls or [], libs)


@app.command("doctor")
@exit_on_os_error()
def doctor_cmd(
    json_output: bool = typer.Option(False, output.JSON_FLAG, help="Print the checks as one JSON document on stdout"),
):
    """Check that the current repo is set up to build, naming the fix for each problem."""
    init_colors()
    if not doctor.report(doctor.run_checks(_shared_build_file_source, _newer_copy_hint)):
        raise typer.Exit(1)


@app.command("update-build-files")
@exit_on_os_error()
def update_build_files(
    dry_run: bool = typer.Option(False, "--dry-run", help="Write nothing, and print each differing file's diff"),
    force: bool = typer.Option(False, "--force", help="Write even when a file to update has uncommitted changes"),
    overwrite: bool = typer.Option(False, "--overwrite", help="Also replace a file at the source's revision whose content differs"),
):
    """Update the current repo's shared build files from Broforce-Templates."""
    init_colors()
    repos_parent = _repos_parent()
    current = detect_current_repo(repos_parent)
    if not current:
        print(f"{Colors.FAIL}Error: Run bt update-build-files inside a repo under {repos_parent} or a registered repo.{Colors.ENDC}")
        raise typer.Exit(1)
    repo_path = os.path.join(repos_parent, current)
    if not os.path.isfile(os.path.join(repo_path, 'Scripts', 'BroforceModBuild.targets')):
        print(f"{Colors.FAIL}Error: {repo_path} has no Scripts/BroforceModBuild.targets; set it up with bt init-repo.{Colors.ENDC}")
        raise typer.Exit(1)
    try:
        template_dir = str(get_templates_dir())
    except TemplatesDirNotFound as e:
        print(f"{Colors.FAIL}Error: {e}{Colors.ENDC}")
        raise typer.Exit(1)

    sources, hints = {}, {}
    for f in _shared_build_files(repo_path, template_dir, repos_parent):
        if f.source is None:
            print(f"{Colors.WARNING}Warning: {f.file.templates} not found in Broforce-Templates or bt's templates; skipped{Colors.ENDC}")
            continue
        sources[f.file] = f.source
        hints[f.file] = f.newer_hint
    if sync.SYNCED_FILES[0] not in sources:
        print(f"{Colors.FAIL}Error: no source for {sync.SYNCED_FILES[0].templates}{Colors.ENDC}")
        raise typer.Exit(1)

    result = sync.sync_tree(sources, repo_path, dry_run=dry_run, overwrite=overwrite, force=force)
    print(f"Updating build files in {repo_path}{' (dry run - nothing will be written)' if dry_run else ''}")
    if result.forced:
        print(sync.result_line('forced', result.refusal))
    elif result.refused:
        print(sync.result_line('would refuse', result.refusal) if dry_run
              else sync.result_line('refused', f"{result.refusal}; nothing written (--force overrides)"))
    for r in result.files:
        if r.status == sync.MISSING:
            continue
        print(sync.file_line(r, dry_run=dry_run, refused=result.refused, hint=hints[r.file]))
        if dry_run and r.differs:
            print(sync.unified_diff(r), end='')
    if result.refused and not dry_run:
        raise typer.Exit(1)


def _init_repo_config(repo_path: str, repos_parent: str, set_repos_parent: bool) -> None:
    """With set_repos_parent, save repos_parent, then register the repo as config add-repo does.

    When the NixOS module owns repos, the repo is left unregistered, with the refusal printed as a warning.
    """
    if set_repos_parent:
        config = _user_config_to_change()
        config['repos_parent'] = repos_parent
        if not save_config(config):
            print(f"{Colors.FAIL}Error: Failed to save config file{Colors.ENDC}")
            raise typer.Exit(1)
        print(f"{Colors.GREEN}Set 'repos_parent' = {repos_parent}{Colors.ENDC}")

    entry = repo_entry(repos_parent, repo_path)
    if any(same_repo_entry(repos_parent, r, entry) for r in get_configured_repos()):
        print(f"{Colors.BLUE}'{entry}' is already in configured repos{Colors.ENDC}")
        return
    refusal = _nix_managed_refusal('repos')
    if refusal:
        print(f"{Colors.WARNING}Warning: {refusal}{Colors.ENDC}")
        return
    _add_configured_repo(entry, repos_parent)


@app.command("init-repo")
@exit_on_os_error()
def init_repo(
    path: Optional[str] = typer.Argument(None, help="The repo folder (default: the current folder); created if missing"),
    game_path: Optional[str] = typer.Option(None, "--game-path", help="BroforcePath for LocalBroforcePath.props: the game's UMM folder (default: r2modman's Default profile, else a prompt)"),
    no_license: bool = typer.Option(False, "--no-license", help=NO_LICENSE_HELP),
):
    """Set up a repo for the build system: shared build files, Makefile, .gitignore, LocalBroforcePath.props, a GPL-3.0 LICENSE when the repo has no license file and no other author's commits, and bt's config."""
    init_colors()
    _user_config_to_change()
    repo_path = os.path.abspath(os.path.expanduser(local_path(path or os.getcwd())))
    try:
        template_dir = str(get_templates_dir())
    except TemplatesDirNotFound as e:
        print(f"{Colors.FAIL}Error: {e}{Colors.ENDC}")
        raise typer.Exit(1)
    set_repos_parent = not os.environ.get('BROFORCE_REPOS_PARENT') and 'repos_parent' not in load_config()
    repos_parent = os.path.dirname(repo_path) if set_repos_parent else str(get_repos_parent())

    result = _seed_build_system(repo_path, os.path.basename(repo_path), template_dir, repos_parent,
                                game_path, ask_game_path=True, write_license=not no_license)
    print(f"\n{Colors.CYAN}Set up {repo_path}{Colors.ENDC}")
    print(f"  Wrote: {', '.join(result.written) or 'nothing'}")
    print(f"  Left as they were: {', '.join(result.kept) or 'nothing'}")

    _init_repo_config(repo_path, repos_parent, set_repos_parent)


@app.command()
@exit_on_os_error()
def install(
    package_name: str = typer.Argument(..., metavar="OWNER-NAME", help="The Thunderstore package, as Owner-Name (bt search lists them)", autocompletion=_complete_none),
    version: Optional[str] = typer.Option(None, "--version", help="Install this version instead of the latest", autocompletion=_complete_none),
    profile: Optional[str] = typer.Option(None, "--profile", help="r2modman profile to install into (default: the one BroforcePath names, or Default when no BroforcePath is set)", autocompletion=_complete_none),
):
    """Install a Thunderstore package and its dependencies into an r2modman profile, as r2modman does."""
    init_colors()
    try:
        plan = r2modman.plan_install(package_name, version, profile, os.getcwd())
        print(plan.target.path)
        for resolved in r2modman.execute_install(plan):
            print(f"installed {resolved.full_name} {resolved.version_number}")
    except (r2modman.InstallError, CommunityListingUnavailable, PackageDownloadFailed) as e:
        print(f"{Colors.FAIL}Error: {e}{Colors.ENDC}")
        raise typer.Exit(1)


def _print_log_lines(lines: list[str]) -> None:
    for line in lines:
        print(line)
    sys.stdout.flush()


@app.command("log")
@exit_on_os_error()
def log_cmd(
    profile: Optional[str] = typer.Option(None, "--profile", help="Read this r2modman profile's log instead of the one under BroforcePath", autocompletion=_complete_none),
    tail: Optional[int] = typer.Option(None, "--tail", min=0, help="Print only the last N lines", autocompletion=_complete_none),
    mod: Optional[str] = typer.Option(None, "--mod", help="Print only the lines this mod Id logged", autocompletion=_complete_none),
    follow: bool = typer.Option(False, "--follow", "-f", help="Keep printing new lines, across game restarts, until interrupted"),
):
    """Print Unity Mod Manager's Log.txt, and on stderr where Unity's player log is."""
    init_colors()
    try:
        path = umm_log.log_path(os.getcwd(), profile)
    except r2modman.InstallError as e:
        print(f"{Colors.FAIL}Error: {e}{Colors.ENDC}")
        raise typer.Exit(1)
    for label, player_log in umm_log.player_log_paths():
        print(f"{label}: {player_log}", file=sys.stderr)

    select = umm_log.ModFilter(mod)
    if follow:
        try:
            umm_log.follow(path, _print_log_lines, tail=tail, select=select)
        except KeyboardInterrupt:
            raise typer.Exit(0)
    if not path.is_file():
        dll = path.parent / 'UnityModManager.dll'
        hint = ''
        if r2modman.profile_in(str(path.parent.parent)) and not dll.is_file():
            install = 'bt install UMM-UMM' + (f' --profile {shell_quote(profile)}' if profile else '')
            hint = f"; that profile has no Unity Mod Manager ({dll} does not exist): {install}"
        print(f"{Colors.FAIL}Error: no UMM log at {path}{hint}{Colors.ENDC}")
        raise typer.Exit(1)
    lines = select(umm_log.read_lines(path))
    _print_log_lines(umm_log.last_lines(lines, tail))


def _iso_time(timestamp: Optional[float]) -> Optional[str]:
    if not timestamp:
        return None
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat(timespec='seconds')


@app.command()
@exit_on_os_error()
def deps(
    refresh: bool = typer.Option(False, "--refresh", "-r", help="Force re-fetch from Thunderstore API"),
    json_output: bool = typer.Option(False, output.JSON_FLAG, help="Print the versions as one JSON document on stdout"),
):
    """Show dependency versions (cached from Thunderstore API)."""
    init_colors()
    cache_file = get_cache_file()

    if refresh:
        print(f"{Colors.CYAN}Fetching latest versions from Thunderstore...{Colors.ENDC}")
    try:
        versions = get_dependency_versions(force_refresh=refresh)
    except DependencyVersionsUnavailable as e:
        fail_dependency_versions(e)

    cache_data = {}
    if cache_file.exists():
        try:
            with open(cache_file, 'r', encoding='utf-8') as f:
                cache_data = json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    fallbacks = set(cache_data.get('fallbacks') or [])
    fetched_at = cache_data.get('fetched_at') or {}

    if refresh:
        if fallbacks >= set(versions):
            print(f"{Colors.WARNING}Refresh failed: Thunderstore unreachable; showing cached values.{Colors.ENDC}\n")
        elif fallbacks:
            print(f"{Colors.WARNING}Refreshed, except {', '.join(sorted(fallbacks))} (Thunderstore unreachable).{Colors.ENDC}\n")
        else:
            print(f"{Colors.GREEN}Cache refreshed.{Colors.ENDC}\n")

    print(f"{Colors.HEADER}Dependency versions:{Colors.ENDC}")
    for name, version in sorted(versions.items()):
        if name in fallbacks:
            fetched = fetched_at.get(name)
            when = f", fetched {format_age(time.time() - fetched)} ago" if fetched else ""
            print(f"  {name}: {version} {Colors.WARNING}(not fetched - API unreachable{when}){Colors.ENDC}")
        else:
            print(f"  {name}: {version}")

    last_fetch_attempt = next_fetch = None
    if cache_data:
        try:
            cache_time = cache_data.get('timestamp', 0)
            age_seconds = time.time() - cache_time
            age_str = format_age(age_seconds)
            ttl = FETCH_RETRY_INTERVAL if cache_data.get('fallbacks') else CACHE_DURATION
            expires_in = ttl - age_seconds
            last_fetch_attempt, next_fetch = cache_time, cache_time + ttl
            if expires_in > 0:
                if expires_in < 3600:
                    exp_str = f"{int(expires_in / 60)}m"
                else:
                    exp_str = f"{expires_in / 3600:.1f}h"
                print(f"\n{Colors.CYAN}Last fetch attempt: {age_str} ago (next in {exp_str}){Colors.ENDC}")
            else:
                print(f"\n{Colors.WARNING}Cache expired (last fetch attempt {age_str} ago){Colors.ENDC}")
        except (TypeError, ValueError):
            last_fetch_attempt = next_fetch = None
    print(f"{Colors.CYAN}Use --refresh to force re-fetch from Thunderstore API{Colors.ENDC}")

    if json_output:
        output.emit({
            "dependencies": [
                {"name": name, "version": version, "fetched": name not in fallbacks,
                 "fetched_at": _iso_time(fetched_at.get(name))}
                for name, version in sorted(versions.items())
            ],
            "last_fetch_attempt": _iso_time(last_fetch_attempt),
            "next_fetch": _iso_time(next_fetch),
            "cache_expired": None if next_fetch is None else next_fetch <= time.time(),
        })


RELEASE_STATE_FILES = ('Changelog.md', 'manifest.json', 'README.md', 'icon.png')


def _read_listed_version(read) -> Optional[str]:
    try:
        version = read()
    except PackageInputError as e:
        print(f"{Colors.WARNING}Warning: {e}{Colors.ENDC}", file=sys.stderr)
        return None
    return version if isinstance(version, str) else None


def _project_csproj(project: Project) -> Optional[str]:
    found = find_csproj_files(project.project_dir)
    return next((p for p in found if os.path.basename(p) == f"{project.name}.csproj"), found[0] if found else None)


def _list_entry(project: Project) -> dict:
    changelog_path = project.get_changelog_path()
    release_dir = project.get_releases_path() or (os.path.dirname(changelog_path) if changelog_path else None)
    manifest_path = os.path.join(release_dir, 'manifest.json') if release_dir else None

    changelog_version = None
    if changelog_path:
        # A changelog that can't be read prints a warning on stdout; it belongs on stderr
        with contextlib.redirect_stdout(sys.stderr):
            changelog_version = get_version_from_changelog(changelog_path)
    manifest_version = None
    if manifest_path and os.path.isfile(manifest_path):
        manifest_version = _read_listed_version(lambda: read_json_file(manifest_path).get('version_number'))
    metadata_version = None
    if project.metadata_dir:
        metadata_version = _read_listed_version(
            lambda: (read_version_metadata(project.metadata_dir, project.project_type)[1] or {}).get('Version'))

    def absolute(path: Optional[str]) -> Optional[str]:
        return os.path.abspath(path) if path else None

    state = []
    if release_dir:
        state = [name for name in RELEASE_STATE_FILES
                 if (find_changelog(release_dir) if name == 'Changelog.md'
                     else os.path.isfile(os.path.join(release_dir, name)))]
    return {
        "name": project.name,
        "repo": project.repo,
        "type": project.project_type,
        "csproj": absolute(_project_csproj(project)),
        "metadata": absolute(project.metadata_dir),
        "release": absolute(release_dir),
        "versions": {"changelog": changelog_version, "manifest": manifest_version, "metadata": metadata_version},
        "state": state,
    }


def _list_line(entry: dict) -> str:
    versions = ','.join(f"{label}:{entry['versions'][label] or '-'}" for label in ('changelog', 'manifest', 'metadata'))
    return '\t'.join([
        entry["name"],
        f"type={entry['type'] or ''}",
        f"csproj={entry['csproj'] or ''}",
        f"metadata={entry['metadata'] or ''}",
        f"release={entry['release'] or ''}",
        f"versions={versions}",
        f"state={','.join(entry['state'])}",
    ])


@app.command("list")
@exit_on_os_error()
def list_projects(
    all_repos: bool = typer.Option(False, "--all-repos", help="List projects from all configured repos"),
    json_output: bool = typer.Option(False, output.JSON_FLAG, help="List as one JSON document on stdout"),
):
    """List every project, with or without Thunderstore metadata, one line each."""
    init_colors()
    repos_parent = _repos_parent()
    repos, _ = get_repos_to_search(repos_parent, all_repos)
    if not repos:
        _fail_no_repos()

    entries = [_list_entry(project) for project in find_projects(repos_parent, repos)]
    if json_output:
        output.emit({"projects": entries})
        return
    for entry in entries:
        print(_list_line(entry))


def _search_entry(package: dict) -> dict:
    latest = latest_version(package)
    return {
        "name": package.get('full_name'),
        "version": latest.get('version_number') if latest else None,
        "description": latest.get('description') if latest else None,
        "dependencies": list(latest.get('dependencies') or []) if latest else [],
    }


def _search_entries(text: Optional[str]) -> list[dict]:
    """The non-deprecated community packages whose name or description holds text; exits 1 when Thunderstore can't be read."""
    try:
        listing = fetch_community_listing()
    except CommunityListingUnavailable as e:
        print(f"{Colors.FAIL}Error: {e}{Colors.ENDC}")
        raise typer.Exit(1)

    needle = text.casefold() if text else None
    entries = []
    for package in listing:
        if package.get('is_deprecated'):
            continue
        entry = _search_entry(package)
        if needle and not any(needle in (entry[field] or '').casefold() for field in ('name', 'description')):
            continue
        entries.append(entry)
    return entries


@app.command()
@exit_on_os_error()
def search(
    text: Optional[str] = typer.Argument(None, help="Show only packages whose name or description contains this, ignoring case"),
    json_output: bool = typer.Option(False, output.JSON_FLAG, help="List as one JSON document on stdout"),
):
    """List the Broforce packages on Thunderstore, one line each."""
    init_colors()
    entries = _search_entries(text)
    if json_output:
        output.emit({"packages": entries})
        return
    for entry in entries:
        print('\t'.join([
            entry["name"] or '',
            entry["version"] or '',
            ' '.join((entry["description"] or '').split()),
            f"deps={','.join(entry['dependencies'])}",
        ]))


changelog_app = typer.Typer(help="Manage project changelogs")
app.add_typer(changelog_app, name="changelog")


@changelog_app.command("add")
def changelog_add(
    arg1: Optional[str] = typer.Argument(
        None,
        help="Project name (if 2 args) or message (if 1 arg)",
        autocompletion=_complete_project_names_with_metadata
    ),
    arg2: Optional[str] = typer.Argument(None, help="Message (if 2 args)"),
    all_repos: bool = typer.Option(False, "--all-repos", help="Show projects from all configured repos"),
    non_interactive: bool = typer.Option(False, "-y", "--non-interactive", help="Fail instead of prompting for input"),
):
    """Add an entry to a project's unreleased changelog section."""
    init_colors()
    repos_parent = _repos_parent()

    if not isinstance(arg1, str):
        arg1 = None
    if not isinstance(arg2, str):
        arg2 = None
    if not isinstance(all_repos, bool):
        all_repos = False
    if not isinstance(non_interactive, bool):
        non_interactive = False

    # Handle missing arguments
    if arg1 is None:
        if non_interactive:
            print(f"{Colors.FAIL}Error: Non-interactive mode requires project and message arguments.{Colors.ENDC}")
            print(f"Usage: bt changelog add -y \"ProjectName\" \"Message\"")
            raise typer.Exit(1)
        else:
            print(f"{Colors.FAIL}Error: Message argument required.{Colors.ENDC}")
            print(f"Usage: bt changelog add \"Message\"")
            print(f"       bt changelog add \"ProjectName\" \"Message\"")
            raise typer.Exit(1)

    if arg2 is None:
        message = arg1
        project, changelog_path = _select_changelog_project(
            repos_parent, all_repos, non_interactive, 'bt changelog add "<project>" "<message>"')
    else:
        message = arg2
        project = _find_named_project(repos_parent, arg1)
        changelog_path = _changelog_of(project)

    is_unreleased, version = has_unreleased_version(changelog_path)
    if not is_unreleased:
        print(f"{Colors.FAIL}Error: No unreleased version found in {changelog_path}{Colors.ENDC}")
        print(f"Add a version header at its top: {next_unreleased_header(changelog_path)}")
        raise typer.Exit(1)

    if add_changelog_entry(changelog_path, message):
        print(f"{Colors.GREEN}Added to {project.name} v{version}:{Colors.ENDC}")
        print(f"  - {message}")
    else:
        print(f"{Colors.FAIL}Error: Failed to add changelog entry{Colors.ENDC}")
        raise typer.Exit(1)


def _changelog_for_command(project_name, all_repos, non_interactive, usage: str) -> tuple[Project, str]:
    repos_parent = _repos_parent()
    if not isinstance(project_name, str):
        project_name = None
    if not isinstance(all_repos, bool):
        all_repos = False
    if not isinstance(non_interactive, bool):
        non_interactive = False
    if project_name:
        project = _find_named_project(repos_parent, project_name)
        return project, _changelog_of(project)
    return _select_changelog_project(repos_parent, all_repos, non_interactive, usage)


@changelog_app.command("edit")
@exit_on_os_error()
def changelog_edit(
    project_name: Optional[str] = typer.Argument(
        None,
        help="Project name",
        autocompletion=_complete_project_names_with_metadata
    ),
    all_repos: bool = typer.Option(False, "--all-repos", help="Show projects from all configured repos"),
    non_interactive: bool = typer.Option(False, "-y", "--non-interactive", help="Fail instead of prompting for input"),
):
    """Open a project's changelog in an editor."""
    init_colors()
    prompts.require_terminal("bt changelog edit opens an editor, which",
                             'Add an entry with: bt changelog add "<project>" "<message>".')
    _, changelog_path = _changelog_for_command(project_name, all_repos, non_interactive,
                                               'bt changelog edit "<project>"')
    _open_in_editor(changelog_path)


@changelog_app.command("show")
def changelog_show(
    project_name: Optional[str] = typer.Argument(
        None,
        help="Project name",
        autocompletion=_complete_project_names_with_metadata
    ),
    all_repos: bool = typer.Option(False, "--all-repos", help="Show projects from all configured repos"),
    non_interactive: bool = typer.Option(False, "-y", "--non-interactive", help="Fail instead of prompting for input"),
):
    """Show the latest changelog entries for a project."""
    init_colors()
    project, changelog_path = _changelog_for_command(project_name, all_repos, non_interactive,
                                                     'bt changelog show "<project>"')

    version, is_unreleased, entries = get_latest_version_entries(changelog_path)
    if not version:
        print(f"{Colors.CYAN}{project.name}: No versions found in changelog{Colors.ENDC}")
        raise typer.Exit()

    status = "(unreleased)" if is_unreleased else "(released)"
    print(f"{Colors.HEADER}{project.name} - v{version} {status}:{Colors.ENDC}")
    if entries:
        for entry in entries:
            print(f"  {entry}")
    else:
        print(f"  {Colors.CYAN}(no entries){Colors.ENDC}")


stamp_app = typer.Typer(help="Resolve and pin the commits installed build stamps name")
app.add_typer(stamp_app, name="stamp")


def _stamp_error(path, reason) -> None:
    print(f"{Colors.FAIL}Error: {path}: {reason}{Colors.ENDC}", file=sys.stderr)


def _stamp_resolver() -> stamp.Resolver:
    try:
        return stamp.Resolver()
    except TemplatesDirNotFound as e:
        print(f"{Colors.FAIL}Error: {e}{Colors.ENDC}", file=sys.stderr)
        raise typer.Exit(1)


@stamp_app.command("resolve")
@exit_on_os_error()
def stamp_resolve(
    stamp_file: str = typer.Argument(..., metavar="STAMP", help="A .build-stamp.json or .build-stamp.replaced.json"),
):
    """Print the full SHA of the commit a build stamp names, or of its rewritten copy with the same code."""
    init_colors()
    try:
        resolution = stamp.resolve_stamp_file(Path(stamp_file), _stamp_resolver())
    except stamp.StampError as e:
        _stamp_error(stamp_file, e)
        raise typer.Exit(1)
    if resolution.commit != resolution.stamp_commit:
        print(f"{resolution.stamp_commit} {ARROW} {resolution.commit}", file=sys.stderr)
    print(resolution.commit)


@stamp_app.command("remap")
@exit_on_os_error()
def stamp_remap(
    paths: list[str] = typer.Argument(..., metavar="PATH...", help="Stamp files, or folders searched for them"),
):
    """Rewrite each stamp's commit to the one 'bt stamp resolve' gives, pinning it, and add a missing patchId and sourceHash."""
    init_colors()
    resolver = _stamp_resolver()
    failed = False
    for path, error in stamp.find_stamps([Path(p) for p in paths]):
        try:
            if error:
                raise stamp.StampError(error)
            remap = stamp.remap_stamp_file(path, resolver)
        except stamp.StampError as e:
            _stamp_error(path, e)
            failed = True
            continue
        if remap is None:
            continue
        changes = []
        if remap.new_commit != remap.old_commit:
            changes.append(f"commit {remap.old_commit} {ARROW} {remap.new_commit}")
        if remap.added:
            changes.append(f"{' and '.join(remap.added)} added")
        print(f"{path}: {', '.join(changes)}")
        if remap.pin_error:
            _stamp_error(path, remap.pin_error)
            failed = True
    if failed:
        raise typer.Exit(1)


@stamp_app.command("reconcile")
@exit_on_os_error()
def stamp_reconcile(
    paths: list[str] = typer.Argument(..., metavar="PATH...", help="Stamp files, or folders searched for them: every install root"),
):
    """Pin each commit the stamps name under refs/build-stamps/, then delete the pins no stamp names in every repo under the repos parent.

    Nothing is deleted when a path is missing or a stamp can't be read.
    """
    init_colors()
    failed = False
    try:
        for event in stamp.reconcile([Path(p) for p in paths], _stamp_resolver()):
            if isinstance(event, stamp.StampFailure):
                _stamp_error(event.path, event.reason)
                failed = True
            else:
                print(f"{event.repo}: {'created' if event.created else 'deleted'} {stamp.PIN_PREFIX}{event.commit}")
    except stamp.StampError as e:
        print(f"{Colors.FAIL}Error: {e}{Colors.ENDC}", file=sys.stderr)
        failed = True
    if failed:
        raise typer.Exit(1)


# =============================================================================
# Config commands
# =============================================================================

config_app = typer.Typer(help="Manage broforce-tools configuration", invoke_without_command=True)
app.add_typer(config_app, name="config")


@config_app.callback()
def config_callback(ctx: typer.Context):
    """Manage broforce-tools configuration."""
    if ctx.invoked_subcommand is not None:
        return
    init_colors()
    _require_menu_terminal(ctx, "bt config")
    _interactive_config(_optional_repos_parent())
    raise typer.Exit()


CONFIG_SETTABLE_KEYS = {
    'repos_parent': 'Parent directory containing all repos',
    'release_dir': 'Central directory for release zip copies',
    'templates_dir': 'Path to Broforce-Templates directory',
    'defaults.namespace': 'Default Thunderstore namespace/author',
    'defaults.website_url': 'Default website URL for Thunderstore packages',
}

CONFIG_PATH_KEYS = frozenset({'repos_parent', 'release_dir', 'templates_dir'})


def _config_path_value(value: str) -> str:
    return os.path.abspath(os.path.expanduser(local_path(value)))


def _nix_managed_refusal(key: str) -> Optional[str]:
    """Why a config key can't be written when the NixOS module owns it, else None."""
    option = nix_managed_option(key)
    if option:
        return f"'{key}' is managed by NixOS option {option}; change it in your NixOS configuration"
    return None


def _refuse_if_nix_managed(key: str) -> None:
    """Exit if a config key is owned by the NixOS module."""
    refusal = _nix_managed_refusal(key)
    if refusal:
        print(f"{Colors.FAIL}Error: {refusal}{Colors.ENDC}")
        raise typer.Exit(1)


def _user_config_to_change() -> dict:
    config_file = get_config_file()
    problem = config_file_problem(config_file)
    if problem:
        print(f"{Colors.FAIL}Error: {config_file} {problem}{Colors.ENDC}")
        raise typer.Exit(1)
    return load_user_config()


def _add_configured_repo(repo_name: str, repos_parent: str) -> list[str]:
    """Append repo_name to the user config's repos unless it is there; return that list."""
    config = _user_config_to_change()
    repos = config.get('repos', [])
    if any(same_repo_entry(repos_parent, r, repo_name) for r in repos):
        print(f"{Colors.BLUE}'{repo_name}' is already in configured repos{Colors.ENDC}")
        return repos
    repos.append(repo_name)
    config['repos'] = repos
    if not save_config(config):
        print(f"{Colors.FAIL}Error: Failed to save config file{Colors.ENDC}")
        raise typer.Exit(1)
    print(f"{Colors.GREEN}Added '{repo_name}' to configured repos{Colors.ENDC}")
    return repos


@config_app.command("show")
def config_show():
    """Print current config file path and contents."""
    init_colors()
    nix_file = get_nix_config_file()
    user_file = get_config_file()
    has_nix = nix_file.exists()
    has_user = user_file.exists()

    if has_nix:
        print(f"{Colors.CYAN}Nix config:{Colors.ENDC}  {nix_file}")
    if has_user:
        print(f"{Colors.CYAN}User config:{Colors.ENDC} {user_file}")
    elif not has_nix:
        print(f"{Colors.CYAN}Config file:{Colors.ENDC} {user_file}")
        print(f"{Colors.WARNING}Config file does not exist yet.{Colors.ENDC}")
        print(f"Run {Colors.CYAN}bt config init{Colors.ENDC} to get started, or set values one at a time with "
              f"{Colors.CYAN}bt config set <key> <value>{Colors.ENDC}.")
        return

    if has_nix and has_user:
        print(f"\n{Colors.CYAN}Merged config (nix overrides user):{Colors.ENDC}")
    elif has_nix:
        print(f"\n{Colors.CYAN}Config (from nix):{Colors.ENDC}")

    config = load_config()
    print(json.dumps(config, indent=2))


@config_app.command("path")
def config_path():
    """Print the config file path."""
    print(str(get_config_file()))


@config_app.command("edit")
@exit_on_os_error()
def config_edit():
    """Open config file in $EDITOR."""
    init_colors()
    prompts.require_terminal("bt config edit opens an editor, which", "Set a value with: bt config set <key> <value>.")
    config_file = get_config_file()
    if not config_file.exists():
        from .paths import ensure_dir
        ensure_dir(config_file.parent)
        config_file.write_text('{\n  "repos": []\n}\n')
        print(f"{Colors.GREEN}Created config file: {config_file}{Colors.ENDC}")

    _open_in_editor(str(config_file))


@config_app.command("set")
def config_set(
    key: str = typer.Argument(..., help=f"Config key ({', '.join(CONFIG_SETTABLE_KEYS)})"),
    value: str = typer.Argument(..., help="Value to set (empty string to clear)"),
):
    """Set a config value."""
    init_colors()
    if key not in CONFIG_SETTABLE_KEYS:
        print(f"{Colors.FAIL}Error: Unknown config key '{key}'{Colors.ENDC}")
        print(f"{Colors.CYAN}Valid keys:{Colors.ENDC}")
        for k, desc in CONFIG_SETTABLE_KEYS.items():
            print(f"  {k:30s} {desc}")
        raise typer.Exit(1)

    _refuse_if_nix_managed(key)

    if key == 'defaults.website_url':
        valid, rule = validate_website_url(value)
        if not valid:
            print(f"{Colors.FAIL}Error: defaults.website_url '{value}': {rule}{Colors.ENDC}")
            raise typer.Exit(1)

    config = _user_config_to_change()
    if value and key in CONFIG_PATH_KEYS:
        value = _config_path_value(value)

    if '.' in key:
        section, subkey = key.split('.', 1)
        if value == '':
            if section in config:
                config[section].pop(subkey, None)
        else:
            config.setdefault(section, {})[subkey] = value
    else:
        if value == '':
            config.pop(key, None)
        else:
            config[key] = value

    if save_config(config):
        if value == '':
            print(f"{Colors.GREEN}Cleared '{key}'{Colors.ENDC}")
        else:
            print(f"{Colors.GREEN}Set '{key}' = {value}{Colors.ENDC}")
    else:
        print(f"{Colors.FAIL}Error: Failed to save config{Colors.ENDC}")
        raise typer.Exit(1)


@config_app.command("add-repo")
def config_add_repo(
    name: Optional[str] = typer.Argument(
        None, help="Repo name under repos_parent, or a repo path (auto-detects from cwd if omitted)"),
):
    """Add a repo to the configured repos list: by name under repos_parent, by absolute path elsewhere."""
    init_colors()
    _refuse_if_nix_managed('repos')
    try:
        repos_parent = str(get_repos_parent())
    except TemplatesDirNotFound:
        repos_parent = ''
    if name is None or (isinstance(name, str) and name == ''):
        if not repos_parent:
            print(f"{Colors.FAIL}Error: Cannot auto-detect repo without repos_parent configured{Colors.ENDC}")
            print(f"Either specify a repo path or run {Colors.CYAN}bt config set repos_parent <path>{Colors.ENDC} first")
            raise typer.Exit(1)
        current = detect_current_repo(repos_parent)
        repo_name = repo_name_of(current) if current else None
        if not repo_name:
            print(f"{Colors.FAIL}Error: Could not detect current repo from working directory{Colors.ENDC}")
            print(f"Run from within a repo directory, or specify: bt config add-repo <path>")
            raise typer.Exit(1)
    elif is_repo_path(name):
        path = os.path.abspath(os.path.expanduser(local_path(name)))
        if not os.path.isdir(path):
            print(f"{Colors.FAIL}Error: {path} is not a directory{Colors.ENDC}")
            raise typer.Exit(1)
        repo_name = repo_entry(repos_parent, path) if repos_parent else path.replace('\\', '/')
    else:
        repo_name = name

    repos = _add_configured_repo(repo_name, repos_parent)

    print(f"\n{Colors.CYAN}Configured repos:{Colors.ENDC}")
    for r in repos:
        print(f"  - {r}")


@config_app.command("remove-repo")
def config_remove_repo(
    name: str = typer.Argument(..., help="Repo name or path to remove"),
):
    """Remove a repo from the configured repos list."""
    init_colors()
    _refuse_if_nix_managed('repos')
    try:
        repos_parent = str(get_repos_parent())
    except TemplatesDirNotFound:
        repos_parent = ''
    if is_repo_path(name):
        name = repo_entry(repos_parent, name) if repos_parent else \
            os.path.abspath(os.path.expanduser(local_path(name))).replace('\\', '/')
    config = _user_config_to_change()
    repos = config.get('repos', [])
    stored = next((r for r in repos if same_repo_entry(repos_parent, r, name)), None)

    if stored is not None:
        repos.remove(stored)
        config['repos'] = repos
        if save_config(config):
            print(f"{Colors.GREEN}Removed '{name}' from configured repos{Colors.ENDC}")
        else:
            print(f"{Colors.FAIL}Error: Failed to save config file{Colors.ENDC}")
            raise typer.Exit(1)
    else:
        print(f"{Colors.WARNING}'{name}' is not in configured repos{Colors.ENDC}")

    print(f"\n{Colors.CYAN}Configured repos:{Colors.ENDC}")
    for r in repos:
        print(f"  - {r}")


@config_app.command("init")
def config_init(
    non_interactive: bool = typer.Option(False, "-y", "--non-interactive", help="Fail instead of prompting for input"),
):
    """Interactive first-run configuration setup."""
    init_colors()
    config_file = get_config_file()

    init_hint = "Set values one at a time with: bt config set <key> <value>."
    _user_config_to_change()
    if config_file.exists():
        print(f"{Colors.BLUE}Config already exists: {config_file}{Colors.ENDC}")
        config = load_config()
        print(json.dumps(config, indent=2))
        if non_interactive:
            raise typer.Exit()
        if not _ask(prompts.confirm("Overwrite existing config?", init_hint, default=False)):
            raise typer.Exit()

    if non_interactive:
        print(f"{Colors.FAIL}Error: Interactive setup requires a terminal{Colors.ENDC}")
        print(f"Use {Colors.CYAN}bt config set <key> <value>{Colors.ENDC} instead")
        raise typer.Exit(1)

    def skip_managed(key: str) -> bool:
        option = nix_managed_option(key)
        if option:
            print(f"{Colors.BLUE}Skipping '{key}' - managed by NixOS option {option}{Colors.ENDC}")
            return True
        return False

    config = {}

    ask_repos = not skip_managed('repos')
    if ask_repos:
        config['repos'] = []

    # repos_parent
    if skip_managed('repos_parent'):
        repos_parent_str = load_config().get('repos_parent', '')
    else:
        default_parent = '~/repos' if not is_windows() else ''
        repos_parent_str = _ask(prompts.text("Parent directory containing your mod repos:", init_hint,
                                             default=default_parent))
        if repos_parent_str:
            config['repos_parent'] = _config_path_value(repos_parent_str)

    # Auto-detect repos
    if ask_repos and repos_parent_str:
        expanded = os.path.expanduser(local_path(repos_parent_str))
        if os.path.isdir(expanded):
            dirs = sorted([
                d for d in os.listdir(expanded)
                if os.path.isdir(os.path.join(expanded, d)) and not d.startswith('.')
            ])
            if dirs:
                print(f"\n{Colors.CYAN}Found directories:{Colors.ENDC}")
                selected = _ask(prompts.checkbox("Select repos to add:", dirs,
                                                 "Add repos with: bt config add-repo <path>."))
                if selected:
                    config['repos'] = selected

    # Namespace
    if not skip_managed('defaults.namespace'):
        namespace = _ask(prompts.text("Default Thunderstore namespace (author name):", init_hint, default=''))
        if namespace:
            config.setdefault('defaults', {})['namespace'] = namespace

    # Website URL
    if not skip_managed('defaults.website_url'):
        website = _ask(prompts.text("Default website URL (e.g., GitHub repo URL):", init_hint, default='',
                                    validate=website_url_check))
        if website:
            config.setdefault('defaults', {})['website_url'] = website

    # Release directory
    if not skip_managed('release_dir'):
        release_dir = _ask(prompts.text("Central release directory (leave empty to skip):", init_hint, default=''))
        if release_dir:
            config['release_dir'] = _config_path_value(release_dir)

    if save_config(config):
        print(f"\n{Colors.GREEN}Config saved to: {config_file}{Colors.ENDC}")
        print(json.dumps(config, indent=2))
    else:
        print(f"{Colors.FAIL}Error: Failed to save config{Colors.ENDC}")
        raise typer.Exit(1)


def _interactive_config(repos_parent: Optional[str]):
    """Handle config management from the interactive menu."""
    hint = "Run a bt config command instead (bt config --help lists them)."
    sub = prompts.select(
        "Configuration action:",
        [
            prompts.Choice(title="Show    current config", value="show", shortcut_key="s"),
            prompts.Choice(title="Init    run setup wizard", value="init", shortcut_key="i"),
            prompts.Choice(title="Add     a repo", value="add", shortcut_key="a"),
            prompts.Choice(title="Remove  a repo", value="remove", shortcut_key="r"),
            prompts.Choice(title="Edit    config file", value="edit", shortcut_key="e"),
        ],
        hint,
        use_shortcuts=True,
    )
    if not sub:
        raise typer.Exit()

    if sub == "show":
        config_show()
    elif sub == "init":
        config_init(non_interactive=False)
    elif sub == "add":
        current = detect_current_repo(repos_parent) if repos_parent else None
        repo_name = repo_name_of(current) if current else None
        if repo_name and _ask(prompts.confirm(f"Add current repo '{repo_name}'?", hint, default=True)):
            config_add_repo(name=repo_name)
            return
        name = _ask(prompts.text("Repo name or path:", hint))
        if name:
            config_add_repo(name=name)
    elif sub == "remove":
        repos = get_configured_repos()
        if not repos:
            print(f"{Colors.WARNING}No repos configured{Colors.ENDC}")
            return
        selection = prompts.select("Select repo to remove:", repos, hint)
        if selection:
            config_remove_repo(name=selection)
    elif sub == "edit":
        config_edit()


def run():
    """Entry point for the CLI."""
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(errors='replace')
    json_requested = output.json_requested(sys.argv[1:])
    if json_requested or not sys.stdout.isatty():
        # Rich help truncates long option names to fit its table; plain help prints them whole.
        app.rich_markup_mode = None
    try:
        try:
            if json_requested:
                # Click reports a usage error before any command runs, so the wrapper goes around the whole app
                output.run_json(lambda: app(prog_name="bt", standalone_mode=False))
            app(prog_name="bt")
        except SystemExit:
            sys.stdout.flush()
            raise
    except OSError as e:
        # Click quiets only EPIPE, not Windows' EINVAL for the same closed pipe
        if not is_closed_pipe(e):
            raise
        # The reader closed the pipe (bt log | head); Python would report the failed flush again at exit
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        sys.exit(1)
