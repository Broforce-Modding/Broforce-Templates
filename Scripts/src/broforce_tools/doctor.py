"""bt doctor: read-only checks that the current repo is set up to build, each with the fix for a failure."""
import json
import os
import re
import shlex
import shutil
import subprocess
from dataclasses import asdict, dataclass
from typing import Callable, Optional

from . import output, r2modman, sync
from .colors import ARROW, CHECK, CROSS, WARNING_ICON, Colors
from .config import get_config_file, get_configured_repos, get_nix_config_file
from .paths import TemplatesDirNotFound, get_repos_parent, get_templates_dir, is_windows
from .project import detect_current_repo, find_projects, repo_name_of
from .project_types import PROJECT_TYPES
from .templates import LIBPATH_USER_SET, LOCAL_PROPS_NAME, BuildProps, repo_of, resolve_build_props
from .thunderstore import (CSPROJ_LIBRARY_DEPENDENCIES, THUNDERSTORE_PACKAGES, compare_versions, parse_version,
                           referenced_libraries)

PASS, WARN, FAIL = 'pass', 'warn', 'fail'

SUBPROCESS_TIMEOUT = 60

PROC_VERSION = '/proc/version'


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    message: str
    fix: Optional[str] = None


# Given the canonical path of a shared build file, the bt templates folder and repos_parent: the file's source.
SharedSource = Callable[[str, Optional[str], Optional[str]], Optional[str]]
# Given a source, its canonical path and repos_parent: what brings the source up to a higher-revision repo copy.
NewerHint = Callable[[str, str, Optional[str]], str]


def _config_check() -> tuple[Check, Optional[str]]:
    """The config check, and repos_parent when it is an existing folder."""
    broken = []
    for path in (get_nix_config_file(), get_config_file()):
        if not path.exists():
            continue
        try:
            with open(path, encoding='utf-8-sig') as f:
                data = json.load(f)
        except (OSError, ValueError) as e:
            broken.append(f"{path} cannot be read: {e}")
            continue
        if not isinstance(data, dict):
            broken.append(f"{path} does not hold a JSON object")

    try:
        repos_parent = str(get_repos_parent())
    except TemplatesDirNotFound as e:
        return Check('config', FAIL, '; '.join(broken + [str(e)]), "bt config set repos_parent <path>"), None
    if not os.path.isdir(repos_parent):
        return Check('config', FAIL, '; '.join(broken + [f"repos_parent {repos_parent} is not an existing folder"]),
                     "bt config set repos_parent <path>"), None
    if broken:
        return Check('config', FAIL, '; '.join(broken), "fix the JSON in the file named, or remove it"), repos_parent
    return Check('config', PASS, f"repos_parent {repos_parent}"), repos_parent


def _same_dir(a: str, b: str) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def _registered_check(repo_path: str, repos_parent: Optional[str]) -> Check:
    checkout = repo_name_of(repo_path)
    for entry in get_configured_repos():
        entry_path = os.path.expanduser(entry)
        if not os.path.isabs(entry_path):
            if not repos_parent:
                continue
            entry_path = os.path.join(repos_parent, entry_path)
        if _same_dir(entry_path, checkout):
            return Check('repo', PASS, f"{checkout} is registered as {entry}")
    return Check('repo', FAIL, f"{checkout} is not registered", f"bt config add-repo {checkout}")


def _libpath_check(build: BuildProps) -> Check:
    lib_path = build.get('LibPath') or ''
    if os.path.isdir(lib_path):
        return Check('LibPath', PASS, lib_path)
    # BroforceModBuild.targets' BRO0003 texts
    if build.get(LIBPATH_USER_SET) == 'true':
        fix = (f"LibPath is set to {lib_path} but that directory does not exist. Set LibPath in "
               f"LocalBroforcePath.props or BroforceGlobal.props to the libs folder of a BroforceMods or "
               f"Broforce-Templates clone.")
    else:
        fix = (f"LibPath does not exist: {lib_path}. Clone BroforceMods beside this repo, or set LibPath in "
               f"LocalBroforcePath.props to the libs folder of a BroforceMods or Broforce-Templates clone.")
    return Check('LibPath', FAIL, f"{lib_path} is not an existing folder", fix)


