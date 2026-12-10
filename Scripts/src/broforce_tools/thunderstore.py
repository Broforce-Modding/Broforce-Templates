"""Thunderstore API integration and packaging."""
import contextlib
import errno
import filecmp
import fnmatch
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import struct
import tempfile
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from typing import Callable, NamedTuple, Optional

import typer

from . import __version__, prompts
from .assembly import assembly_references
from .colors import Colors, CHECK, WARNING_ICON, ARROW
from .config import (get_cache_file, get_config_file, get_defaults, get_nix_config_file, get_release_dir,
                     nix_managed_option)
from .paths import TemplatesDirNotFound, ensure_dir, get_cache_dir, get_templates_dir, is_windows, is_wsl, shell_quote
from .project import CHANGELOG_NAMES, Project, detect_project_type, find_mod_metadata_dir
from .project_types import PROJECT_TYPES, README_ANCHORS
from .templates import copy_file, copyanything, missing_anchors

THUNDERSTORE_PACKAGES = {
    'UMM': ('UMM', 'UMM'),
    'RocketLib': ('RocketLib', 'RocketLib'),
    'BroMaker': ('BroMaker', 'BroMaker'),
    'DresserMod': ('Gorzontrok', 'DresserMod'),
}

CACHE_DURATION = 24 * 60 * 60

FETCH_RETRY_INTERVAL = 10 * 60

CACHE_SCHEMA = 2

COMMUNITY_LISTING_URL = "https://thunderstore.io/c/broforce/api/v1/package/"

COMMUNITY_LISTING_FILE = "community_listing.json"

CORPUS_DIR = "corpus"

LISTING_TIMEOUT = 30

DOWNLOAD_TIMEOUT = 120


class PackageInputError(Exception):
    pass


class PromptCanceled(typer.Exit):
    pass


def read_text_file(path: str) -> str:
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            return f.read()
    except UnicodeDecodeError as e:
        raise PackageInputError(f"{path} is not UTF-8 (byte {e.start}: {e.reason}); re-save it as UTF-8") from e


def read_json_file(path: str) -> dict:
    try:
        data = json.loads(read_text_file(path))
    except json.JSONDecodeError as e:
        raise PackageInputError(f"{path} is not valid JSON: {e}") from e
    if not isinstance(data, dict):
        raise PackageInputError(f"{path} does not hold a JSON object")
    return data


def write_json_file(path: str, data: dict) -> None:
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2)


class DependencyVersionsUnavailable(Exception):
    """Raised when versions cannot be fetched and no cached versions exist."""

    def __init__(self, packages: list[str]):
        self.packages = packages
        super().__init__(
            f"Could not reach Thunderstore and no cached versions exist for: "
            f"{', '.join(packages)}. Run 'bt deps --refresh' once while online."
        )


def os_error_text(exc: OSError) -> str:
    names = str(exc.filename or 'file operation')
    if exc.filename2:
        names += f" -> {exc.filename2}"
    return f"{names}: {exc.strerror or exc}"


def is_closed_pipe(exc: OSError) -> bool:
    # Windows reports a write to a pipe whose reader left as EINVAL; a file operation's error names its file
    return isinstance(exc, BrokenPipeError) or (is_windows() and exc.errno == errno.EINVAL and exc.filename is None)


@contextlib.contextmanager
def exit_on_os_error():
    """Report an OSError as an Error line naming the file and exit 1; also usable as a decorator."""
    try:
        yield
    except OSError as e:
        if is_closed_pipe(e):
            raise
        print(f"{Colors.FAIL}Error: {os_error_text(e)}{Colors.ENDC}")
        raise typer.Exit(1)


def fail_dependency_versions(exc: DependencyVersionsUnavailable) -> None:
    """Print a dependency-version failure and exit."""
    print(f"{Colors.FAIL}Error: {exc}{Colors.ENDC}")
    raise typer.Exit(1)


def fail_on_missing_anchors(template_name: str, anchors: list[str]) -> None:
    """Print each anchor a template lacks and exit."""
    for anchor in anchors:
        print(f"{Colors.FAIL}Error: template '{template_name}' is missing the anchor '{anchor}'{Colors.ENDC}")
    raise typer.Exit(1)


def check_readme_anchors(template_dir) -> None:
    """Exit unless ThunderstorePackage/README.md under template_dir holds every README anchor."""
    package_dir = os.path.join(template_dir, 'ThunderstorePackage')
    missing = missing_anchors(package_dir, README_ANCHORS, ['README.md'])
    if missing:
        fail_on_missing_anchors('ThunderstorePackage', missing)


class CommunityListingUnavailable(Exception):
    """Raised when the community's package list cannot be fetched and no cached copy exists."""


class PackageDownloadFailed(Exception):
    """Raised when a package cannot be downloaded or extracted."""


def _get(url: str, timeout: float = LISTING_TIMEOUT) -> bytes:
    req = urllib.request.Request(url, headers={'User-Agent': f'broforce-tools/{__version__}'})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read()


def fetch_thunderstore_version(namespace: str, package_name: str) -> Optional[str]:
    """Fetch latest version from Thunderstore API."""
    url = f"https://thunderstore.io/api/experimental/package/{namespace}/{package_name}/"

    try:
        data = json.loads(_get(url, timeout=5).decode('utf-8'))
        return data.get('latest', {}).get('version_number', None)
    except (OSError, http.client.HTTPException, json.JSONDecodeError, ValueError):
        return None


def fetch_community_listing() -> list[dict]:
    """Fetch every package of the Broforce community, deprecated ones included."""
    try:
        listing = json.loads(_get(COMMUNITY_LISTING_URL).decode('utf-8'))
    except (OSError, http.client.HTTPException, ValueError) as e:
        raise CommunityListingUnavailable(f"Could not fetch the Thunderstore package list: {e}") from e
    if not isinstance(listing, list):
        raise CommunityListingUnavailable("The Thunderstore package list is not a list")
    return listing


def _read_cached_listing(path: str) -> Optional[list[dict]]:
    try:
        with open(path, 'r', encoding='utf-8') as f:
            listing = json.load(f)
    except (OSError, ValueError):
        return None
    return listing if isinstance(listing, list) else None


def umask_mode(base: int) -> int:
    """base with the process umask applied, the mode a plain write or mkdir would give."""
    mask = os.umask(0)
    os.umask(mask)
    return base & ~mask


def _write_cached_listing(path: str, listing: list[dict]) -> None:
    ensure_dir(get_cache_dir())
    fd, partial = tempfile.mkstemp(dir=os.path.dirname(path), prefix=f".{COMMUNITY_LISTING_FILE}.", suffix=".partial")
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(listing, f)
        os.chmod(partial, umask_mode(0o666))
        os.replace(partial, path)
    finally:
        if os.path.exists(partial):
            os.remove(partial)


def load_community_listing() -> tuple[list[dict], Optional[float]]:
    """The community's package list and, when it came from the offline cache, that copy's age in seconds."""
    path = str(get_cache_dir() / COMMUNITY_LISTING_FILE)
    try:
        listing = fetch_community_listing()
    except CommunityListingUnavailable:
        cached = _read_cached_listing(path)
        if cached is None:
            raise
        return cached, time.time() - os.path.getmtime(path)

    try:
        _write_cached_listing(path, listing)
    except OSError:
        pass
    return listing, None


def latest_version(package: dict) -> Optional[dict]:
    """The package's newest active version entry, or None when none is active."""
    active = [v for v in package.get('versions') or [] if v.get('is_active')]
    if not active:
        return None
    return max(active, key=lambda v: parse_version(v.get('version_number')) or ())


