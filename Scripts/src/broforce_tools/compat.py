"""Check a fresh library build against the published mods that reference it."""
import functools
import hashlib
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import typer

from .assembly import assembly_references, has_cli_header
from .colors import Colors, WARNING_ICON
from .paths import ensure_dir, get_cache_dir, is_windows
from .project import Project, detect_project_type, find_mod_metadata_dir, local_path
from .templates import resolve_build_props
from .thunderstore import (
    CSPROJ_LIBRARY_DEPENDENCIES,
    THUNDERSTORE_PACKAGES,
    CommunityListingUnavailable,
    PackageInputError,
    compare_versions,
    compiled_library_versions,
    download_corpus,
    expected_assemblies,
    format_age,
    get_corpus_dir,
    load_community_listing,
    parse_version,
    read_version_metadata,
    stale_assembly_warnings,
)

RUNNER_SOURCE = Path(__file__).with_name('compat_runner.cs')

RUNNER_EXE = 'CompatRunner.exe'

SCANNER_LIBRARY = 'RocketLib'

DNLIB_FILE = 'dnlib.dll'

GAME_ASSEMBLIES = (
    'Assembly-CSharp.dll',
    'Assembly-CSharp-firstpass.dll',
    'UnityEngine.dll',
    'UnityEngine.CoreModule.dll',
)

OPTIONAL_GAME_ASSEMBLIES = frozenset({'Assembly-CSharp-firstpass.dll'})

LIBRARY_KEYS = dict(CSPROJ_LIBRARY_DEPENDENCIES)


class CompatError(Exception):
    """The check cannot run."""


def _package_name(key: str) -> str:
    return '-'.join(THUNDERSTORE_PACKAGES[key])


@dataclass(frozen=True)
class CorpusPackage:
    name: str
    version: str
    path: str

    def __str__(self) -> str:
        return f"{self.name} {self.version}"


@dataclass(frozen=True)
class PackagedDll:
    package: CorpusPackage
    path: str

    def __str__(self) -> str:
        return f"{self.package}  {os.path.basename(self.path)}"


@dataclass(frozen=True)
class Published:
    """A library or dnlib as the check uses it: from the corpus, or replaced with --with."""
    library: str
    path: str
    label: str
    package: Optional[CorpusPackage] = None


@dataclass(frozen=True)
class MissingMember:
    library: str
    member: str
    sites: tuple[str, ...]


@dataclass
class ScanResult:
    missing: list[MissingMember] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)
    error: Optional[str] = None


@dataclass(frozen=True)
class Finding:
    dll: PackagedDll
    missing: tuple[MissingMember, ...] = ()


@dataclass
class Report:
    breaks: list[Finding] = field(default_factory=list)
    already_broken: list[Finding] = field(default_factory=list)
    still_working: list[Finding] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _subdirs(path: str) -> list[str]:
    try:
        return sorted(d for d in os.listdir(path) if os.path.isdir(os.path.join(path, d)))
    except OSError:
        return []


def _version_folders(dirs: list[str]) -> list[CorpusPackage]:
    folders = []
    for corpus in dirs:
        for name in _subdirs(corpus):
            if '-' not in name:
                continue
            folders.extend(CorpusPackage(name, version, os.path.join(corpus, name, version))
                           for version in _subdirs(os.path.join(corpus, name)) if parse_version(version))
    return folders


def _highest(folders: list[CorpusPackage]) -> list[CorpusPackage]:
    latest: dict[str, CorpusPackage] = {}
    for package in folders:
        current = latest.get(package.name)
        if current is None or compare_versions(package.version, current.version) > 0:
            latest[package.name] = package
    return sorted(latest.values(), key=lambda package: package.name)


def _package_dlls(package: CorpusPackage) -> list[str]:
    dlls = []
    for root, _, files in os.walk(package.path):
        dlls.extend(os.path.join(root, f) for f in files if f.lower().endswith('.dll'))
    return sorted(dlls)


def _is_library_copy(package: CorpusPackage, path: str) -> bool:
    file_name = os.path.basename(path).lower()
    return any(file_name == f"{library}.dll".lower() and package.name != _package_name(key)
               for library, key in LIBRARY_KEYS.items())