def _broforce_path_check(build: BuildProps, repo_path: str) -> Check:
    if not build.props_files:
        return Check('BroforcePath', FAIL, f"no {LOCAL_PROPS_NAME} or BroforceGlobal.props found at or above "
                                           f"{repo_path}", "bt init-repo")
    broforce_path = build.get('BroforcePath') or ''
    set_by_props = build.is_set_by_props('BroforcePath')
    if not os.path.isdir(broforce_path):
        origin = '' if set_by_props else " (the Steam default: no props file sets BroforcePath)"
        message = f"{broforce_path} is not an existing folder{origin}"
        if set_by_props and r2modman.profile_in(broforce_path):
            fix = "bt install UMM-UMM"
        elif not os.path.isfile(os.path.join(repo_path, LOCAL_PROPS_NAME)):
            fix = "bt init-repo"
        else:
            fix = (f"set BroforcePath in {os.path.join(repo_path, LOCAL_PROPS_NAME)} to the Broforce folder, "
                   f"or to an r2modman profile's UMM folder")
        return Check('BroforcePath', FAIL, message, fix)
    umm = os.path.join(broforce_path, 'Core', 'UnityModManager.dll')
    if r2modman.profile_in(broforce_path) and not os.path.isfile(umm):
        return Check('BroforcePath', FAIL, f"{broforce_path} has no Unity Mod Manager: {umm} does not exist",
                     "bt install UMM-UMM")
    if not os.path.isdir(os.path.join(broforce_path, 'Mods')):
        return Check('BroforcePath', WARN, f"{broforce_path} has no UMM Mods folder",
                     "bt install a library, or launch the game once through r2modman")
    return Check('BroforcePath', PASS, broforce_path)


def _props_check(build: BuildProps) -> Check:
    if build.parse_errors:
        return Check('props', FAIL,
                     '; '.join(f"{path} cannot be parsed: {error}" for path, error in build.parse_errors),
                     '; '.join(f"fix the XML in {path}" for path, _ in build.parse_errors))
    if build.skipped:
        return Check('props', WARN, '; '.join(build.skipped),
                     "the other checks read the props without it; confirm by hand that the build gets the value "
                     "it needs")
    return Check('props', PASS, ', '.join(build.props_files) if build.props_files else "no props file to read")


def installed_version(dll: str) -> tuple[Optional[str], str]:
    """The Version in the Info.json beside dll, or None with why it can't be read."""
    info = os.path.join(os.path.dirname(dll), 'Info.json')
    try:
        with open(info, encoding='utf-8-sig') as f:
            data = json.load(f)
    except FileNotFoundError:
        return None, f"no Info.json beside {dll}"
    except (OSError, ValueError) as e:
        return None, f"{info} cannot be read: {e}"
    version = data.get('Version') if isinstance(data, dict) else None
    if not isinstance(version, str) or not version:
        return None, f"{info} has no Version"
    return version, ''


def _library_checks(build: BuildProps, repos_parent: str, repo_entry: str) -> list[Check]:
    users: dict[str, list[str]] = {}
    for project in find_projects(repos_parent, [repo_entry]):
        for library in referenced_libraries(project.project_dir):
            users.setdefault(library, []).append(project.name)

    checks = []
    for library, package_key in CSPROJ_LIBRARY_DEPENDENCIES:
        if library not in users:
            continue
        fix = f"bt install {'-'.join(THUNDERSTORE_PACKAGES[package_key])}"
        dll = build.get(f'{library}Path') or ''
        referenced = f"referenced by {', '.join(users[library])}"
        if not os.path.isfile(dll):
            checks.append(Check(library, FAIL, f"{dll} does not exist ({referenced})", fix))
            continue
        version, problem = installed_version(dll)
        if version is None:
            checks.append(Check(library, FAIL, f"{problem} ({referenced})", fix))
            continue
        minimum = PROJECT_TYPES['bro']['min_library_versions'][library] if library == 'BroMakerLib' else None
        if minimum and parse_version(version) and compare_versions(version, minimum) < 0:
            checks.append(Check(library, FAIL, f"{version} at {dll}, below {minimum}, the lowest the templates build "
                                               f"against ({referenced})",
                                f"{fix}, to update {library} {version} to {minimum} or later"))
            continue
        checks.append(Check(library, PASS, f"{version} at {dll}"))
    return checks


def _run(command: list[str]) -> Optional[str]:
    """command's stdout when it succeeds, else None; nothing it prints reaches bt's own output."""
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                encoding='utf-8', errors='replace', timeout=SUBPROCESS_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 else None


def _vswhere_msbuild() -> Optional[str]:
    program_files = os.environ.get('ProgramFiles(x86)') or r'C:\Program Files (x86)'
    vswhere = os.path.join(program_files, 'Microsoft Visual Studio', 'Installer', 'vswhere.exe')
    if not os.path.isfile(vswhere):
        return None
    # Without -products, vswhere finds only full Visual Studio, never the Build Tools
    found = _run([vswhere, '-latest', '-products', '*', '-requires', 'Microsoft.Component.MSBuild',
                  '-find', r'MSBuild\**\Bin\MSBuild.exe'])
    msbuild = next((line.strip() for line in (found or '').splitlines() if line.strip()), None)
    if not msbuild:
        return None
    amd64 = os.path.join(os.path.dirname(msbuild), 'amd64', 'MSBuild.exe')
    return amd64 if os.path.isfile(amd64) else msbuild