def _extract_package(data: bytes, dest: str) -> None:
    root = os.path.abspath(dest)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for entry in archive.infolist():
            # Zips built on Windows can carry backslashes, which zipfile leaves in names on Linux
            name = entry.filename.replace('\\', '/')
            target = os.path.normpath(os.path.join(root, name))
            if target != root and not target.startswith(root + os.sep):
                raise ValueError(f"entry '{entry.filename}' escapes the package folder")
            if name.endswith('/'):
                os.makedirs(target, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with archive.open(entry) as source, open(target, 'wb') as out:
                shutil.copyfileobj(source, out)


def download_package(download_url: str, dest: str) -> None:
    """Download and unpack a package into dest, a no-op when dest exists."""
    if os.path.exists(dest):
        return
    parent, name = os.path.split(os.path.abspath(dest))
    os.makedirs(parent, exist_ok=True)
    partial = tempfile.mkdtemp(dir=parent, prefix=f"{name}.", suffix=".partial")
    try:
        _extract_package(_get(download_url, timeout=DOWNLOAD_TIMEOUT), partial)
        os.chmod(partial, umask_mode(0o777))
        retry_seconds, retry_interval = 1, 0.01
        deadline = time.monotonic() + retry_seconds
        try:
            while True:
                try:
                    os.rename(partial, dest)
                    break
                except PermissionError:
                    # Windows refuses to rename a folder while Defender's on-close scan holds a file just written into it open
                    if not (is_windows() or is_wsl()) or time.monotonic() + retry_interval > deadline:
                        raise
                    time.sleep(retry_interval)
        except OSError:
            if not os.path.isdir(dest):
                raise
    except Exception as e:
        raise PackageDownloadFailed(f"{download_url}: {str(e) or type(e).__name__}") from e
    finally:
        shutil.rmtree(partial, ignore_errors=True)


def get_corpus_dir() -> str:
    return str(get_cache_dir() / CORPUS_DIR)


def _corpus_selection(listing: list[dict]) -> dict[str, dict]:
    umm = '-'.join(THUNDERSTORE_PACKAGES['UMM'])
    selected = {}
    for package in listing:
        version = latest_version(package)
        if version and (version.get('dependencies') or package.get('full_name') == umm):
            selected[package['full_name']] = version
    return selected


def _prune_corpus(corpus: str, selected: dict[str, dict]) -> None:
    if not os.path.isdir(corpus):
        return
    for package in os.listdir(corpus):
        package_dir = os.path.join(corpus, package)
        if package not in selected:
            shutil.rmtree(package_dir, ignore_errors=True)
            continue
        for version in os.listdir(package_dir):
            if parse_version(version) and version != selected[package]['version_number']:
                shutil.rmtree(os.path.join(package_dir, version), ignore_errors=True)


def download_corpus(listing: list[dict]) -> dict[str, str]:
    """Bring the corpus cache to the latest version of every package that declares a dependency, plus UMM.

    Returns the packages that failed to download, each with its failure.
    """
    corpus = get_corpus_dir()
    selected = _corpus_selection(listing)
    _prune_corpus(corpus, selected)
    failures = {}
    for name, version in selected.items():
        try:
            download_package(version['download_url'], os.path.join(corpus, name, version['version_number']))
        except PackageDownloadFailed as e:
            failures[name] = str(e)
    return failures


def format_age(seconds: float) -> str:
    if seconds < 60:
        return f"{int(seconds)}s"
    if seconds < 3600:
        return f"{int(seconds / 60)}m"
    return f"{seconds / 3600:.1f}h"


def _read_dependency_cache() -> Optional[dict]:
    """Read the dependency cache file, or None if missing/unreadable."""
    cache_file = get_cache_file()
    if not cache_file.exists():
        return None
    try:
        with open(cache_file, 'r', encoding='utf-8') as f:
            cache_data = json.load(f)
    except (json.JSONDecodeError, OSError):
        return None
    if not isinstance(cache_data, dict):
        return None
    return cache_data


def get_dependency_versions(force_refresh: bool = False) -> dict[str, str]:
    """Get dependency versions, fetching from Thunderstore API with caching.

    Cached versions are always values that were fetched live at some point;
    'fallbacks' lists the packages that were not fetched in the most recent run.
    A cached result is reused without fetching when it covers every known package
    and either is within CACHE_DURATION with no fallbacks, or carries fallbacks and
    is within FETCH_RETRY_INTERVAL.

    Raises DependencyVersionsUnavailable when a package can neither be fetched
    nor served from a previously fetched value.
    """
    cache_file = get_cache_file()
    cache_data = _read_dependency_cache() or {}

    if cache_data.get('schema') != CACHE_SCHEMA:
        cache_data = {}

    cached_versions = cache_data.get('versions') or {}
    cache_age = time.time() - cache_data.get('timestamp', 0)
    cache_covers_all = set(cached_versions.keys()) == set(THUNDERSTORE_PACKAGES.keys())
    has_fallbacks = bool(cache_data.get('fallbacks'))

    cache_is_current = cache_age < CACHE_DURATION and cache_covers_all and not has_fallbacks
    # Offline, every fetch burns its full timeout, so back off between retry rounds
    within_retry_backoff = cache_covers_all and has_fallbacks and cache_age < FETCH_RETRY_INTERVAL

    if (cache_is_current or within_retry_backoff) and not force_refresh:
        return cached_versions

    versions = {}
    fallbacks = []
    unavailable = []
    now = time.time()
    previous_fetched_at = cache_data.get('fetched_at') or {}
    fetched_at = {}
    for dep_name, (namespace, package) in THUNDERSTORE_PACKAGES.items():
        version = fetch_thunderstore_version(namespace, package)
        if version:
            versions[dep_name] = version
            fetched_at[dep_name] = now
            continue

        fallbacks.append(dep_name)
        previous = cached_versions.get(dep_name)
        if previous:
            versions[dep_name] = previous
            fetched_at[dep_name] = previous_fetched_at.get(dep_name, cache_data.get('timestamp', now))
        else:
            unavailable.append(dep_name)

    if unavailable:
        raise DependencyVersionsUnavailable(unavailable)

    try:
        ensure_dir(get_cache_dir())
        cache_data = {
            'schema': CACHE_SCHEMA,
            'timestamp': now,
            'versions': versions,
            'fallbacks': fallbacks,
            'fetched_at': fetched_at,
        }
        with open(cache_file, 'w', encoding='utf-8') as f:
            json.dump(cache_data, f, indent=2)
    except OSError:
        pass

    return versions


def get_dependencies() -> dict[str, str]:
    """Get dependency strings in Thunderstore format."""
    versions = get_dependency_versions()
    return {
        name: f"{namespace}-{package}-{versions[name]}"
        for name, (namespace, package) in THUNDERSTORE_PACKAGES.items()
    }


def validate_package_name(name: str) -> tuple[bool, str]:
    """Validate package name against Thunderstore rules."""
    if len(name) > 128:
        return False, f"Name too long ({len(name)} chars, max 128)"

    if not re.match(r'^[a-zA-Z0-9_]+$', name):
        return False, "Name must contain only alphanumeric characters and underscores"

    return True, "OK"


WEBSITE_URL_SCHEMES = ('http', 'https', 'mailto', 'ipfs')


def validate_website_url(url: str) -> tuple[bool, str]:
    try:
        scheme = urllib.parse.urlsplit(url.strip()).scheme.lower()
    except ValueError:
        scheme = ''
    if not url.strip() or scheme in WEBSITE_URL_SCHEMES:
        return True, "OK"
    return False, "Thunderstore accepts only an empty URL or an http, https, mailto or ipfs one"


def website_url_check(text: str):
    valid, rule = validate_website_url(text)
    return True if valid else rule


def sanitize_package_name(name: str) -> str:
    """Convert project name to valid package name."""
    sanitized = name.replace(' ', '_')
    sanitized = re.sub(r'[^a-zA-Z0-9_]', '', sanitized)
    return sanitized


CSPROJ_SEARCH_DEPTH = 2

CSPROJ_LIBRARY_DEPENDENCIES = [
    ('RocketLib', 'RocketLib'),
    ('BroMakerLib', 'BroMaker'),
]


def find_csproj_files(project_path: str, max_depth: int = CSPROJ_SEARCH_DEPTH) -> list[str]:
    """Find .csproj files up to max_depth directory levels below project_path."""
    csproj_files = []
    for root, dirs, files in os.walk(project_path):
        relative = os.path.relpath(root, project_path)
        depth = 0 if relative == os.curdir else relative.count(os.sep) + 1
        if depth >= max_depth:
            dirs[:] = []
        else:
            dirs[:] = [d for d in dirs if d not in ('bin', 'obj')]
        for file in files:
            if file.endswith('.csproj'):
                csproj_files.append(os.path.join(root, file))
    return sorted(csproj_files)


def _print_warning(text: str) -> None:
    print(f"{Colors.WARNING}Warning: {text}{Colors.ENDC}")


def get_csproj_references(csproj_path: str, warn: Callable[[str], None] = _print_warning) -> list[str]:
    """Get all Reference Include values from a .csproj, namespaced or not."""
    ns = {'msbuild': 'http://schemas.microsoft.com/developer/msbuild/2003'}
    try:
        root = ET.parse(csproj_path).getroot()
    except Exception as e:
        warn(f"Could not parse .csproj: {e}")
        return []

    refs = root.findall('.//msbuild:Reference', ns) + root.findall('.//Reference')
    return [ref.get('Include', '') for ref in refs]


def detect_dependencies(project_path: str, project_type: Optional[str],
                        warn: Callable[[str], None] = _print_warning) -> list[str]:
    dependencies = detect_dependencies_from_csproj(project_path, warn)
    dependencies_map = get_dependencies()
    for dep_key in PROJECT_TYPES.get(project_type, {}).get("extra_dependencies", []):
        if dependencies_map[dep_key] not in dependencies:
            dependencies.append(dependencies_map[dep_key])
    return dependencies


def referenced_libraries(project_path: str, warn: Callable[[str], None] = _print_warning) -> list[str]:
    """The CSPROJ_LIBRARY_DEPENDENCIES libraries the project's .csproj files reference."""
    includes = []
    for csproj_path in find_csproj_files(project_path):
        includes.extend(get_csproj_references(csproj_path, warn))
    return [library for library, _ in CSPROJ_LIBRARY_DEPENDENCIES if any(library in include for include in includes)]


def detect_dependencies_from_csproj(project_path: str, warn: Callable[[str], None] = _print_warning) -> list[str]:
    """Detect RocketLib and BroMaker dependencies from the project's .csproj files."""
    dependencies_map = get_dependencies()
    dep_keys = dict(CSPROJ_LIBRARY_DEPENDENCIES)
    return [dependencies_map['UMM']] + [dependencies_map[dep_keys[library]]
                                        for library in referenced_libraries(project_path, warn)]


def find_changelog(releases_path: str) -> Optional[str]:
    """Find changelog file, checking both Changelog.md and CHANGELOG.md."""
    for name in CHANGELOG_NAMES:
        path = os.path.join(releases_path, name)
        if os.path.exists(path):
            return path
    return None


def get_version_from_changelog(changelog_path: str) -> Optional[str]:
    """Parse version from Changelog.md or CHANGELOG.md."""
    version, _, _ = get_latest_version_entries(changelog_path)
    return version


def has_unreleased_version(changelog_path: str) -> tuple[bool, Optional[str]]:
    """Check if changelog has (unreleased) marker on first version.

    Returns:
        Tuple of (is_unreleased, version_string or None)
    """
    version, is_unreleased, _ = get_latest_version_entries(changelog_path)
    if is_unreleased:
        return (True, version)
    return (False, None)


def get_unreleased_entries(changelog_path: str) -> tuple[Optional[str], list[str]]:
    """Get the unreleased version and its entries.

    Returns:
        Tuple of (version or None, list of entry lines)
    """
    version, is_unreleased, entries = get_latest_version_entries(changelog_path)
    if is_unreleased:
        return (version, entries)
    return (None, [])


def get_latest_version_entries(changelog_path: str) -> tuple[Optional[str], bool, list[str]]:
    """Get the latest version (released or unreleased) and its entries.

    Returns:
        Tuple of (version or None, is_unreleased, list of entry lines)
    """
    if not os.path.exists(changelog_path):
        return (None, False, [])

    try:
        return parse_changelog(read_text_file(changelog_path))
    except (PackageInputError, OSError) as e:
        print(f"{Colors.WARNING}Warning: {e}{Colors.ENDC}")
        return (None, False, [])


def parse_changelog(content: str) -> tuple[Optional[str], bool, list[str]]:
    match = re.search(
        r'##\s*v?(\d+\.\d+\.\d+)([^\n]*)(.*?)(?=\n##\s|$)',
        content,
        re.DOTALL
    )
    if not match:
        return (None, False, [])

    version = match.group(1)
    is_unreleased = 'unreleased' in match.group(2).lower()
    entries = []
    for line in match.group(3).strip().split('\n'):
        line = line.strip()
        if line and line.startswith('-'):
            entries.append(line)

    return (version, is_unreleased, entries)


def next_unreleased_header(changelog_path: str) -> str:
    version, _, _ = get_latest_version_entries(changelog_path)
    parts = parse_version(version)
    if not parts or len(parts) != 3:
        return "## v1.0.0 (unreleased)"
    return f"## v{parts[0]}.{parts[1]}.{parts[2] + 1} (unreleased)"


def add_changelog_entry(changelog_path: str, entry: str) -> bool:
    """Add a bullet point entry to the unreleased section.

    Inserts '- {entry}' after the '## vX.X.X (unreleased)' header.
    Returns True on success.
    """
    is_unreleased, _ = has_unreleased_version(changelog_path)
    if not is_unreleased:
        return False

    try:
        lines = read_text_file(changelog_path).splitlines(keepends=True)

        for i, line in enumerate(lines):
            if line.startswith('##') and 'unreleased' in line.lower():
                lines.insert(i + 1, f"- {entry}\n")
                break
        else:
            return False

        with open(changelog_path, 'w', encoding='utf-8') as f:
            f.writelines(lines)

        return True
    except Exception:
        return False


def _find_metadata_file(dir_path: str, patterns: list[str]) -> Optional[str]:
    """Find first file matching any of the metadata patterns in a directory."""
    try:
        for f in os.listdir(dir_path):
            for pattern in patterns:
                if fnmatch.fnmatch(f, pattern):
                    return os.path.join(dir_path, f)
    except (OSError, FileNotFoundError):
        pass
    return None


def parse_version(version: Optional[str]) -> Optional[tuple[int, ...]]:
    """Parse a dotted numeric version into a tuple, or None if unparsable."""
    if not version:
        return None
    try:
        return tuple(int(x) for x in version.split('.'))
    except (ValueError, AttributeError):
        return None


def compare_versions(v1: Optional[str], v2: Optional[str]) -> int:
    """Compare semantic versions. Returns 1 if v1 > v2, -1 if v1 < v2, 0 if equal.

    An unparsable version sorts below any parsable one.
    """
    if not v1:
        return -1
    if not v2:
        return 1

    parts1 = parse_version(v1)
    parts2 = parse_version(v2)

    if parts1 is None and parts2 is None:
        return 0
    if parts1 is None:
        return -1
    if parts2 is None:
        return 1

    length = max(len(parts1), len(parts2))
    parts1 += (0,) * (length - len(parts1))
    parts2 += (0,) * (length - len(parts2))

    if parts1 > parts2:
        return 1
    if parts1 < parts2:
        return -1
    return 0


def clear_cache() -> bool:
    """Clear the dependency cache file."""
    cache_file = get_cache_file()
    if cache_file.exists():
        try:
            cache_file.unlink()
            return True
        except OSError:
            return False
    return False


def check_missing_required(missing: list[tuple[str, str]]) -> None:
    """Error if any required values are missing in non-interactive mode."""
    if missing:
        print(f"{Colors.FAIL}Error: Non-interactive mode requires the following:{Colors.ENDC}")
        for flag, desc in missing:
            print(f"  {flag}: {desc}")
        print(f"\nRun without --non-interactive for interactive prompts, or provide the missing options.")
        raise typer.Exit(1)


def do_init_thunderstore(
    project: Project,
    namespace: Optional[str] = None,
    description: Optional[str] = None,
    website_url: Optional[str] = None,
    package_name_override: Optional[str] = None,
    non_interactive: bool = False,
) -> None:
    """Initialize Thunderstore metadata for an existing project."""
    project_name = project.name
    print(f"{Colors.HEADER}Initializing Thunderstore metadata for '{project_name}'{Colors.ENDC}")

    existing = project.get_releases_path(create=False)
    if existing:
        print(f"{Colors.FAIL}Error: '{project_name}' already has Thunderstore metadata: "
              f"{os.path.join(existing, 'manifest.json')}{Colors.ENDC}")
        raise typer.Exit(1)

    template_dir = get_templates_dir()

    project_path = project.project_dir
    releases_path = project.get_releases_path(create=True)

    if not os.path.exists(os.path.join(releases_path, 'README.md')):
        check_readme_anchors(template_dir)

    if project.project_type:
        project_type = project.project_type
    else:
        print(f"{Colors.BLUE}Found project in: {project.repo}{Colors.ENDC}")
        project_type = detect_project_type(project_path)
        if not project_type:
            print(f"{Colors.FAIL}Error: Could not detect project type (no metadata folder or missing Info.json/*.mod.json){Colors.ENDC}")
            raise typer.Exit(1)
        print(f"{Colors.BLUE}Detected project type: {project_type}{Colors.ENDC}")

    defaults = get_defaults()
    default_namespace = defaults.get('namespace', '')
    default_website = defaults.get('website_url', '')

    missing: list[tuple[str, str]] = []

    def ask(message: str, hint: str, **kwargs) -> str:
        answer = prompts.text(message, hint, **kwargs)
        if answer is None:
            raise PromptCanceled()
        return answer

    if namespace is not None:
        final_namespace = namespace
    elif non_interactive:
        if default_namespace:
            final_namespace = default_namespace
        else:
            missing.append(("--namespace / -n", "Thunderstore namespace/author"))
            final_namespace = ""
    else:
        print(f"\n{Colors.HEADER}Enter Thunderstore package information:{Colors.ENDC}")
        hint = "Pass -n/--namespace" + (", or -y to use the configured default." if default_namespace else ".")
        if default_namespace:
            final_namespace = ask(f"Namespace/Author [{default_namespace}]:", hint, default=default_namespace,
                                  validate=lambda text: validate_package_name(text)[0] if text else True)
            if not final_namespace:
                final_namespace = default_namespace
        else:
            final_namespace = ask("Namespace/Author (e.g., AlexNeargarder):", hint,
                                  validate=lambda text: validate_package_name(text)[0])
            if not final_namespace:
                raise typer.Exit()

    suggested_name = sanitize_package_name(project_name)
    if package_name_override is not None:
        final_package_name = package_name_override
    elif non_interactive:
        final_package_name = suggested_name
    else:
        final_package_name = ask(f"Package name [{suggested_name}]:",
                                 "Pass -p/--package-name, or -y to use the suggested name.",
                                 default=suggested_name,
                                 validate=lambda text: validate_package_name(text)[0] if text else True)
        if not final_package_name:
            final_package_name = suggested_name

    for flag, label, value in (("-n/--namespace", "Namespace", final_namespace),
                               ("-p/--package-name", "Package name", final_package_name)):
        if value:
            valid, rule = validate_package_name(value)
            if not valid:
                print(f"{Colors.FAIL}Error: {label} '{value}' ({flag}): {rule}{Colors.ENDC}")
                raise typer.Exit(1)

    if description is not None:
        final_description = description
    elif non_interactive:
        missing.append(("--description / -d", "Package description (max 250 chars)"))
        final_description = ""
    else:
        final_description = ask("Description (max 250 chars):", "Pass -d/--description.")

    if len(final_description) > 250:
        print(f"{Colors.WARNING}Warning: Description truncated to 250 characters{Colors.ENDC}")
        final_description = final_description[:250]

    from_default = False
    if website_url is not None:
        final_website_url = website_url
    elif non_interactive:
        final_website_url = default_website
        from_default = True
    else:
        if default_website:
            final_website_url = ask(f"Website/GitHub URL [{default_website}]:",
                                    "Pass -w/--website-url, or -y to use the configured default.",
                                    default=default_website, validate=website_url_check)
            if not final_website_url:
                final_website_url = default_website
                from_default = True
        else:
            final_website_url = ask("Website/GitHub URL:", "Pass -w/--website-url, or -y to leave it empty.",
                                    validate=website_url_check)

    valid, rule = validate_website_url(final_website_url)
    if not valid:
        if from_default:
            config_file = get_nix_config_file() if nix_managed_option('defaults.website_url') else get_config_file()
            website_source = f"defaults.website_url in {config_file}"
        else:
            website_source = "-w/--website-url"
        print(f"{Colors.FAIL}Error: Website URL '{final_website_url}' ({website_source}): {rule}{Colors.ENDC}")
        raise typer.Exit(1)

    check_missing_required(missing)

    existing_changelog = project.get_changelog_path()
    os.makedirs(releases_path, exist_ok=True)

    changelog_path = find_changelog(releases_path)
    if not changelog_path and existing_changelog:
        changelog_path = os.path.join(releases_path, os.path.basename(existing_changelog))
        shutil.move(existing_changelog, changelog_path)
        print(f"{Colors.GREEN}Moved {existing_changelog} to {changelog_path}{Colors.ENDC}")
    elif not changelog_path:
        changelog_path = os.path.join(releases_path, 'Changelog.md')
        print(f"{Colors.WARNING}Changelog not found, creating default{Colors.ENDC}")
        with open(changelog_path, 'w', encoding='utf-8') as f:
            f.write('## v1.0.0 (unreleased)\n- Initial release\n')

    try:
        detected_deps = detect_dependencies(project_path, project_type)
        dependencies = get_dependencies()
    except DependencyVersionsUnavailable as e:
        fail_dependency_versions(e)

    if len(detected_deps) > 1:
        print(f"{Colors.BLUE}Detected dependencies:{Colors.ENDC}")
        for dep in detected_deps:
            if dep != dependencies['UMM']:
                print(f"  - {dep}")

    manifest_path = os.path.join(releases_path, 'manifest.json')
    manifest_data = {
        "name": final_package_name,
        "author": final_namespace,
        "version_number": "1.0.0",
        "website_url": final_website_url,
        "description": final_description,
        "dependencies": detected_deps
    }

    with open(manifest_path, 'w', encoding='utf-8') as f:
        json.dump(manifest_data, f, indent=2)

    print(f"{Colors.GREEN}Created manifest.json{Colors.ENDC}")

    readme_template = os.path.join(template_dir, 'ThunderstorePackage', 'README.md')
    readme_dest = os.path.join(releases_path, 'README.md')

    if os.path.exists(readme_dest):
        print(f"{Colors.BLUE}README.md already exists, skipping{Colors.ENDC}")
    else:
        with open(readme_template, 'r', encoding='utf-8') as f:
            readme_content = f.read()

        readme_content = readme_content.replace('PROJECT_NAME', project_name)
        readme_content = readme_content.replace('DESCRIPTION_PLACEHOLDER', final_description)
        readme_content = readme_content.replace('FEATURES_PLACEHOLDER', '*Describe your mod\'s features here*')
        readme_content = readme_content.replace('WEBSITE_URL', final_website_url)

        with open(readme_dest, 'w', encoding='utf-8') as f:
            f.write(readme_content)

        print(f"{Colors.GREEN}Created README.md{Colors.ENDC}")

    icon_template = os.path.join(template_dir, 'ThunderstorePackage', 'icon.png')
    icon_dest = os.path.join(releases_path, 'icon.png')

    if os.path.exists(icon_dest):
        print(f"{Colors.BLUE}icon.png already exists, skipping{Colors.ENDC}")
    elif os.path.exists(icon_template):
        copy_file(icon_template, icon_dest)
        print(f"{Colors.GREEN}Created icon.png{Colors.ENDC}")
        print(f"{Colors.WARNING}{WARNING_ICON}Replace icon.png with a custom 256x256 image!{Colors.ENDC}")
    else:
        print(f"{Colors.WARNING}Warning: Icon template not found at {icon_template}{Colors.ENDC}")

    print(f"\n{Colors.GREEN}{Colors.BOLD}{CHECK} Thunderstore metadata initialized!{Colors.ENDC}")
    print(f"{Colors.CYAN}Location:{Colors.ENDC} {releases_path}")
    print(f"\n{Colors.CYAN}Files created:{Colors.ENDC}")
    print(f"  - manifest.json")
    print(f"  - README.md (customize for Thunderstore)")
    print(f"  - icon.png ({WARNING_ICON}placeholder - replace with 256x256 custom icon!)")
    print(f"\n{Colors.CYAN}Next steps:{Colors.ENDC}")
    print(f"  1. Edit {releases_path}/README.md")
    print(f"  2. Replace icon.png with custom icon")
    print(f"  3. Review manifest.json dependencies")
    print(f"  4. Run: bt package {shell_quote(project_name)}")


def _copy_to_release_dir(zip_path: str, namespace: str, package_name: str) -> None:
    """Copy a packaged zip to the central release directory, if configured."""
    release_dir = get_release_dir()
    if not release_dir:
        return

    try:
        os.makedirs(release_dir, exist_ok=True)

        prefix = f"{namespace}-{package_name}-"
        for existing in os.listdir(release_dir):
            if existing.startswith(prefix) and existing.endswith('.zip'):
                os.remove(os.path.join(release_dir, existing))

        dest_path = os.path.join(release_dir, os.path.basename(zip_path))
        shutil.copy2(zip_path, dest_path)
        print(f"{Colors.GREEN}Copied to release dir:{Colors.ENDC} {dest_path}")
    except OSError as e:
        print(f"{Colors.WARNING}Warning: Could not copy to release dir: {e}{Colors.ENDC}")


PACKAGE_VERSION_RE = re.compile(r'^\d+\.\d+\.\d+$')


def _dependency_parts(dep: str) -> tuple[str, str]:
    name, _, version = dep.rpartition('-')
    return name, version


def _three_part(version: str) -> str:
    return '.'.join(version.split('.')[:3])


def compiled_library_versions(dll_paths: list[str]) -> dict[str, str]:
    """The Major.Minor.Patch of each library in CSPROJ_LIBRARY_DEPENDENCIES the DLLs' AssemblyRef tables name, the highest across them."""
    refs: dict[str, str] = {}
    for dll_path in dll_paths:
        for ref, ref_version in assembly_references(dll_path).items():
            if compare_versions(ref_version, refs.get(ref)) > 0:
                refs[ref] = ref_version
    return {library: _three_part(refs[library]) for library, _ in CSPROJ_LIBRARY_DEPENDENCIES if library in refs}


def _csproj_property(project_path: str, name: str) -> Optional[str]:
    ns = {'msbuild': 'http://schemas.microsoft.com/developer/msbuild/2003'}
    for csproj in find_csproj_files(project_path):
        try:
            root = ET.parse(csproj).getroot()
        except ET.ParseError:
            continue
        for element in root.findall(f'.//msbuild:{name}', ns) + root.findall(f'.//{name}'):
            if element.text and element.text.strip():
                return element.text.strip()
    return None


def read_version_metadata(metadata_dir: str, project_type: Optional[str]) -> tuple[Optional[str], Optional[dict]]:
    """The project's Info.json or *.mod.json path and contents; (None, None) for a type or folder without one."""
    type_info = PROJECT_TYPES.get(project_type, {})
    if not type_info.get("version_file_label"):
        return None, None
    version_file = _find_metadata_file(metadata_dir, type_info["metadata_patterns"])
    return version_file, read_json_file(version_file) if version_file else None


def expected_assemblies(project: Project, version_data: Optional[dict]) -> list[str]:
    data = version_data or {}
    if isinstance(data.get('AssemblyName'), str) and data['AssemblyName']:
        return [data['AssemblyName']]
    if isinstance(data.get('Assemblies'), list) and data['Assemblies']:
        return [str(a) for a in data['Assemblies']]
    assembly = _csproj_property(project.project_dir, 'AssemblyName')
    return [f"{assembly or project.name}.dll"]


def stale_assembly_warnings(project_dir: str, dll_path: str) -> list[str]:
    dll_name = os.path.basename(dll_path)
    dll_mtime = os.path.getmtime(dll_path)
    newer_build = None
    newest_source = 0.0
    for root, dirs, files in os.walk(project_dir):
        in_bin = f"{os.sep}bin{os.sep}" in f"{root}{os.sep}"
        dirs[:] = [d for d in dirs if d not in ('obj', '.vs', '.git')]
        for f in files:
            path = os.path.join(root, f)
            if in_bin and f == dll_name and os.path.getmtime(path) > dll_mtime \
                    and not filecmp.cmp(path, dll_path, shallow=False):
                newer_build = path
            elif not in_bin and f.endswith('.cs'):
                newest_source = max(newest_source, os.path.getmtime(path))
    warnings = []
    if newer_build:
        warnings.append(f"{dll_name} in the metadata folder is older than the build output {newer_build}")
    if newest_source > dll_mtime:
        warnings.append(f"source files changed after {dll_name} was built")
    return warnings


def _install_folder(project: Project) -> str:
    return _csproj_property(project.project_dir, 'InstallFolderName') or project.name


def _ask_yes_no(question: str, hint: str, default: bool) -> bool:
    answer = prompts.confirm(question, hint, default=default)
    if answer is None:
        raise PromptCanceled()
    return answer


class PackageCheckFailed(Exception):
    """A failed check that stops the package before any later check runs."""

    def __init__(self, message: str, hint: Optional[str] = None):
        super().__init__(message)
        self.hint = hint


@dataclass
class PackageReport:
    """The failures and warnings of one project's pre-package checks."""
    failures: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def warn(self, text: str, newline: bool = False, icon: bool = True) -> None:
        print(f"{chr(10) if newline else ''}{Colors.WARNING}{WARNING_ICON if icon else ''}Warning: {text}{Colors.ENDC}")
        self.warnings.append(text)


class Packaged(NamedTuple):
    version: str
    zip_path: str


def _resolve_dependencies(
    report: PackageReport,
    current_deps: list[str],
    required_deps: list[str],
    floors: dict[str, str],
    non_interactive: bool,
    update_deps: Optional[bool],
    add_missing_deps: Optional[bool],
) -> list[str]:
    versions = get_dependency_versions()
    from_fallback = sorted((_read_dependency_cache() or {}).get('fallbacks') or [])
    key_for = {f"{ns}-{pkg}": key for key, (ns, pkg) in THUNDERSTORE_PACKAGES.items()}
    latest = {key: f"{ns}-{pkg}-{versions[key]}" for key, (ns, pkg) in THUNDERSTORE_PACKAGES.items()}

    if from_fallback:
        report.warn(f"Thunderstore was unreachable on the last fetch; versions for {', '.join(from_fallback)} "
                    f"are cached values. Run 'bt deps --refresh' once online to check them.", newline=True)

    deps = list(current_deps)
    upgrades = []
    for i, dep in enumerate(deps):
        name, version = _dependency_parts(dep)
        key = key_for.get(name)
        if key and compare_versions(versions[key], version) > 0:
            upgrades.append((i, dep, latest[key]))

    if upgrades:
        print(f"\n{Colors.WARNING}Outdated dependencies detected:{Colors.ENDC}")
        for _, old_dep, new_dep in upgrades:
            print(f"  {old_dep} {ARROW} {new_dep}")
        if update_deps is not None or non_interactive:
            should_update = update_deps is not False
        else:
            should_update = _ask_yes_no("Update dependencies to latest versions?",
                                        "Pass --update-deps or --no-update-deps.", True)
        if should_update:
            for i, _, new_dep in upgrades:
                deps[i] = new_dep
            print(f"{Colors.GREEN}Updating dependencies to the latest versions{Colors.ENDC}")
        else:
            print(f"{Colors.CYAN}Keeping existing dependency versions{Colors.ENDC}")

    present = {_dependency_parts(dep)[0] for dep in deps}
    missing = [dep for dep in required_deps if _dependency_parts(dep)[0] not in present]
    if missing:
        report.warn(f"Dependencies the project needs but manifest.json lacks: {', '.join(missing)}", newline=True)
        if add_missing_deps is not None or non_interactive:
            should_add = add_missing_deps is not False
        else:
            should_add = _ask_yes_no("Add missing dependencies to manifest?",
                                     "Pass --add-missing-deps or --no-add-missing-deps.", True)
        if should_add:
            deps.extend(missing)
            print(f"{Colors.GREEN}Adding missing dependencies{Colors.ENDC}")
        else:
            print(f"{Colors.CYAN}Continuing without adding missing dependencies{Colors.ENDC}")

    for i, dep in enumerate(deps):
        name, version = _dependency_parts(dep)
        key = key_for.get(name)
        floor = floors.get(key) if key else None
        if not floor or compare_versions(floor, version) <= 0:
            continue
        if compare_versions(floor, versions[key]) > 0:
            report.warn(f"the mod needs {key} {floor}, newer than the latest published {versions[key]}. "
                        f"Run 'bt deps --refresh' if {key} {floor} has been published.")
            continue
        deps[i] = f"{name}-{floor}"
        print(f"{Colors.GREEN}Raising {dep} {ARROW} {deps[i]}: the mod needs {key} {floor}{Colors.ENDC}")

    for dep in deps:
        name, version = _dependency_parts(dep)
        key = key_for.get(name)
        if key and compare_versions(version, versions[key]) > 0:
            report.warn(f"manifest.json's dependency {dep} pins {key} {version}, above the latest published "
                        f"{versions[key]}: Thunderstore refuses the upload until {key} {version} is published. Run "
                        f"'bt deps --refresh' if it has been published since the cache was fetched.")
    return deps


PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'

ICON_SIZE = (256, 256)

DEPENDENCY_RE = re.compile(r'^[A-Za-z0-9_]+-[A-Za-z0-9_]+-\d+\.\d+\.\d+$')


def png_size(path: str) -> Optional[tuple[int, int]]:
    with open(path, 'rb') as f:
        head = f.read(24)
    if len(head) < 24 or head[:8] != PNG_SIGNATURE or head[12:16] != b'IHDR':
        return None
    return struct.unpack('>II', head[16:24])


def package_failures(manifest: dict, icon_path: str, readme_path: str, project_type: str,
                     metadata_dir: str) -> list[str]:
    failures = []

    try:
        read_text_file(readme_path)
    except PackageInputError as e:
        failures.append(str(e))

    size = png_size(icon_path)
    if size is None:
        failures.append(f"{icon_path} is not a PNG file; Thunderstore needs a 256x256 PNG icon")
    elif size != ICON_SIZE:
        failures.append(f"{icon_path} is {size[0]}x{size[1]}; Thunderstore needs a 256x256 PNG icon")

    name = manifest.get('name')
    if not isinstance(name, str) or not name:
        failures.append("manifest.json has no name")
    else:
        valid, rule = validate_package_name(name)
        if not valid:
            failures.append(f"manifest.json name '{name}': {rule}")
    version = manifest.get('version_number')
    if not isinstance(version, str) or not PACKAGE_VERSION_RE.match(version):
        failures.append(f"manifest.json version_number '{version}' is not Major.Minor.Patch")
    description = manifest.get('description', '')
    if not isinstance(description, str):
        failures.append("manifest.json description is not text")
    elif len(description) > 250:
        failures.append(f"manifest.json description is {len(description)} characters; Thunderstore allows 250")
    website_url = manifest.get('website_url')
    if isinstance(website_url, str):
        valid, rule = validate_website_url(website_url)
        if not valid:
            failures.append(f"manifest.json website_url '{website_url}': {rule}")
    dependencies = manifest.get('dependencies', [])
    if not isinstance(dependencies, list):
        failures.append("manifest.json dependencies is not a list")
        dependencies = []
    for dep in dependencies:
        if not isinstance(dep, str) or not DEPENDENCY_RE.match(dep):
            failures.append(f"manifest.json dependency '{dep}' is not Namespace-Name-Major.Minor.Patch")

    if project_type == 'wardrobe':
        for f in sorted(os.listdir(metadata_dir)):
            if fnmatch.fnmatch(f, '*.fa.json'):
                wearer = read_json_file(os.path.join(metadata_dir, f)).get('Wearer')
                if not isinstance(wearer, str) or not wearer.strip():
                    failures.append(f"{f} has an empty Wearer; set it to the bro who wears this outfit")

    return failures


def _zip_tree(source_dir: str, zip_path: str) -> None:
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED, strict_timestamps=False) as zipf:
        for root, dirs, files in os.walk(source_dir):
            for file in files:
                file_path = os.path.join(root, file)
                zipf.write(file_path, os.path.relpath(file_path, source_dir))




