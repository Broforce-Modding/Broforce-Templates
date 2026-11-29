"""Project discovery, identity, and path management.

This module is the single source of truth for what a project is and where it
lives. It provides the Project dataclass and all discovery/detection functions.
"""
import fnmatch
import os
import re
import subprocess
from dataclasses import dataclass, field
from typing import Optional

from .config import get_configured_repos, get_ignored_projects
from .paths import is_wsl
from .project_types import PROJECT_TYPES, get_all_metadata_patterns


SKIP_DIRS = frozenset({'bin', 'obj', 'packages', 'Releases', 'Release', 'libs', '.vs', '.git'})

RELEASE_FOLDER_NAMES = ('Releases', 'Release')

CHANGELOG_NAMES = ('Changelog.md', 'CHANGELOG.md')


@dataclass
class Project:
    """A discovered project within a repository.

    Attributes:
        name: Project display name (e.g., "BroCeasarTrained")
        repo: Repository directory name (e.g., "BroforceOverhaulProject")
        subdir: Path from repo root to project dir. For flat projects this
            equals name. For grouped projects it's "GroupName/ProjectName".
        repos_parent: Parent directory containing all repos.
        project_type: Detected type ("mod", "bro", "json-bro", "wardrobe") or None.
        metadata_dir: Full path to the metadata directory (_ModContent etc.) or None.
        has_thunderstore_metadata: Whether manifest.json exists in the releases path.
    """
    name: str
    repo: str
    subdir: str
    repos_parent: str
    project_type: Optional[str] = field(default=None, compare=False, repr=False)
    metadata_dir: Optional[str] = field(default=None, compare=False, repr=False)
    has_thunderstore_metadata: bool = field(default=False, compare=False, repr=False)

    @property
    def project_dir(self) -> str:
        """Full path to the project directory."""
        return os.path.join(self.repos_parent, self.repo, self.subdir)

    @property
    def repo_dir(self) -> str:
        """Full path to the repository directory."""
        return os.path.join(self.repos_parent, self.repo)

    @property
    def source_dir(self) -> Optional[str]:
        """Parent directory of the metadata folder, or None."""
        if self.metadata_dir:
            return os.path.dirname(self.metadata_dir)
        return None

    def get_releases_path(self, create: bool = False) -> Optional[str]:
        """Get the releases path for this project.

        Delegates to the module-level get_releases_path() function.
        """
        return get_releases_path(self.repos_parent, self.repo, self.name, create=create)

    def get_changelog_path(self) -> Optional[str]:
        release_dir = find_release_dir(self.repos_parent, self.repo, self.name, CHANGELOG_NAMES)
        if not release_dir:
            return None
        for name in CHANGELOG_NAMES:
            path = os.path.join(release_dir, name)
            if os.path.isfile(path):
                return path
        return None


# ---------------------------------------------------------------------------
# Metadata detection
# ---------------------------------------------------------------------------

def _has_mod_metadata(dir_path: str) -> bool:
    """Check if a directory contains valid project metadata."""
    patterns = get_all_metadata_patterns()
    try:
        for f in os.listdir(dir_path):
            for pattern in patterns:
                if fnmatch.fnmatch(f, pattern):
                    return True
    except (OSError, FileNotFoundError):
        pass
    return False


def find_mod_metadata_dir(project_path: str) -> Optional[str]:
    """Find the mod metadata directory within a project.

    Searches for any directory containing valid mod metadata
    (Info.json for mods, *.mod.json for bros).
    """
    skip_dirs = {'bin', 'obj', '.vs', 'packages', 'Properties'}

    for root, dirs, files in os.walk(project_path):
        depth = root[len(project_path):].count(os.sep)
        if depth > 3:
            dirs.clear()
            continue

        dirs[:] = [d for d in dirs if d not in skip_dirs]

        for d in dirs:
            dir_path = os.path.join(root, d)
            if _has_mod_metadata(dir_path):
                return dir_path

    if _has_mod_metadata(project_path):
        return project_path

    return None


def get_source_directory(project_path: str) -> Optional[str]:
    """Get the source directory containing the mod metadata folder."""
    metadata_dir = find_mod_metadata_dir(project_path)
    if metadata_dir:
        return os.path.dirname(metadata_dir)
    return None


def _has_csproj(project_path: str) -> bool:
    for root, dirs, files in os.walk(project_path):
        dirs[:] = [d for d in dirs if d not in ('bin', 'obj', '.vs', '.git')]
        if any(f.endswith('.csproj') for f in files):
            return True
    return False


