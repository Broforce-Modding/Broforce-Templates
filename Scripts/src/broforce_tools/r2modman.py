"""Install Thunderstore packages into an r2modman profile as r2modman 3.2.20 does.

The install rules, cache layout and mods.yml format follow r2modman's source at tag v3.2.20; a change
to any of them in r2modman has to follow here.
"""
import functools
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import yaml

from .paths import is_windows, is_wsl
from .project import is_windows_path, local_path
from .templates import resolve_build_props
from .thunderstore import download_package, fetch_community_listing, latest_version, umask_mode

GAME_FOLDER = 'Broforce'
DEFAULT_PROFILE = 'Default'
DATA_FOLDER = 'r2modmanPlus-local'
FLATPAK_APP_ID = 'io.github.ebkr.r2modman'

# Packages r2modman installs with its UMM loader installer rather than the install rules
MOD_LOADER_PACKAGES = frozenset({'umm-umm'})
UMM_TRACKED = ('UMM/Core', 'doorstop_config.ini', 'winhttp.dll', '.doorstop_version', 'doorstop_libs', 'run_umm.sh')

# ecosystem.json games.broforce installRules; every one tracks by subdir, UMM/Mods is the default location
RULE_ROUTES = ('UMM/Mods', 'UMM/BroMaker_Storage', 'UMM/DM_Wardrobes')
DEFAULT_ROUTE = 'UMM/Mods'
UNINSTALL_SEARCH_DIRS = ('BepInEx', 'shimloader', 'UMM')

MODS_FILE = 'mods.yml'
WSL_CMD_TIMEOUT = 10
INSTALLATION_STATE = ('_state', 'installation_state.yml')
INSTALLATION_STATE_SEED = 'currentState: []\n'


class InstallError(Exception):
    """An install that cannot go ahead; the message is the user-facing reason."""


WSL_CMD = '/mnt/c/Windows/System32/cmd.exe'