README_FEATURES_PLACEHOLDER = "*Describe your mod's features here*"

README_PLACEHOLDER_RE = re.compile(r'\w*_PLACEHOLDER\w*')

OUTDATED_CHANGELOG_FAILURE = "Changelog is outdated. Use --allow-outdated-changelog to package anyway."

NO_AUTHOR_FAILURE = "No author set in manifest.json. Edit manifest.json to add an author."


def _file_digest(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 16), b''):
            digest.update(chunk)
    return digest.hexdigest()


def placeholder_files(metadata_dir: str, project_type: Optional[str], template_dir: str) -> list[tuple[str, str]]:
    """Files under metadata_dir with the content of one of the type's template placeholder_files.

    Each is (its path relative to metadata_dir, the template file it matches).
    """
    type_info = PROJECT_TYPES.get(project_type, {})
    template_root = os.path.join(template_dir, type_info.get('template_dir_name') or '')
    placeholders: dict[str, str] = {}
    for name in type_info.get('placeholder_files', []):
        path = os.path.join(template_root, name)
        if os.path.isfile(path):
            placeholders[_file_digest(path)] = name
    if not placeholders:
        return []
    sizes = {os.path.getsize(os.path.join(template_root, name)) for name in placeholders.values()}

    found = []
    for root, dirs, files in os.walk(metadata_dir):
        dirs[:] = sorted(d for d in dirs if d not in ('bin', 'obj', '.vs', '.git'))
        for f in sorted(files):
            path = os.path.join(root, f)
            if os.path.getsize(path) in sizes:
                template_file = placeholders.get(_file_digest(path))
                if template_file:
                    found.append((os.path.relpath(path, metadata_dir), template_file))
    return found