def detect_project_type(project_path: str) -> Optional[str]:
    """Detect project type (mod, bro, json-bro, wardrobe) from metadata files.

    When types share a metadata pattern (bro and json-bro), a .csproj anywhere under
    project_path picks the type with code, and its absence the type without.
    """
    metadata_dir = find_mod_metadata_dir(project_path)
    if not metadata_dir:
        return None

    try:
        files = os.listdir(metadata_dir)
    except (OSError, FileNotFoundError):
        return None

    matches = [type_key for type_key, type_info in PROJECT_TYPES.items()
               if any(fnmatch.fnmatch(f, pattern) for f in files for pattern in type_info["metadata_patterns"])]
    if len(matches) > 1:
        has_code = _has_csproj(project_path)
        matches = [key for key in matches if PROJECT_TYPES[key]["has_code"] == has_code] or matches
    return matches[0] if matches else None


# ---------------------------------------------------------------------------
# Project discovery
# ---------------------------------------------------------------------------

def _is_direct_project(path: str) -> bool:
    """Check if a directory is itself a project.

    A directory is a direct project if:
    - It has .csproj or metadata files at depth 0 (directly in the dir), OR
    - It has a same-named subdirectory containing .csproj/metadata (standard
      ProjectName/ProjectName/*.csproj layout), OR
    - Any immediate subdirectory contains metadata files (e.g., _ModContent/Info.json)

    .csproj files in non-matching subdirectories do NOT count — this prevents
    group folders from being falsely detected as projects when their children
    have .csproj files at their root level.
    """
    name = os.path.basename(path)
    all_patterns = get_all_metadata_patterns() + ["*.csproj"]
    metadata_only = get_all_metadata_patterns()

    # Check depth 0: files directly in the directory
    try:
        for f in os.listdir(path):
            for pattern in all_patterns:
                if fnmatch.fnmatch(f, pattern):
                    return True
    except (OSError, FileNotFoundError):
        return False

    # Check depth 1: same-named subdirectory gets the full check (csproj + metadata)
    inner = os.path.join(path, name)
    if os.path.isdir(inner):
        try:
            for f in os.listdir(inner):
                for pattern in all_patterns:
                    if fnmatch.fnmatch(f, pattern):
                        return True
        except (OSError, FileNotFoundError):
            pass

    # Check depth 1: other subdirectories only match metadata (not .csproj)
    try:
        for d in os.listdir(path):
            if d == name:
                continue
            d_path = os.path.join(path, d)
            if not os.path.isdir(d_path):
                continue
            try:
                for f in os.listdir(d_path):
                    for pattern in metadata_only:
                        if fnmatch.fnmatch(f, pattern):
                            return True
            except (OSError, FileNotFoundError):
                pass
    except (OSError, FileNotFoundError):
        pass

    return False


def _has_src_project(path: str) -> bool:
    src = os.path.join(path, 'src')
    if not os.path.isdir(src):
        return False
    if find_mod_metadata_dir(src):
        return True
    for root, dirs, files in os.walk(src):
        if root[len(src):].count(os.sep) >= 2:
            dirs.clear()
        dirs[:] = [d for d in dirs if d not in ('bin', 'obj')]
        if any(f.endswith('.csproj') for f in files):
            return True
    return False


def repo_name_of(checkout: str) -> str:
    return checkout.replace('\\', '/').split('/.worktrees/')[0]