@functools.lru_cache(maxsize=None)
def wsl_windows_env(name: str) -> Optional[str]:
    """Windows' value of the environment variable name, as WSL mounts it, else None."""
    # Interop runs cmd.exe; with interop off, or no cmd.exe, the exec fails
    try:
        # /u writes UTF-16-LE to a pipe; without it cmd.exe writes the console code page, losing what it can't encode
        result = subprocess.run([shutil.which('cmd.exe') or WSL_CMD, '/u', '/d', '/c', f'echo %{name}%'],
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=WSL_CMD_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    value = result.stdout.decode('utf-16-le', errors='replace').strip()
    if result.returncode or not value or '%' in value:
        return None
    return local_path(value)


def standard_root() -> Path:
    """The folder r2modman keeps Broforce's cache and profiles in: Windows r2modman's on Windows and WSL,
    else native r2modman's, else Flatpak r2modman's."""
    if is_windows():
        appdata = os.environ.get('APPDATA')
        return (Path(appdata) if appdata else Path.home() / 'AppData' / 'Roaming') / DATA_FOLDER / GAME_FOLDER
    appdata = wsl_windows_env('APPDATA') if is_wsl() else None
    if appdata:
        return Path(appdata) / DATA_FOLDER / GAME_FOLDER
    xdg = os.environ.get('XDG_CONFIG_HOME')
    native = (Path(xdg) if xdg else Path.home() / '.config') / DATA_FOLDER
    flatpak = Path.home() / '.var' / 'app' / FLATPAK_APP_ID
    if not native.is_dir() and flatpak.is_dir():
        return flatpak / 'config' / DATA_FOLDER / GAME_FOLDER
    return native / GAME_FOLDER


def _same_path(a: Path, b: Path) -> bool:
    a, b = os.path.normcase(os.path.abspath(a)), os.path.normcase(os.path.abspath(b))
    return a.lower() == b.lower() if is_windows_path(a) and is_windows_path(b) else a == b


@dataclass(frozen=True)
class ProfileTarget:
    root: Path
    name: str

    @property
    def path(self) -> Path:
        return self.root / 'profiles' / self.name

    @property
    def cache(self) -> Path:
        return self.root / 'cache'


def profile_in(broforce_path: str) -> Optional[ProfileTarget]:
    """The profile a BroforcePath ending profiles/<name>/UMM names, in either slash style, else None."""
    normalized = broforce_path.replace('\\', '/').rstrip('/')
    flags = re.IGNORECASE if is_windows() or is_windows_path(normalized) else 0
    match = re.match(r'^(.+)/profiles/([^/]+)/UMM$', normalized, flags)
    return ProfileTarget(Path(match.group(1)), match.group(2)) if match else None


def select_profile(start_dir: str, profile_name: Optional[str]) -> ProfileTarget:
    """The profile to install into, from --profile and the BroforcePath the props resolver gives for start_dir."""
    if profile_name is not None and (not profile_name.strip() or profile_name in ('.', '..')
                                     or re.search(r'[/\\]', profile_name)):
        raise InstallError(f"'{profile_name}' is not a profile name")

    props = resolve_build_props(start_dir)
    broforce_path = local_path(props.get('BroforcePath')) if props.is_set_by_props('BroforcePath') else None
    named = profile_in(broforce_path) if broforce_path else None

    if named:
        target = ProfileTarget(named.root, profile_name or named.name)
    elif profile_name or not broforce_path:
        target = ProfileTarget(standard_root(), profile_name or DEFAULT_PROFILE)
    else:
        raise InstallError(f"BroforcePath {broforce_path} is not an r2modman profile's UMM folder "
                           f"(.../profiles/<name>/UMM); pass --profile <name> to install into a profile "
                           f"under {standard_root()}")

    if not target.path.is_dir() and not _same_path(target.root, standard_root()):
        raise InstallError(f"Profile folder {target.path} does not exist; create the profile in r2modman first")
    return target


def version_string(version_number: Optional[str]) -> str:
    """The version as r2modman's VersionNumber prints it, which names its cache folder."""
    parts = (version_number or '').split('.')
    try:
        if len(parts) == 3:
            return '.'.join(str(int(p or 0)) for p in parts)
    except ValueError:
        pass
    return '0.0.0'


@dataclass(frozen=True)
class Resolved:
    package: dict
    version: dict

    @property
    def full_name(self) -> str:
        return self.package['full_name']

    @property
    def version_number(self) -> str:
        return version_string(self.version.get('version_number'))

    @property
    def dependencies(self) -> list:
        return list(self.version.get('dependencies') or [])

    @property
    def dependency_string(self) -> str:
        return f"{self.full_name}-{self.version_number}"


def split_dependency(dependency: str) -> tuple[str, str]:
    """(Owner-Name, version) of a dependency string; owners may hold hyphens."""
    parts = dependency.split('-')
    if len(parts) < 3:
        raise InstallError(f"Invalid dependency string '{dependency}'")
    return '-'.join(parts[:-1]), parts[-1]


def _dependency_set(resolved: Resolved, index: dict, builder: list) -> None:
    # Every dependency at its latest version whatever the pin; a name the listing lacks is dropped, as r2modman does
    found: list = []
    for dependency in resolved.dependencies:
        name, _ = split_dependency(dependency)
        package = index.get(name)
        latest = latest_version(package) if package else None
        if latest and all(f.full_name != name for f in found):
            found.append(Resolved(package, latest))
    seen = {r.full_name for r in builder}
    found = [f for f in found if f.full_name not in seen]
    builder.extend(found)
    for dependency in found:
        _dependency_set(dependency, index, builder)


def resolve_packages(listing: list, name: str, version: Optional[str], installed: set) -> list:
    """The named package and the dependencies to install with it, each dependency before its dependents."""
    index = {p.get('full_name'): p for p in listing if isinstance(p, dict) and p.get('full_name')}
    package = index.get(name)
    if package is None:
        raise InstallError(f"No package {name} in Thunderstore's Broforce community; 'bt search' lists them")
    if version is None:
        entry = latest_version(package)
        if entry is None:
            raise InstallError(f"{name} has no active version; 'bt search' lists the packages")
    else:
        entry = next((v for v in package.get('versions') or [] if v.get('version_number') == version), None)
        if entry is None:
            raise InstallError(f"{name} has no version {version}; 'bt search' shows its latest")
    named = Resolved(package, entry)

    # As r2modman's INSTALL_SPECIFIC: the walk goes through installed dependencies, which alone are skipped
    walked: list = []
    _dependency_set(named, index, walked)
    by_name = {r.full_name: r for r in walked}
    chosen = {n for n in by_name if n not in installed and n != name}

    ordered: list = []
    visited: set = set()

    def visit(resolved: Resolved) -> None:
        visited.add(resolved.full_name)
        for dependency in resolved.dependencies:
            dep_name, _ = split_dependency(dependency)
            if dep_name in by_name and dep_name not in visited:
                visit(by_name[dep_name])
        if resolved.full_name in chosen:
            ordered.append(resolved)

    visit(named)
    return ordered + [named]


def cache_folder(target: ProfileTarget, resolved: Resolved) -> Path:
    return target.cache / resolved.full_name / resolved.version_number


def online_marker(target: ProfileTarget, resolved: Resolved) -> Path:
    return target.cache / '_state' / 'online' / resolved.dependency_string


def cache_package(target: ProfileTarget, resolved: Resolved) -> None:
    """Download and extract the package into the cache unless its folder exists, marking a download as online."""
    folder = cache_folder(target, resolved)
    if folder.is_dir():
        return
    download_package(resolved.version['download_url'], str(folder))
    marker = online_marker(target, resolved)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_bytes(b'')


def _is_dir(path: str) -> bool:
    return os.path.isdir(path) and not os.path.islink(path)


def _copy_into(source: str, dest: str) -> None:
    """Copy a file, or merge a folder's tree over dest, overwriting what is there."""
    if _is_dir(source):
        shutil.copytree(source, dest, dirs_exist_ok=True)
    else:
        shutil.copy(source, dest)


def _install_intent(folder: str) -> dict:
    """Each install rule's sources: top-level files go to the default route, a rule-named folder to its rule."""
    intent: dict = {}
    entries = sorted(os.listdir(folder))
    for entry in entries:
        path = os.path.join(folder, entry)
        if not _is_dir(path):
            intent.setdefault(DEFAULT_ROUTE, []).append(path)
    for entry in entries:
        path = os.path.join(folder, entry)
        if not _is_dir(path):
            continue
        route = next((r for r in RULE_ROUTES if r.rsplit('/', 1)[-1].lower() == entry.lower()), None)
        if route:
            intent.setdefault(route, []).append(path)
        else:
            for nested_route, sources in _install_intent(path).items():
                intent.setdefault(nested_route, []).extend(sources)
    return intent


def _install_plugin(profile: Path, source_folder: Path, name: str) -> None:
    for route, sources in _install_intent(str(source_folder)).items():
        subdir = profile.joinpath(*route.split('/'), name)
        subdir.mkdir(parents=True, exist_ok=True)
        for source in sources:
            # A file outside every rule folder lands flat in the subdir, whatever folder held it
            if not _is_dir(source):
                shutil.copy(source, subdir / os.path.basename(source))
                continue
            for content in sorted(os.listdir(source)):
                _copy_into(os.path.join(source, content), str(subdir / content))


def _uninstall_plugin(profile: Path, name: str) -> None:
    for search in UNINSTALL_SEARCH_DIRS:
        search_dir = profile / search
        if not _is_dir(str(search_dir)):
            continue
        for child in os.listdir(search_dir):
            folder = search_dir / child / name
            if _is_dir(str(search_dir / child)) and _is_dir(str(folder)):
                shutil.rmtree(folder)


def _install_loader(profile: Path, source_folder: Path) -> None:
    for tracked in UMM_TRACKED:
        source = source_folder.joinpath(*tracked.split('/'))
        if not source.exists():
            continue
        dest = profile.joinpath(*tracked.split('/'))
        dest.parent.mkdir(parents=True, exist_ok=True)
        _copy_into(str(source), str(dest))


def _uninstall_loader(profile: Path) -> None:
    for tracked in UMM_TRACKED:
        path = profile.joinpath(*tracked.split('/'))
        if _is_dir(str(path)):
            shutil.rmtree(path)
        elif path.exists() or path.is_symlink():
            path.unlink()


def _disable_plugin(profile: Path, name: str) -> None:
    # r2modman disables a subdir-tracked mod by renaming each of its files to <file>.old
    for route in RULE_ROUTES:
        folder = profile.joinpath(*route.split('/'), name)
        if not _is_dir(str(folder)):
            continue
        for dirpath, _, files in os.walk(folder):
            for file in files:
                if not file.lower().endswith('.old'):
                    os.rename(os.path.join(dirpath, file), os.path.join(dirpath, file + '.old'))


def manifest_entry(resolved: Resolved, online: bool, installed_at: int) -> dict:
    """An r2modman ManifestV2 entry for mods.yml, keys in the class's field order."""
    major, minor, patch = (int(p) for p in resolved.version_number.split('.'))
    return {
        'manifestVersion': 1,
        'name': resolved.full_name,
        'authorName': resolved.package.get('owner', ''),
        'websiteUrl': resolved.package.get('package_url', ''),
        'displayName': resolved.package.get('name', ''),
        'description': resolved.version.get('description', ''),
        'gameVersion': '0',
        'networkMode': 'both',
        'packageType': 'other',
        'installMode': 'managed',
        'installedAtTime': installed_at,
        'loaders': [],
        'dependencies': resolved.dependencies,
        'incompatibilities': [],
        'optionalDependencies': [],
        'versionNumber': {'major': major, 'minor': minor, 'patch': patch},
        'enabled': True,
        'onlineSource': online,
        'trustedPackage': False,
    }


class _Dumper(yaml.SafeDumper):
    # r2modman's js-yaml indents a sequence under its key and never writes anchors
    def increase_indent(self, flow=False, indentless=False):
        return super().increase_indent(flow, False)

    def ignore_aliases(self, data):
        return True


def read_mod_list(profile: Path) -> list:
    path = profile / MODS_FILE
    if not path.exists():
        return []
    try:
        mods = yaml.safe_load(path.read_text(encoding='utf-8'))
    except (yaml.YAMLError, UnicodeDecodeError) as e:
        raise InstallError(f"{path} is not valid YAML: {e}") from e
    if mods is None:
        return []
    if not isinstance(mods, list) or not all(isinstance(m, dict) for m in mods):
        raise InstallError(f"{path} is not a list of mods")
    return mods


def disabled_in(broforce_path: str, full_name: str) -> Optional[ProfileTarget]:
    profile = profile_in(local_path(broforce_path))
    if profile is None:
        return None
    try:
        mods = read_mod_list(profile.path)
    except (InstallError, OSError):
        return None
    return profile if any(m.get('name') == full_name and m.get('enabled') is False for m in mods) else None


def write_mod_list(profile: Path, mods: list) -> None:
    path = profile / MODS_FILE
    text = yaml.dump(mods, Dumper=_Dumper, sort_keys=False, allow_unicode=True, default_flow_style=False)
    fd, partial = tempfile.mkstemp(dir=str(profile), prefix=f".{MODS_FILE}.", suffix='.partial')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
        os.chmod(partial, umask_mode(0o666))
        os.replace(partial, path)
    finally:
        if os.path.exists(partial):
            os.remove(partial)


@dataclass(frozen=True)
class InstallPlan:
    target: ProfileTarget
    packages: list


def plan_install(name: str, version: Optional[str], profile_name: Optional[str], start_dir: str) -> InstallPlan:
    """Pick the profile and resolve every package; reads the profile and the listing, writes nothing."""
    target = select_profile(start_dir, profile_name)
    installed = {m.get('name') for m in read_mod_list(target.path)}
    packages = resolve_packages(fetch_community_listing(), name, version, installed)
    return InstallPlan(target, packages)


def execute_install(plan: InstallPlan) -> list:
    """Cache every package, then install each into the profile in order; returns the installed packages."""
    target = plan.target
    for resolved in plan.packages:
        cache_package(target, resolved)

    profile = target.path
    profile.mkdir(parents=True, exist_ok=True)
    mods = read_mod_list(profile)
    disabled = {m.get('name') for m in mods if not m.get('enabled')}
    installed = []
    try:
        for resolved in plan.packages:
            name = resolved.full_name
            position = next((i for i, m in enumerate(mods) if m.get('name') == name), -1)
            is_loader = name.lower() in MOD_LOADER_PACKAGES
            if is_loader:
                _uninstall_loader(profile)
            else:
                _uninstall_plugin(profile, name)
            if position >= 0:
                del mods[position]

            source = cache_folder(target, resolved)
            if is_loader:
                _install_loader(profile, source)
            else:
                _install_plugin(profile, source, name)
            entry = manifest_entry(resolved, online_marker(target, resolved).exists(), 0)
            if position >= 0:
                mods.insert(position, entry)
            else:
                mods.append(entry)
            if name in disabled:
                if not is_loader:
                    _disable_plugin(profile, name)
                entry['enabled'] = False
            entry['installedAtTime'] = int(time.time() * 1000)
            installed.append(resolved)
    finally:
        # As r2modman, mods.yml records whatever installed before a failure
        write_mod_list(profile, mods)

    state = profile.joinpath(*INSTALLATION_STATE)
    if not state.exists():
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(INSTALLATION_STATE_SEED, encoding='utf-8')
    return installed