def _is_wsl() -> bool:
    try:
        with open(PROC_VERSION, encoding='utf-8', errors='replace') as f:
            return 'microsoft' in f.read().lower()
    except OSError:
        return False


def _wsl_msbuild_default(makefile: str) -> Optional[str]:
    """The MSBUILD default the makefile's `ifdef IS_WSL` block sets, or None when it has none."""
    try:
        with open(makefile, encoding='utf-8', errors='replace') as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    inside = False
    for line in lines:
        stripped = line.strip()
        if stripped == 'ifdef IS_WSL':
            inside = True
        elif inside and stripped.startswith(('else', 'endif')):
            return None
        elif inside:
            match = re.match(r'MSBUILD\s*\?=\s*(.*\S)', stripped)
            if match:
                return match.group(1)
    return None


def _toolchain_check(repo_path: str) -> Check:
    if is_windows():
        msbuild = shutil.which('msbuild')
        if msbuild:
            return Check('toolchain', PASS, f"msbuild {msbuild}")
        vs_msbuild = _vswhere_msbuild()
        if vs_msbuild:
            return Check('toolchain', PASS, f"Visual Studio's MSBuild {vs_msbuild}; it is not on PATH, so from Git "
                                            f"Bash run make with its folder on PATH, or build with msbuild -restore "
                                            f"from a Developer PowerShell for VS")
        dotnet = shutil.which('dotnet')
        # dotnet --version names the SDK dotnet builds with, and fails when there is none
        version = _run([dotnet, '--version']) if dotnet else None
        sdk = version.strip() if version else ''
        if sdk:
            return Check('toolchain', PASS, f"the .NET SDK {sdk} ({dotnet}); build with dotnet build, or from Git "
                                            f"Bash with make MSBUILD=\"dotnet msbuild -restore\"")
        return Check('toolchain', FAIL, "no msbuild on PATH, no Visual Studio MSBuild through vswhere, and no "
                                        "dotnet with an SDK",
                     "install Visual Studio 2022 or its Build Tools with MSBuild, or the .NET SDK")

    named = os.environ.get('MSBUILD', '')
    wsl_default = None if named or not _is_wsl() else \
        _wsl_msbuild_default(os.path.join(repo_path, 'Scripts', 'Makefile.common'))
    if wsl_default:
        if os.path.isfile(wsl_default):
            return Check('toolchain', PASS, f"Makefile.common's WSL default MSBUILD {wsl_default}")
        return Check('toolchain', FAIL, f"{wsl_default}, Makefile.common's WSL default MSBUILD, does not exist",
                     "install Visual Studio 2022, or set MSBUILD to your Visual Studio's MSBuild.exe")
    value = named or 'msbuild'
    # Makefile.common runs MSBUILD as one path when that file exists, else as a command with arguments
    if os.path.isfile(value):
        command = value
    else:
        try:
            command = (shlex.split(value) or [''])[0]
        except ValueError:
            command = value
    found = shutil.which(command) if command else None
    label = f"MSBUILD {value}" if named else "msbuild"
    if found:
        base = os.path.basename(found).lower()
        mono = None if base == 'dotnet' or base.endswith('.exe') else shutil.which('mono')
        if mono:
            real = os.path.realpath(mono)
            mscorlib = os.path.join(os.path.dirname(os.path.dirname(real)), 'lib', 'mono', '2.0-api', 'mscorlib.dll')
            if not os.path.isfile(mscorlib):
                return Check('toolchain', FAIL, f"{label} ({found}), but mono {real} has no .NET 2.0 reference "
                                                f"assemblies: {mscorlib} does not exist",
                             "install mono's .NET 2.0 reference assemblies (lib/mono/2.0-api), which the build "
                             "compiles against")
        return Check('toolchain', PASS, f"{label} ({found})")
    return Check('toolchain', FAIL, f"{command or value} is not on PATH" + (" (from MSBUILD)" if named else ''),
                 "install mono's msbuild, or set MSBUILD to a build command on PATH, such as "
                 "MSBUILD=\"dotnet msbuild -restore\"")