def _scannable_dlls(packages: list[CorpusPackage]) -> list[tuple[PackagedDll, dict[str, str]]]:
    return [(PackagedDll(package, path), assembly_references(path))
            for package in packages
            for path in _package_dlls(package)
            if not _is_library_copy(package, path)]


def consumers(packages: list[CorpusPackage], library: str) -> list[PackagedDll]:
    """Every DLL in packages that references library, without copies of a library in another package."""
    return [dll for dll, references in _scannable_dlls(packages) if library in references]


def unreadable_dlls(packages: list[CorpusPackage]) -> list[PackagedDll]:
    """Every managed DLL whose references can't be read, which consumers() can't place; native DLLs aren't."""
    return [dll for dll, references in _scannable_dlls(packages) if not references and has_cli_header(dll.path)]


def library_copy(packages: list[CorpusPackage], package_name: str, file_name: str) -> Optional[PackagedDll]:
    """The named file inside the named package, or None."""
    for package in packages:
        if package.name == package_name:
            for path in _package_dlls(package):
                if os.path.basename(path).lower() == file_name.lower():
                    return PackagedDll(package, path)
    return None


def _compiler() -> str:
    if is_windows():
        windir = os.environ.get('WINDIR', r'C:\Windows')
        for framework in ('Framework64', 'Framework'):
            csc = os.path.join(windir, 'Microsoft.NET', framework, 'v4.0.30319', 'csc.exe')
            if os.path.isfile(csc):
                return csc
    compiler = shutil.which('mcs') or shutil.which('csc')
    if compiler:
        return compiler
    if is_windows():
        raise CompatError("No C# compiler found: csc.exe is not in the .NET Framework folder or on PATH")
    raise CompatError("No C# compiler found: compat-check needs mcs or csc on PATH")


def _compile_runner(exe: Path) -> None:
    compiler = _compiler()
    ensure_dir(exe.parent)
    partial = exe.with_name(f"CompatRunner.{os.getpid()}.tmp.exe")
    try:
        result = subprocess.run([compiler, f"-out:{partial}", str(RUNNER_SOURCE)],
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, errors='replace')
        if result.returncode:
            raise CompatError(f"Could not compile {RUNNER_SOURCE.name}: {(result.stdout + result.stderr).strip()}")
        os.replace(partial, exe)
    finally:
        if partial.exists():
            partial.unlink()


def runner_command() -> list[str]:
    """The command running the compatibility runner, compiling it on first use."""
    launcher = []
    if not is_windows():
        mono = shutil.which('mono')
        if not mono:
            raise CompatError("compat-check needs Mono: mono is not on PATH")
        launcher = [mono]
    source_sha = hashlib.sha256(RUNNER_SOURCE.read_bytes()).hexdigest()
    exe = get_cache_dir() / 'compat-runner' / source_sha / RUNNER_EXE
    if not exe.is_file():
        _compile_runner(exe)
    return launcher + [str(exe)]


def run_scan(command: list[str], scanner: str, dnlib: str, libraries: list[str], game_assemblies: list[str],
             mods: list[str]) -> list[ScanResult]:
    """Scan mods against libraries in one runner process; results are in the order of mods."""
    lines = [f"scanner\t{scanner}", f"dnlib\t{dnlib}"]
    lines += [f"lib\t{path}" for path in libraries]
    lines += [f"game\t{path}" for path in game_assemblies]
    lines += [f"mod\t{label}\t{path}" for label, path in enumerate(mods)]
    try:
        run = subprocess.run(command, input='\n'.join(lines) + '\n', capture_output=True,
                             encoding='utf-8', errors='replace')
    except OSError as e:
        raise CompatError(f"Could not start the compatibility runner: {e}") from e
    if run.returncode:
        raise CompatError(run.stderr.strip() or f"The compatibility runner exited with {run.returncode}")

    results = [ScanResult() for _ in mods]
    for line in run.stdout.split('\n'):
        fields = line.rstrip('\r').split('\t')
        if fields[0] == 'missing' and len(fields) == 5:
            sites = tuple(site for site in fields[4].split(';') if site)
            results[int(fields[1])].missing.append(MissingMember(fields[2], fields[3], sites))
        elif fields[0] == 'unresolved' and len(fields) == 3:
            results[int(fields[1])].unresolved.append(fields[2])
        elif fields[0] == 'error' and len(fields) == 3:
            results[int(fields[1])].error = fields[2]
    return results