def _placeholder_warnings(report: PackageReport, readme_path: str, manifest: dict, metadata_dir: str,
                          project_type: Optional[str], template_dir: str) -> None:
    with open(readme_path, 'r', encoding='utf-8-sig', errors='replace') as f:
        readme = f.read()
    leftovers = [README_FEATURES_PLACEHOLDER] if README_FEATURES_PLACEHOLDER in readme else []
    leftovers += sorted(set(README_PLACEHOLDER_RE.findall(readme)))
    if leftovers:
        report.warn(f"README.md still has the template's placeholder text: {', '.join(leftovers)}")

    website_url = manifest.get('website_url')
    if not isinstance(website_url, str) or not website_url.strip():
        report.warn("manifest.json has an empty website_url")

    template_name = PROJECT_TYPES.get(project_type, {}).get('template_dir_name')
    for path, template_file in placeholder_files(metadata_dir, project_type, template_dir):
        report.warn(f"{path} is still the {template_name}'s placeholder {template_file}")


@dataclass
class _PackagePlan:
    releases_path: str
    manifest_path: str
    readme_path: str
    icon_path: str
    changelog_path: Optional[str]
    changelog_content: Optional[str]
    metadata_dir: str
    install_subdir: str
    version_file_label: Optional[str]
    version: str
    version_file: Optional[str]
    version_data: Optional[dict]
    manifest_data: dict
    old_manifest_version: object
    namespace: str
    package_name: str