def git_output(path: str, *args: str) -> Optional[str]:
    """git's stdout for args run in path, or None when git fails or can't run."""
    try:
        result = subprocess.run(['git', '-C', path, *args], capture_output=True, text=True,
                                encoding='utf-8', errors='replace', timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 else None


def _git_ignored_entries(repo_path: str, names: list[str]) -> set[str]:
    if not names:
        return set()
    try:
        # NUL-separated: text mode writes \n as \r\n on Windows, and git would keep the \r in each path
        result = subprocess.run(
            ['git', '-C', repo_path, 'check-ignore', '-z', '--stdin'],
            input='\0'.join(names) + '\0', capture_output=True, text=True, encoding='utf-8', errors='replace',
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    return {entry.rstrip('/') for entry in result.stdout.split('\0') if entry}


def _top_level_candidates(repo_path: str) -> list[str]:
    try:
        items = [
            item for item in os.listdir(repo_path)
            if not (item.startswith('.') or item.startswith('_') or item in SKIP_DIRS)
            and os.path.isdir(os.path.join(repo_path, item))
        ]
    except (OSError, FileNotFoundError):
        return []
    ignored = _git_ignored_entries(repo_path, items)
    return [item for item in items if item not in ignored]


def _discover_in_directory(
    item: str,
    item_path: str,
    repo: str,
    repos_parent: str,
    ignored_projects: list[str],
) -> list[Project]:
    """Discover projects in a single top-level directory.

    If the directory is a direct project, or keeps its project under src/,
    returns it as a single Project.
    If it's a group folder (not a project itself, but contains project subdirs),
    returns each child project with subdir set to "group/child".
    """
    if _is_direct_project(item_path) or _has_src_project(item_path):
        if item in ignored_projects:
            return []
        project_type = detect_project_type(item_path)
        metadata_dir = find_mod_metadata_dir(item_path)
        return [Project(
            name=item,
            repo=repo,
            subdir=item,
            repos_parent=repos_parent,
            project_type=project_type,
            metadata_dir=metadata_dir,
        )]

    # Not a direct project — check for group (children that are projects)
    children = []
    try:
        for child in os.listdir(item_path):
            if child.startswith('.') or child.startswith('_') or child in SKIP_DIRS:
                continue
            child_path = os.path.join(item_path, child)
            if not os.path.isdir(child_path):
                continue
            if _is_direct_project(child_path):
                if child in ignored_projects:
                    continue
                project_type = detect_project_type(child_path)
                metadata_dir = find_mod_metadata_dir(child_path)
                children.append(Project(
                    name=child,
                    repo=repo,
                    subdir=os.path.join(item, child),
                    repos_parent=repos_parent,
                    project_type=project_type,
                    metadata_dir=metadata_dir,
                ))
    except (OSError, FileNotFoundError):
        pass

    return children


def find_projects(
    repos_parent: str,
    repos: list[str],
    require_metadata: bool = False,
    exclude_with_metadata: bool = False,
) -> list['Project']:
    """Find projects in the given repos.

    Supports both flat layouts (ProjectName directly in repo) and grouped
    layouts (GroupName/ProjectName in repo).

    Args:
        repos_parent: Parent directory containing all repos
        repos: List of repo names to search
        require_metadata: If True, only return projects WITH Thunderstore metadata
        exclude_with_metadata: If True, only return projects WITHOUT Thunderstore metadata

    Returns:
        List of Project objects, sorted by name.
    """
    projects: list[Project] = []
    seen_dirs: set[str] = set()

    for repo in repos:
        ignored_projects = get_ignored_projects(repo_name_of(repo))
        repo_path = os.path.join(repos_parent, repo)
        if not os.path.exists(repo_path):
            continue

        in_repo = _discover_repo(repos_parent, repo, [])
        names = [p.name for p in in_repo]

        for project in in_repo:
            if project.name in ignored_projects:
                continue
            real_dir = os.path.realpath(project.project_dir)
            if real_dir in seen_dirs:
                continue
            seen_dirs.add(real_dir)

            project.has_thunderstore_metadata = get_releases_path(
                repos_parent, repo, project.name, _repo_project_names=names,
            ) is not None
            if require_metadata and not project.has_thunderstore_metadata:
                continue
            if exclude_with_metadata and project.has_thunderstore_metadata:
                continue
            projects.append(project)

    return sorted(projects, key=lambda p: p.name)


def _discover_repo(repos_parent: str, repo: str, ignored_projects: list[str]) -> list[Project]:
    repo_path = os.path.join(repos_parent, repo)
    discovered: list[Project] = []
    for item in _top_level_candidates(repo_path):
        discovered.extend(_discover_in_directory(
            item, os.path.join(repo_path, item), repo, repos_parent, ignored_projects,
        ))
    return discovered


def repos_for_named_lookup(repos_parent: str) -> list[str]:
    repos = get_configured_repos()
    if not repos:
        try:
            repos = [d for d in os.listdir(repos_parent) if os.path.isdir(os.path.join(repos_parent, d))]
        except OSError:
            repos = []
    current = detect_current_repo(repos_parent) or _unregistered_checkout(repos_parent)
    if current:
        repos = [current] + [r for r in repos if r != repo_name_of(current)]
    return repos


def _unregistered_checkout(repos_parent: str) -> Optional[str]:
    toplevel = (git_output(os.getcwd(), 'rev-parse', '--show-toplevel') or '').strip()
    if not toplevel:
        return None
    entry = repo_entry(repos_parent, toplevel)
    if not os.path.isabs(entry) or _parts_inside(os.path.abspath(repos_parent), entry) is not None:
        return None
    return entry


def find_project_by_name(
    repos_parent: str,
    project_name: str,
    repos: Optional[list[str]] = None,
) -> Optional['Project']:
    """Find a single project by name in repos, by default repos_for_named_lookup()'s."""
    if repos is None:
        repos = repos_for_named_lookup(repos_parent)

    all_projects = find_projects(repos_parent, repos)
    for project in all_projects:
        if project.name == project_name:
            return project

    return None


def count_projects_in_repo(repos_parent: str, repo: str) -> int:
    """Count the number of projects in a single repo (including grouped and ignored ones)."""
    if not os.path.exists(os.path.join(repos_parent, repo)):
        return 0
    return len(_discover_repo(repos_parent, repo, []))


# ---------------------------------------------------------------------------
# Release path resolution
# ---------------------------------------------------------------------------

def find_release_dir(
    repos_parent: str, repo: str, project_name: str, filenames: tuple[str, ...],
    _repo_project_names: Optional[list[str]] = None,
) -> Optional[str]:
    repo_path = os.path.join(repos_parent, repo)
    folders = [os.path.join(repo_path, name) for name in RELEASE_FOLDER_NAMES]

    def holds(path: str) -> bool:
        return any(os.path.isfile(os.path.join(path, f)) for f in filenames)

    for folder in folders:
        own = os.path.join(folder, project_name)
        if holds(own):
            return own

    names = _repo_project_names
    for folder in folders:
        if not holds(folder):
            continue
        if names is None:
            names = [p.name for p in _discover_repo(repos_parent, repo, [])]
        without_own = {n for n in names if not os.path.isdir(os.path.join(folder, n))}
        if without_own == {project_name}:
            return folder
    return None


def get_releases_path(
    repos_parent: str, repo: str, project_name: str, create: bool = False,
    _repo_project_names: Optional[list[str]] = None,
) -> Optional[str]:
    """The folder holding a project's manifest.json, or with create where new metadata goes.

    New metadata always goes in <folder>/<project>/: the project's existing one, else one in
    the first of Releases and Release that exists, else in Releases.
    """
    if not create:
        return find_release_dir(repos_parent, repo, project_name, ('manifest.json',), _repo_project_names)

    repo_path = os.path.join(repos_parent, repo)
    folders = [os.path.join(repo_path, name) for name in RELEASE_FOLDER_NAMES]
    for folder in folders:
        if os.path.isdir(os.path.join(folder, project_name)):
            return os.path.join(folder, project_name)
    for folder in folders:
        if os.path.isdir(folder):
            return os.path.join(folder, project_name)
    return os.path.join(folders[0], project_name)


# ---------------------------------------------------------------------------
# Repo detection
# ---------------------------------------------------------------------------

WSL_MOUNT = '/mnt'


def _normalize_wsl_path(path: str) -> tuple[str, Optional[str]]:
    """Normalize a path for WSL/Windows cross-compatibility.

    Returns (primary_path, alt_path) where primary uses /mnt/X/ format
    and alt uses X:/ format (or None if not a drive path).
    """
    alt = None
    match = re.match(r'^([a-z]):/(.*)', path)
    if match:
        path = f'{WSL_MOUNT}/{match.group(1)}/{match.group(2)}'
    else:
        match = re.match(rf'^{re.escape(WSL_MOUNT)}/([a-z])/(.*)', path)
        if match:
            alt = f'{match.group(1)}:/{match.group(2)}'
    return path, alt


def local_path(path: str) -> str:
    forward = path.replace('\\', '/')
    if not re.match(r'^[A-Za-z]:/', forward) or not is_wsl():
        return path
    return _normalize_wsl_path(forward[0].lower() + forward[1:])[0]


def is_windows_path(path: str) -> bool:
    """A path in Windows drive form, or under WSL in its /mnt/<drive>/ form."""
    forward = path.replace('\\', '/')
    return bool(re.match(r'^[A-Za-z]:/', forward)
                or (is_wsl() and re.match(rf'^{re.escape(WSL_MOUNT)}/[A-Za-z](/|$)', forward)))


def build_path(path: str) -> str:
    alt = _normalize_wsl_path(path)[1]
    if not alt or not is_wsl():
        return path
    return alt[0].upper() + alt[1:]


def _is_within(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip('/') + '/')


def _worktree_checkout(repo_path: str, repo: str, rest: list[str]) -> str:
    if len(rest) >= 2 and rest[0].lower() == '.worktrees':
        wt_root = os.path.join(repo_path, '.worktrees')
        for name in os.listdir(wt_root):
            if name.lower() == rest[1].lower() and os.path.isdir(os.path.join(wt_root, name)):
                return f"{repo}/.worktrees/{name}"
    return repo


def _parts_inside(path: str, root: str) -> Optional[list[str]]:
    path = os.path.abspath(path)
    root = os.path.abspath(root)
    if os.path.normcase(path) == os.path.normcase(root):
        return []
    prefix = root.rstrip(os.sep) + os.sep
    if not os.path.normcase(path).startswith(os.path.normcase(prefix)):
        return None
    return path[len(prefix):].split(os.sep)


def is_repo_path(value: str) -> bool:
    return (os.path.isabs(value) or '/' in value or '\\' in value
            or value in ('.', '..') or value.startswith('~'))


def repo_entry(repos_parent: str, value: str) -> str:
    if not is_repo_path(value):
        return value
    path = os.path.abspath(os.path.expanduser(local_path(value)))
    if _parts_inside(path, repos_parent) == [os.path.basename(path)]:
        return os.path.basename(path)
    return path.replace('\\', '/')


def same_repo_entry(repos_parent: Optional[str], stored: str, entry: str) -> bool:
    """Whether a stored repos entry names the same repo as entry, a repo_entry() value."""
    stored = local_path(stored)
    stored = repo_entry(repos_parent, stored) if repos_parent else stored
    return os.path.normcase(stored) == os.path.normcase(entry)


def detect_current_repo(repos_parent: str) -> Optional[str]:
    """Detect the checkout holding cwd: "<repo>", or "<repo>/.worktrees/<name>" inside a worktree.

    A configured repo given as an absolute path is returned as that path.
    """
    cwd = os.getcwd()

    for entry in get_configured_repos():
        if os.path.isabs(entry):
            rest = _parts_inside(cwd, entry)
            if rest is not None:
                return _worktree_checkout(entry, entry, rest)

    cwd_original = os.path.abspath(cwd).replace('\\', '/')
    repos_original = os.path.abspath(repos_parent).replace('\\', '/')

    cwd_abs, cwd_abs_alt = _normalize_wsl_path(cwd_original.lower())
    repos_abs, repos_abs_alt = _normalize_wsl_path(repos_original.lower())

    cwd_orig_normalized, _ = _normalize_wsl_path(cwd_original.lower())
    repos_orig_normalized, _ = _normalize_wsl_path(repos_original.lower())

    try:
        is_inside = False
        rel_path_lower = None
        rel_path_original = None

        if _is_within(cwd_abs, repos_abs):
            is_inside = True
            rel_path_lower = cwd_abs[len(repos_abs):].lstrip('/')
            if _is_within(cwd_orig_normalized, repos_orig_normalized):
                rel_path_original = cwd_original[len(repos_original):].lstrip('/')
        elif cwd_abs_alt and repos_abs_alt and _is_within(cwd_abs_alt, repos_abs_alt):
            is_inside = True
            rel_path_lower = cwd_abs_alt[len(repos_abs_alt):].lstrip('/')

        if not is_inside or not rel_path_lower:
            return None

        rel_parts = (rel_path_original or rel_path_lower).split('/')
        repo_name = rel_parts[0]

        if not repo_name:
            return None

        try:
            actual_dirs = os.listdir(repos_parent)
            for dir_name in actual_dirs:
                if dir_name.lower() == repo_name.lower():
                    repo_path = os.path.join(repos_parent, dir_name)
                    if os.path.isdir(repo_path):
                        return _worktree_checkout(repo_path, dir_name, rel_parts[1:])
        except (OSError, FileNotFoundError):
            pass

        return None
    except (ValueError, OSError):
        return None


def get_repos_to_search(
    repos_parent: str, use_all_repos: bool = False
) -> tuple[Optional[list[str]], bool]:
    """Get list of repos to search for projects.

    Returns:
        Tuple of (repos_list, is_single_repo)
    """
    if use_all_repos:
        repos = get_configured_repos()
        if not repos:
            return None, False
        return repos, False

    current_repo = detect_current_repo(repos_parent)
    if current_repo:
        return [current_repo], True

    repos = get_configured_repos()
    if repos:
        return repos, False

    return None, False