def _library_under_test(project: Project) -> tuple[str, str, Optional[str]]:
    metadata_dir = find_mod_metadata_dir(project.project_dir)
    if not metadata_dir:
        raise CompatError(f"Could not find the metadata folder of '{project.name}'")
    _, version_data = read_version_metadata(metadata_dir, detect_project_type(project.project_dir))
    names = expected_assemblies(project, version_data)
    for name in names:
        library = os.path.splitext(name)[0]
        if library in LIBRARY_KEYS:
            path = os.path.join(metadata_dir, name)
            if not os.path.isfile(path):
                raise CompatError(f"{name} not found in {metadata_dir}. Build the project first")
            version = (version_data or {}).get('Version')
            return library, path, version if isinstance(version, str) and parse_version(version) else None
    raise CompatError(f"compat-check needs a project building {' or '.join(f'{l}.dll' for l in LIBRARY_KEYS)}; "
                      f"'{project.name}' builds {', '.join(names)}")


def _replacements(with_dlls: list[str]) -> dict[str, str]:
    accepted = [f"{library}.dll" for library in LIBRARY_KEYS] + [DNLIB_FILE]
    replacements = {}
    for given in with_dlls:
        path = os.path.abspath(os.path.expanduser(given))
        if not os.path.isfile(path):
            raise CompatError(f"--with {given}: no such file")
        name = os.path.basename(path).lower()
        if name not in [a.lower() for a in accepted]:
            raise CompatError(f"--with {given}: expected {', '.join(accepted)}")
        replacements[name] = path
    return replacements


def _game_assembly_paths(project: Project, libs_dir: Optional[str]) -> list[str]:
    if libs_dir:
        libs = os.path.abspath(os.path.expanduser(libs_dir))
    else:
        libs = local_path(resolve_build_props(os.path.join(project.repo_dir, 'Scripts')).get('LibPath'))
    present = [name for name in GAME_ASSEMBLIES if os.path.isfile(os.path.join(libs, name))]
    missing = [name for name in GAME_ASSEMBLIES if name not in present and name not in OPTIONAL_GAME_ASSEMBLIES]
    if missing:
        raise CompatError(f"{libs} lacks {', '.join(missing)}. Pass --libs DIR")
    return [os.path.join(libs, name) for name in present]


def _warn(message: str) -> None:
    print(f"{Colors.WARNING}{WARNING_ICON}Warning: {message}{Colors.ENDC}")


def _load_corpus(corpus_dirs: list[str]) -> tuple[list[CorpusPackage], str, list[str], list[CorpusPackage]]:
    """The corpus's packages, its source for the header, warnings for the packages it lacks, and the folders passed over."""
    if corpus_dirs:
        dirs = [os.path.abspath(os.path.expanduser(d)) for d in corpus_dirs]
        for corpus in dirs:
            if not os.path.isdir(corpus):
                raise CompatError(f"--corpus {corpus}: no such directory")
        hint = "--corpus needs Thunderstore's package list to tell published copies apart"
    else:
        print(f"{Colors.CYAN}Updating the published mods from Thunderstore...{Colors.ENDC}")
        hint = "The check needs Thunderstore's package list, which it caches the first time it reaches Thunderstore"
    try:
        listing, age = load_community_listing()
    except CommunityListingUnavailable as e:
        raise CompatError(f"{e}. {hint}") from e
    if age is not None:
        _warn(f"Thunderstore is unreachable; using the package list cached {format_age(age)} ago")

    if corpus_dirs:
        listed = {(package.get('full_name'), version.get('version_number'))
                  for package in listing for version in package.get('versions') or []}
        folders = _version_folders(dirs)
        packages = _highest([folder for folder in folders if (folder.name, folder.version) in listed])
        chosen = {package.name: package for package in packages}
        passed_over = [folder for folder in folders if folder.name not in chosen
                       or compare_versions(folder.version, chosen[folder.name].version) > 0]
        passed_over.sort(key=functools.cmp_to_key(lambda a, b: compare_versions(b.version, a.version)))
        passed_over.sort(key=lambda package: package.name)
        return packages, ', '.join(dirs), [], passed_over

    failures = download_corpus(listing)
    for key in list(LIBRARY_KEYS.values()) + ['UMM']:
        if _package_name(key) in failures:
            raise CompatError(f"Could not download {_package_name(key)}: {failures[_package_name(key)]}")
    warnings = [f"Could not download {name}: {failure}" for name, failure in failures.items()]
    return _highest(_version_folders([get_corpus_dir()])), 'Thunderstore', warnings, []