_PACKAGE_STOPS = (PackageCheckFailed, PackageInputError, DependencyVersionsUnavailable, TemplatesDirNotFound)


@exit_on_os_error()
def do_package(
    project: Project,
    version_override: Optional[str] = None,
    non_interactive: bool = False,
    allow_outdated_changelog: bool = False,
    overwrite: bool = False,
    update_deps: Optional[bool] = None,
    add_missing_deps: Optional[bool] = None,
    keep_unreleased: bool = False,
) -> Packaged:
    """Create Thunderstore package for an existing project."""
    report = PackageReport()
    try:
        plan = _read_package(project, report, version_override, non_interactive, allow_outdated_changelog,
                             update_deps, add_missing_deps, check=False)
    except _PACKAGE_STOPS as e:
        print(f"{Colors.FAIL}Error: {e}{Colors.ENDC}")
        if getattr(e, 'hint', None):
            print(e.hint)
        raise typer.Exit(1)
    if report.failures:
        for failure in report.failures:
            print(f"{Colors.FAIL}Error: {failure}{Colors.ENDC}")
        raise typer.Exit(1)
    return _write_package(project, plan, overwrite, non_interactive, keep_unreleased)


@exit_on_os_error()
def check_package(
    project: Project,
    version_override: Optional[str] = None,
    allow_outdated_changelog: bool = False,
    update_deps: Optional[bool] = None,
    add_missing_deps: Optional[bool] = None,
    os_error_failures: bool = False,
) -> PackageReport:
    """Run do_package's checks, answering its prompts as -y does, and print their failures; writes nothing.

    With os_error_failures, a failed file operation is a failure in the report rather than an exit.
    """
    report = PackageReport()
    try:
        _read_package(project, report, version_override, True, allow_outdated_changelog,
                      update_deps, add_missing_deps, check=True)
    except _PACKAGE_STOPS as e:
        hint = getattr(e, 'hint', None)
        report.failures.append(f"{e}. {hint}" if hint else str(e))
    except OSError as e:
        if not os_error_failures:
            raise
        report.failures.append(os_error_text(e))
    for failure in report.failures:
        print(f"{Colors.FAIL}Error: {failure}{Colors.ENDC}")
    return report