@dataclass(frozen=True)
class SharedBuildFile:
    """A repo's copy of one shared build file, with its source and the revision rule's verdict on the copy."""
    file: sync.SyncedFile
    target: str
    present: bool
    source: Optional[str]  # None when neither Broforce-Templates nor bt's templates hold the file
    status: Optional[str] = None  # None without a source
    source_revision: int = 0
    target_revision: int = 0
    newer_hint: str = ''

    @property
    def differs(self) -> bool:
        return self.status in (sync.BEHIND, sync.EDITED, sync.NEWER)

    @property
    def fix(self) -> Optional[str]:
        """What brings a differing copy and its source in line."""
        return {sync.BEHIND: "bt update-build-files", sync.EDITED: "bt update-build-files --overwrite",
                sync.NEWER: self.newer_hint}.get(self.status)

    @property
    def message(self) -> str:
        """How the copy stands against its source, for a copy that has a source."""
        own = f"revision {self.target_revision}" if self.target_revision else "no Revision: comment"
        if self.status == sync.UNCHANGED:
            return f"{own}, matching {self.source}"
        if self.status == sync.BEHIND:
            return f"{own}, behind {self.source} at revision {self.source_revision}"
        if self.status == sync.EDITED:
            same = f"revision {self.source_revision}" if self.source_revision else "no Revision: comment"
            return f"{same}, as {self.source} has, with other content"
        return f"{own}, above {self.source} at revision {self.source_revision}"


def shared_build_files(repo_path: str, template_dir: Optional[str], repos_parent: Optional[str],
                       shared_source: SharedSource, newer_hint: NewerHint) -> list[SharedBuildFile]:
    """Every synced file in repo_path, in SYNCED_FILES order, judged against shared_source's copy."""
    files = []
    for synced in sync.SYNCED_FILES:
        target = os.path.join(repo_path, *synced.consumer.split('/'))
        present = os.path.isfile(target)
        source = shared_source(synced.templates, template_dir, repos_parent)
        if source is None:
            files.append(SharedBuildFile(synced, target, present, None))
            continue
        status, source_revision, target_revision = sync.compare(source, target)
        files.append(SharedBuildFile(synced, target, present, source, status, source_revision, target_revision,
                                     newer_hint(source, synced.templates, repos_parent)))
    return files


def _build_file_checks(repo_path: str, repos_parent: Optional[str], shared_source: SharedSource,
                       newer_hint: NewerHint) -> list[Check]:
    try:
        template_dir = str(get_templates_dir())
    except TemplatesDirNotFound:
        template_dir = None
    checks = []
    for f in shared_build_files(repo_path, template_dir, repos_parent, shared_source, newer_hint):
        if not f.present:
            if f.file == sync.SYNCED_FILES[0]:
                checks.append(Check(f.file.consumer, FAIL, f"{repo_path} has no {f.file.consumer}", "bt init-repo"))
        elif f.source is None:
            checks.append(Check(f.file.consumer, FAIL, f"no {f.file.templates} in Broforce-Templates or bt's "
                                                       f"templates to compare with", "reinstall bt"))
        else:
            checks.append(Check(f.file.consumer, PASS if f.status == sync.UNCHANGED else FAIL, f.message, f.fix))
    return checks


def run_checks(shared_source: SharedSource, newer_hint: NewerHint) -> list[Check]:
    """Every check of the repo holding the cwd, in order."""
    cwd = os.getcwd()
    config, repos_parent = _config_check()
    current = detect_current_repo(repos_parent) if repos_parent else None
    if current:
        repo_path, discovery = os.path.join(repos_parent, current), (repos_parent, current)
    else:
        repo_path = repo_of(cwd)
        discovery = (os.path.dirname(repo_path), os.path.basename(repo_path))
    build = resolve_build_props(cwd)
    # MSBuild can't import a props file that won't parse, so nothing resolved from the props is worth checking
    readable = not build.parse_errors
    return [
        config,
        _registered_check(repo_path, repos_parent),
        *([_libpath_check(build), _broforce_path_check(build, repo_path)] if readable else []),
        _props_check(build),
        *(_library_checks(build, *discovery) if readable else []),
        _toolchain_check(repo_path),
        *_build_file_checks(repo_path, repos_parent, shared_source, newer_hint),
    ]


def report(checks: list[Check]) -> bool:
    """Print one line per check, and the fix under a warning or failure; under --json also emit the document.

    Returns whether every check passed or only warned.
    """
    markers = {PASS: (Colors.GREEN, CHECK), WARN: (Colors.WARNING, WARNING_ICON.strip()), FAIL: (Colors.FAIL, CROSS)}
    for check in checks:
        color, marker = markers[check.status]
        print(f"{color}{marker}{Colors.ENDC} {check.name}: {check.message}")
        if check.fix:
            print(f"    {ARROW} {check.fix}")
    ok = all(check.status != FAIL for check in checks)
    if output.json_mode():
        output.emit({"ok": ok, "checks": [asdict(check) for check in checks]})
    return ok