def _published(packages: list[CorpusPackage], key: str, file_name: str, replacements: dict[str, str]) -> Published:
    library = os.path.splitext(file_name)[0]
    replacement = replacements.get(file_name.lower())
    if replacement:
        return Published(library, replacement, f"{key} (--with {replacement})")
    copy = library_copy(packages, _package_name(key), file_name)
    if copy is None:
        raise CompatError(f"The corpus has no {file_name} in {_package_name(key)}")
    return Published(library, copy.path, f"{key} {copy.package.version}", copy.package)


def _require_referenced_library(library_path: str, other: str, other_copy: Published) -> None:
    """Stop when the build's AssemblyRef names a newer other library than the published copy being scanned against."""
    if other_copy.package is None:
        return
    version = compiled_library_versions([library_path]).get(other)
    if version and compare_versions(version, other_copy.package.version) > 0:
        raise CompatError(f"{os.path.basename(library_path)} references {other} {version}, newer than the published "
                          f"{other_copy.label}. Pass the {other}.dll it was built against with --with <{other}.dll>")


def _classify(report: Report, dll: PackagedDll, this_build: ScanResult, baseline: ScanResult, library: str) -> None:
    error = this_build.error or baseline.error
    if error:
        report.warnings.append(f"{dll}: not checked: {error}")
        return
    report.warnings.extend(f"{dll}: unresolved {member}" for member in this_build.unresolved)

    missing = tuple(m for m in this_build.missing if m.library == library)
    on_published = {m.member for m in baseline.missing if m.library == library}
    new = tuple(m for m in missing if m.member not in on_published)
    if new:
        report.breaks.append(Finding(dll, new))
    elif missing:
        report.already_broken.append(Finding(dll, missing))
    else:
        report.still_working.append(Finding(dll))


def _mod_count(findings: list[Finding]) -> str:
    count = len({finding.dll.package.name for finding in findings})
    return f"{count} mod{'' if count == 1 else 's'}"


def _print_section(title: str, color: str, findings: list[Finding]) -> None:
    print(f"\n{color}{Colors.BOLD}{title}{Colors.ENDC}")
    if not findings:
        print("  none")
    for finding in findings:
        print(f"  {finding.dll}")
        for missing in finding.missing:
            print(f"    {missing.member}")
            if missing.sites:
                print(f"      used in {'; '.join(missing.sites)}")


def _print_report(report: Report, library: str, library_path: str, published: list[Published],
                  scanner: str, baseline: Published, corpus_source: str, passed_over: list[CorpusPackage]) -> None:
    print(f"\n{Colors.HEADER}Compatibility check: {library}{Colors.ENDC}")
    print(f"{Colors.CYAN}Library:{Colors.ENDC} {library_path}")
    listed = [p for p in published if p.package]
    if listed:
        print(f"{Colors.CYAN}Published:{Colors.ENDC} {', '.join(p.label for p in listed)}")
    replaced = [p for p in published if not p.package]
    if replaced:
        print(f"{Colors.CYAN}From --with:{Colors.ENDC} {', '.join(f'{p.library} ({p.path})' for p in replaced)}")
    print(f"{Colors.CYAN}Scanner:{Colors.ENDC} {scanner}")
    print(f"{Colors.CYAN}Corpus:{Colors.ENDC} {corpus_source}")
    if passed_over:
        print(f"{Colors.CYAN}Skipped copies Thunderstore doesn't list:{Colors.ENDC} "
              f"{', '.join(f'{package} ({package.path})' for package in passed_over)}")

    _print_section(f"This build breaks {_mod_count(report.breaks)}", Colors.FAIL, report.breaks)
    baseline_title = f"published {baseline.label}" if baseline.package else baseline.label
    _print_section(f"Already broken on {baseline_title}", Colors.WARNING, report.already_broken)
    _print_section("Still working", Colors.GREEN, report.still_working)

    print(f"\n{Colors.WARNING}{Colors.BOLD}Warnings{Colors.ENDC}")
    if not report.warnings:
        print("  none")
    for warning in report.warnings:
        print(f"  {warning}")