def _read_package(
    project: Project,
    report: PackageReport,
    version_override: Optional[str],
    non_interactive: bool,
    allow_outdated_changelog: bool,
    update_deps: Optional[bool],
    add_missing_deps: Optional[bool],
    check: bool,
) -> _PackagePlan:
    """Read the project's package inputs and run every check, writing nothing.

    Under check an outdated changelog and a missing author are failures in report, not stops.
    A check that stops raises one of _PACKAGE_STOPS.
    """
    template_dir = get_templates_dir()
    project_name = project.name
    project_path = project.project_dir
    releases_path = project.get_releases_path(create=False)

    if not releases_path:
        print(f"{Colors.FAIL}Error: '{project_name}' has no Thunderstore metadata (manifest.json){Colors.ENDC}")
        print(f"Run: bt init-thunderstore {shell_quote(project_name)}")
        raise typer.Exit(1)

    manifest_path = os.path.join(releases_path, 'manifest.json')
    readme_path = os.path.join(releases_path, 'README.md')
    icon_path = os.path.join(releases_path, 'icon.png')
    changelog_path = find_changelog(releases_path)

    for path, label in ((readme_path, 'README.md'), (icon_path, 'icon.png')):
        if not os.path.exists(path):
            raise PackageCheckFailed(f"{label} not found")

    project_type = detect_project_type(project_path)
    if not project_type:
        raise PackageCheckFailed("Could not detect project type")

    metadata_dir = find_mod_metadata_dir(project_path)
    if not metadata_dir:
        raise PackageCheckFailed("Could not find metadata folder")
    type_info = PROJECT_TYPES.get(project_type, {})

    manifest_data = read_json_file(manifest_path)
    changelog_content = read_text_file(changelog_path) if changelog_path else None
    version_file, version_data = read_version_metadata(metadata_dir, project_type)

    compiled: dict[str, str] = {}
    if type_info.get("has_code", True):
        expected = expected_assemblies(project, version_data)
        missing_dlls = [n for n in expected if not os.path.isfile(os.path.join(metadata_dir, n))]
        if missing_dlls:
            raise PackageCheckFailed(f"{', '.join(missing_dlls)} not found in {metadata_dir}", "Build the project first")
        dll_paths = [os.path.join(metadata_dir, name) for name in expected]
        for dll_path in dll_paths:
            for warning in stale_assembly_warnings(project_path, dll_path):
                report.warn(warning)
        compiled = compiled_library_versions(dll_paths)

    icon_template = os.path.join(template_dir, 'ThunderstorePackage', 'icon.png')
    if os.path.exists(icon_template) and filecmp.cmp(icon_path, icon_template, shallow=False):
        report.warn("Using placeholder icon")
    _placeholder_warnings(report, readme_path, manifest_data, metadata_dir, project_type, template_dir)

    changelog_name = os.path.basename(changelog_path) if changelog_path else None
    if not changelog_path:
        report.warn(f"no Changelog.md in {releases_path}; the package will have no CHANGELOG.md")
    version_label = type_info.get("version_file_label") or "metadata"

    if version_override:
        version = version_override[1:] if version_override[:1] in ('v', 'V') else version_override
        if not PACKAGE_VERSION_RE.match(version):
            raise PackageCheckFailed(f"--version must be Major.Minor.Patch (e.g. 1.2.0), got '{version_override}'")
        print(f"{Colors.CYAN}Using version override: {version}{Colors.ENDC}")
    else:
        changelog_version = parse_changelog(changelog_content)[0] if changelog_content is not None else None
        versions = {
            'manifest.json': manifest_data.get('version_number'),
            version_label: (version_data or {}).get('Version'),
        }
        if changelog_name:
            versions = {changelog_name: changelog_version, **versions}

        valid_versions = {}
        for source, ver in versions.items():
            if ver is None:
                continue
            if not isinstance(ver, str) or not PACKAGE_VERSION_RE.match(ver):
                report.warn(f"{source} version '{ver}' is not a numeric version (Major.Minor.Patch) and will be ignored")
                continue
            valid_versions[source] = ver

        if not valid_versions:
            raise PackageCheckFailed("Could not find version in any file",
                                     "Expected version in Changelog.md, manifest.json, or Info.json/.mod.json")

        highest_source = None
        for source, ver in valid_versions.items():
            if highest_source is None or compare_versions(ver, valid_versions[highest_source]) > 0:
                highest_source = source
        version = valid_versions[highest_source]

        print(f"{Colors.CYAN}Package version: {version}{Colors.ENDC}")

        if changelog_version and compare_versions(changelog_version, version) < 0:
            report.warn(f"{changelog_name} is out of date!", newline=True, icon=False)
            print(f"{Colors.CYAN}Changelog version: {changelog_version}{Colors.ENDC}")
            print(f"{Colors.CYAN}Highest version found: {version} (from {highest_source}){Colors.ENDC}")
            print(f"\n{Colors.WARNING}Did you forget to update {changelog_name}?{Colors.ENDC}")

            if allow_outdated_changelog:
                pass
            elif check:
                report.failures.append(OUTDATED_CHANGELOG_FAILURE)
            elif non_interactive:
                raise PackageCheckFailed(OUTDATED_CHANGELOG_FAILURE)
            else:
                if not _ask_yes_no(f"Continue packaging with version {version}?",
                                   "Pass --allow-outdated-changelog to package anyway.", False):
                    print(f"\n{Colors.CYAN}Packaging canceled.{Colors.ENDC}")
                    print(f"Update {changelog_name} to version {version} before packaging.")
                    raise typer.Exit()

    namespace = manifest_data.get('author', 'Unknown')
    package_name = manifest_data.get('name', project_name.replace(' ', '_'))

    if namespace == 'Unknown' or not namespace:
        report.warn("No author/namespace set in manifest.json", newline=True, icon=False)
        print(f"{Colors.CYAN}The author field is used for the package filename and Thunderstore namespace.{Colors.ENDC}")

        if check:
            report.failures.append(NO_AUTHOR_FAILURE)
        elif non_interactive:
            raise PackageCheckFailed(NO_AUTHOR_FAILURE)
        else:
            no_author_hint = "Edit manifest.json to add an author."
            if _ask_yes_no("Set author name now?", no_author_hint, True):
                namespace = prompts.text(
                    "Enter namespace/author (alphanumeric + underscores only):", no_author_hint,
                    validate=lambda text: validate_package_name(text)[0]
                )
                if namespace is None:
                    raise PromptCanceled()
                manifest_data['author'] = namespace
                print(f"{Colors.GREEN}Author set to: {namespace}{Colors.ENDC}")
            else:
                print(f"{Colors.WARNING}Continuing with 'Unknown' as author (package will be named Unknown-{package_name}-{version}.zip){Colors.ENDC}")

    floors = {dep_key: compiled[library] for library, dep_key in CSPROJ_LIBRARY_DEPENDENCIES if library in compiled}

    manifest_data['dependencies'] = _resolve_dependencies(
        report,
        manifest_data.get('dependencies', []),
        detect_dependencies(project_path, project_type, report.warn),
        floors, non_interactive, update_deps, add_missing_deps,
    )
    old_manifest_version = manifest_data.get('version_number')
    manifest_data['version_number'] = version

    report.failures.extend(package_failures(manifest_data, icon_path, readme_path, project_type, metadata_dir))

    return _PackagePlan(
        releases_path=releases_path,
        manifest_path=manifest_path,
        readme_path=readme_path,
        icon_path=icon_path,
        changelog_path=changelog_path,
        changelog_content=changelog_content,
        metadata_dir=metadata_dir,
        install_subdir=type_info.get("install_subdir", "Mods"),
        version_file_label=type_info.get("version_file_label"),
        version=version,
        version_file=version_file,
        version_data=version_data,
        manifest_data=manifest_data,
        old_manifest_version=old_manifest_version,
        namespace=namespace,
        package_name=package_name,
    )


def _write_package(project: Project, plan: _PackagePlan, overwrite: bool, non_interactive: bool,
                   keep_unreleased: bool) -> Packaged:
    releases_path = plan.releases_path
    version = plan.version
    changelog_path = plan.changelog_path
    changelog_content = plan.changelog_content
    changelog_name = os.path.basename(changelog_path) if changelog_path else None
    version_data = plan.version_data
    version_file = plan.version_file
    manifest_data = plan.manifest_data

    new_version_data = None
    if version_data is not None:
        new_version_data = dict(version_data, Version=version)

    zip_filename = f"{plan.namespace}-{plan.package_name}-{version}.zip"
    zip_path = os.path.join(releases_path, zip_filename)
    replacing = os.path.exists(zip_path)

    if replacing:
        print(f"\n{Colors.WARNING}Package {zip_filename} already exists{Colors.ENDC}")
        if overwrite:
            pass
        elif non_interactive:
            print(f"\n{Colors.FAIL}Error: Package already exists. Use --overwrite to replace it.{Colors.ENDC}")
            raise typer.Exit(1)
        else:
            if not _ask_yes_no("Overwrite existing package?", "Pass --overwrite to replace it.", True):
                print(f"\n{Colors.CYAN}Packaging canceled.{Colors.ENDC}")
                print(f"To create a new package, update the version in {changelog_name or 'manifest.json'}")
                raise typer.Exit()

    changelog_cleaned = None
    if changelog_content is not None:
        changelog_cleaned = re.sub(
            r'(##\s*v?\d+\.\d+\.\d+:?)\s*\(unreleased\)',
            r'\1',
            changelog_content,
            flags=re.IGNORECASE
        )

    print(f"{Colors.CYAN}Creating package: {zip_filename}{Colors.ENDC}")
    partial_zip = os.path.join(releases_path, f".{zip_filename}.partial")
    try:
        with tempfile.TemporaryDirectory() as temp_dir:
            write_json_file(os.path.join(temp_dir, 'manifest.json'), manifest_data)
            # Thunderstore rejects a README that starts with a UTF-8 BOM
            with open(plan.readme_path, 'r', encoding='utf-8-sig', newline='') as source:
                readme_text = source.read()
            with open(os.path.join(temp_dir, 'README.md'), 'w', encoding='utf-8', newline='') as f:
                f.write(readme_text)
            shutil.copy2(plan.icon_path, os.path.join(temp_dir, 'icon.png'))
            if changelog_cleaned is not None:
                with open(os.path.join(temp_dir, 'CHANGELOG.md'), 'w', encoding='utf-8') as f:
                    f.write(changelog_cleaned)

            target_dir = os.path.join(temp_dir, 'UMM', plan.install_subdir, _install_folder(project))
            os.makedirs(target_dir, exist_ok=True)
            copyanything(plan.metadata_dir, target_dir)
            if new_version_data is not None:
                write_json_file(os.path.join(target_dir, os.path.relpath(version_file, plan.metadata_dir)),
                                new_version_data)

            _zip_tree(temp_dir, partial_zip)

        write_json_file(plan.manifest_path, manifest_data)
        if plan.old_manifest_version != version:
            print(f"{Colors.GREEN}Updated manifest.json version to {version}{Colors.ENDC}")
        else:
            print(f"{Colors.BLUE}manifest.json already at version {version}{Colors.ENDC}")

        if new_version_data is not None:
            version_file_name = os.path.basename(version_file)
            if new_version_data != version_data:
                write_json_file(version_file, new_version_data)
                print(f"{Colors.GREEN}Updated {version_file_name} version to {version}{Colors.ENDC}")
            else:
                print(f"{Colors.BLUE}{version_file_name} already at version {version}{Colors.ENDC}")
        elif plan.version_file_label:
            print(f"{Colors.WARNING}Warning: Could not find {plan.version_file_label} to sync version{Colors.ENDC}")

        if replacing:
            print(f"{Colors.BLUE}Replacing existing package{Colors.ENDC}")
        else:
            old_zips = [f for f in os.listdir(releases_path) if f.endswith('.zip')]
            if old_zips:
                prev_versions_dir = os.path.join(releases_path, 'Previous Versions')
                os.makedirs(prev_versions_dir, exist_ok=True)
                for old_zip in old_zips:
                    shutil.move(os.path.join(releases_path, old_zip), os.path.join(prev_versions_dir, old_zip))
                    print(f"{Colors.BLUE}Archived: {old_zip}{Colors.ENDC}")
        os.replace(partial_zip, zip_path)
    finally:
        if os.path.exists(partial_zip):
            os.remove(partial_zip)

    if not keep_unreleased and changelog_cleaned is not None and changelog_cleaned != changelog_content:
        with open(changelog_path, 'w', encoding='utf-8') as f:
            f.write(changelog_cleaned)
        print(f"{Colors.GREEN}Removed (unreleased) tag from {changelog_name}{Colors.ENDC}")

    zip_size = os.path.getsize(zip_path) / 1024

    print(f"\n{Colors.GREEN}{Colors.BOLD}{CHECK} Package created!{Colors.ENDC}")
    print(f"{Colors.CYAN}Version:{Colors.ENDC} {version}")
    print(f"{Colors.CYAN}File:{Colors.ENDC} {zip_path}")
    print(f"{Colors.CYAN}Size:{Colors.ENDC} {zip_size:.1f} KB")
    print(f"\n{Colors.CYAN}Package ready for Thunderstore upload!{Colors.ENDC}")

    _copy_to_release_dir(zip_path, plan.namespace, plan.package_name)
    return Packaged(version, os.path.abspath(zip_path))