def _stripped(flag: str, values: list[str]) -> list[str]:
    stripped = [value.strip() for value in values]
    if '' in stripped:
        raise CompatError(f"{flag} needs a path, not an empty value")
    return stripped


def _check(project: Project, corpus_dirs: list[str], with_dlls: list[str], libs_dir: Optional[str]) -> bool:
    corpus_dirs = _stripped('--corpus', corpus_dirs)
    with_dlls = _stripped('--with', with_dlls)
    libs_dir = None if libs_dir is None else _stripped('--libs', [libs_dir])[0]
    library, library_path, library_version = _library_under_test(project)
    replacements = _replacements(with_dlls)
    game_assemblies = _game_assembly_paths(project, libs_dir)
    for warning in stale_assembly_warnings(project.project_dir, library_path):
        _warn(warning)

    packages, corpus_source, warnings, passed_over = _load_corpus(corpus_dirs)
    for library_name, key in LIBRARY_KEYS.items():
        name = _package_name(key)
        if f"{library_name}.dll".lower() in replacements or any(package.name == name for package in packages):
            continue
        folders = [package.path for package in passed_over if package.name == name]
        if folders:
            raise CompatError(f"The corpus has no published copy of {name}: Thunderstore lists none of "
                              f"{', '.join(folders)}. Drop --corpus, or add a published version of {name} to the corpus")
    other = next(name for name in LIBRARY_KEYS if name != library)
    baseline = _published(packages, LIBRARY_KEYS[library], f"{library}.dll", replacements)
    other_copy = _published(packages, LIBRARY_KEYS[other], f"{other}.dll", replacements)
    if corpus_dirs and baseline.package and library_version \
            and compare_versions(baseline.package.version, library_version) > 0:
        raise CompatError(f"The corpus's published copy, {baseline.package} ({baseline.package.path}), is newer than "
                          f"this build's Info.json Version {library_version}. Build from current source, raise "
                          f"Version, or pass the copy to compare against with --with")
    dnlib = _published(packages, 'UMM', DNLIB_FILE, replacements)
    _require_referenced_library(library_path, other, other_copy)
    scanner = library_path if library == SCANNER_LIBRARY else other_copy.path

    command = runner_command()
    dlls = consumers(packages, library)
    mods = [dll.path for dll in dlls]
    this_build = run_scan(command, scanner, dnlib.path, [library_path, other_copy.path], game_assemblies, mods)
    published = run_scan(command, scanner, dnlib.path, [baseline.path, other_copy.path], game_assemblies, mods)

    failed = [(a.error or b.error) for a, b in zip(this_build, published) if a.error or b.error]
    if mods and len(failed) == len(mods):
        raise CompatError(f"No DLL could be scanned. The first said: {failed[0]}")

    report = Report(warnings=warnings + [f"{dll}: not checked: unreadable assembly" for dll in unreadable_dlls(packages)])
    for dll, new, old in zip(dlls, this_build, published):
        _classify(report, dll, new, old, library)
    scanner_label = "the fresh build" if library == SCANNER_LIBRARY else other_copy.label
    _print_report(report, library, library_path, [baseline, other_copy, dnlib], scanner_label, baseline,
                  corpus_source, passed_over)
    return bool(report.breaks)


def do_compat_check(project: Project, corpus_dirs: list[str], with_dlls: list[str], libs_dir: Optional[str]) -> None:
    """Report what a fresh library build breaks, exiting 1 when it breaks a mod or the check can't run."""
    try:
        breaks = _check(project, corpus_dirs, with_dlls, libs_dir)
    except (CompatError, PackageInputError) as e:
        print(f"{Colors.FAIL}Error: {e}{Colors.ENDC}")
        raise typer.Exit(1)
    if breaks:
        raise typer.Exit(1)
