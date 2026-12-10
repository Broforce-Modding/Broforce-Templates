"""Template file operations and build props resolution."""
import errno
import fnmatch
import glob
import os
import re
import shutil
import stat
import subprocess
import uuid
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
from dataclasses import dataclass
from typing import Optional

from .paths import is_windows, is_wsl
from .project import local_path
from .project_types import GUIDS_ANCHOR, UMM_REFERENCE_ANCHOR


class TemplateAnchorError(Exception):
    """A template lacks text bt rewrites or inserts at."""

    def __init__(self, anchor: str):
        super().__init__(f"missing anchor '{anchor}'")
        self.anchor = anchor



def _make_writable(path: str) -> None:
    """Make all files and directories in a tree writable."""
    # Make the root directory writable first
    os.chmod(path, os.stat(path).st_mode | stat.S_IWUSR)
    for root, dirs, files in os.walk(path):
        for d in dirs:
            dir_path = os.path.join(root, d)
            os.chmod(dir_path, os.stat(dir_path).st_mode | stat.S_IWUSR)
        for f in files:
            file_path = os.path.join(root, f)
            os.chmod(file_path, os.stat(file_path).st_mode | stat.S_IWUSR)


def copy_file(src: str, dst: str) -> None:
    shutil.copyfile(src, dst)
    os.chmod(dst, os.stat(dst).st_mode | stat.S_IWUSR)


LOCAL_PROPS_NAME = 'LocalBroforcePath.props'

DEFAULT_GITIGNORE_LINES = (LOCAL_PROPS_NAME, 'bin/', 'obj/', '**/_ModContent/*.dll')


def _append_lines(path: str, lines: list[str]) -> None:
    existing = b''
    if os.path.exists(path):
        with open(path, 'rb') as f:
            existing = f.read()
    separator = b'\n' if existing and not existing.endswith(b'\n') else b''
    with open(path, 'ab') as f:
        f.write(separator + ''.join(f"{line}\n" for line in lines).encode())


def write_default_gitignore(repo_path: str) -> list[str]:
    """Write the default .gitignore, or append the default lines an existing one lacks; return the lines written."""
    path = os.path.join(repo_path, '.gitignore')
    present = set()
    if os.path.exists(path):
        with open(path, encoding='utf-8-sig', errors='replace') as f:
            present = {line.strip() for line in f}
    missing = [line for line in DEFAULT_GITIGNORE_LINES if line not in present]
    if missing:
        _append_lines(path, missing)
    return missing


LICENSE_NAME = 'LICENSE'
DEFAULT_LICENSE_ID = 'GPL-3.0'
LICENSE_TEXT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'gpl-3.0.txt')


def ensure_local_props_ignored(repo_path: str) -> bool:
    try:
        result = subprocess.run(
            ['git', 'check-ignore', '-q', '--no-index', LOCAL_PROPS_NAME],
            cwd=repo_path, capture_output=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if result.returncode != 1:
        return False
    _append_lines(os.path.join(repo_path, '.gitignore'), [LOCAL_PROPS_NAME])
    return True


SIBLING_LIBS_REPOS = ('BroforceMods', 'Broforce-Templates')


def sibling_libs_repo(repo_path: str) -> Optional[str]:
    """The first of SIBLING_LIBS_REPOS beside repo_path that has a libs folder."""
    parent = os.path.dirname(os.path.abspath(repo_path))
    return next((name for name in SIBLING_LIBS_REPOS if os.path.isdir(os.path.join(parent, name, 'libs'))), None)


def own_libs_dir(repo_path: str) -> Optional[str]:
    """repo_path's own libs folder when it holds Assembly-CSharp.dll, which its build then takes as LibPath over any
    props value; else None."""
    path = os.path.join(os.path.abspath(repo_path), 'libs')
    return path if os.path.isfile(os.path.join(path, 'Assembly-CSharp.dll')) else None


_REVISION_LINE_RE = re.compile(r'^[ \t]*<!--\s*Revision:\s*\d+\s*-->[ \t]*\r?\n', re.MULTILINE)
_BROFORCE_PATH_LINE_RE = re.compile(r'^([ \t]*)<BroforcePath>[^<]*</BroforcePath>', re.MULTILINE)
_LIB_PATH_LINE_RE = re.compile(r'^([ \t]*)(?:<!--\s*)?<LibPath>[^<]*</LibPath>(?:\s*-->)?', re.MULTILINE)


def local_props_text(example: str, broforce_path: str, libs_repo: Optional[str]) -> str:
    """LocalBroforcePath.example.props' text without its Revision line, its BroforcePath set to broforce_path,
    and with libs_repo its LibPath set to that repo's libs beside the repo.

    Raises TemplateAnchorError when the example has no uncommented BroforcePath line.
    """
    text = _REVISION_LINE_RE.sub('', example, count=1)
    text, found = _BROFORCE_PATH_LINE_RE.subn(
        lambda m: f"{m.group(1)}<BroforcePath>{escape(broforce_path)}</BroforcePath>", text, count=1)
    if not found:
        raise TemplateAnchorError('<BroforcePath>')
    if libs_repo:
        lib_path = f"<LibPath>$(MSBuildThisFileDirectory)../{escape(libs_repo)}/libs</LibPath>"
        text, found = _LIB_PATH_LINE_RE.subn(lambda m: f"{m.group(1)}{lib_path}", text, count=1)
        if not found:
            text = _BROFORCE_PATH_LINE_RE.sub(lambda m: f"{m.group(0)}\n{m.group(1)}{lib_path}", text, count=1)
    return text


_GUID_SOURCES = (
    ('*.csproj', re.compile(r'<ProjectGuid>\{([0-9A-Fa-f-]{36})\}</ProjectGuid>')),
    ('*.sln', re.compile(r'SolutionGuid = \{([0-9A-Fa-f-]{36})\}')),
)


def _guid_files(directory: str) -> list[str]:
    files = []
    for path, dirs, names in os.walk(directory):
        files.extend(os.path.join(path, n) for n in names if n.endswith(('.csproj', '.sln', '.cs')))
    return files


def _find_guids(files: list[str]) -> set[str]:
    found = set()
    for pattern, regex in _GUID_SOURCES:
        for filepath in files:
            if fnmatch.fnmatch(os.path.basename(filepath), pattern):
                with open(filepath, encoding='utf-8-sig') as f:
                    found.update(g.lower() for g in regex.findall(f.read()))
    return found


def regenerate_guids(directory: str) -> None:
    files = _guid_files(directory)
    old_guids = _find_guids(files)
    if not old_guids:
        raise TemplateAnchorError(GUIDS_ANCHOR)

    new_for = {old: str(uuid.uuid4()) for old in old_guids}
    guid_re = re.compile('|'.join(re.escape(g) for g in old_guids), re.IGNORECASE)

    def _swap(match: re.Match) -> str:
        new = new_for[match.group(0).lower()]
        return new.upper() if match.group(0).isupper() else new

    for filepath in files:
        with open(filepath, encoding='utf-8', newline='') as f:
            content = f.read()
        swapped = guid_re.sub(_swap, content)
        if swapped != content:
            with open(filepath, 'w', encoding='utf-8', newline='') as f:
                f.write(swapped)


_UMM_REFERENCE_RE = re.compile(r'^([ \t]*)<Reference Include="UnityModManager">[ \t]*\n([ \t]*)', re.MULTILINE)
_ROCKETLIB_REFERENCE_RE = re.compile(r'<Reference\s+Include="RocketLib"')


def missing_anchors(directory: str, anchors: list[str], file_patterns: list[str]) -> list[str]:
    """The anchors no file under directory matching file_patterns holds, as text or as the pattern anchor names."""
    texts = []
    for path, dirs, names in os.walk(directory):
        dirs[:] = [d for d in dirs if d not in IGNORED_COPY_NAMES]
        for name in names:
            if any(fnmatch.fnmatch(name, pattern) for pattern in file_patterns):
                with open(os.path.join(path, name), encoding='utf-8') as f:
                    texts.append((name, f.read()))

    def held(anchor: str) -> bool:
        if anchor == GUIDS_ANCHOR:
            return bool(_find_guids(_guid_files(directory)))
        if anchor == UMM_REFERENCE_ANCHOR:
            return any(name.endswith('.csproj') and _UMM_REFERENCE_RE.search(text) for name, text in texts)
        return any(anchor in text for _, text in texts)

    return [anchor for anchor in anchors if not held(anchor)]


def add_rocketlib_reference(csproj_path: str) -> bool:
    """Insert a RocketLib reference before the csproj's UnityModManager one, at that line's indentation.

    Returns False when the csproj already references RocketLib. Raises TemplateAnchorError when it has no
    UnityModManager reference line.
    """
    with open(csproj_path, 'r', encoding='utf-8') as f:
        content = f.read()
    if _ROCKETLIB_REFERENCE_RE.search(content):
        return False
    match = _UMM_REFERENCE_RE.search(content)
    if not match:
        raise TemplateAnchorError(UMM_REFERENCE_ANCHOR)
    indent, child_indent = match.group(1), match.group(2)
    reference = (
        f'{indent}<Reference Include="RocketLib">\n'
        f'{child_indent}<HintPath>$(RocketLibPath)</HintPath>\n'
        f'{indent}</Reference>\n'
    )
    content = content[:match.start()] + reference + content[match.start():]
    with open(csproj_path, 'w', encoding='utf-8') as f:
        f.write(content)
    return True


IGNORED_COPY_NAMES = {'.vs', '.idea', 'bin', 'obj'}
IGNORED_COPY_SUFFIXES = ('.suo', '.user')
BUILT_FILE_SUFFIXES = ('.dll', '.pdb')


def copyanything(src: str, dst: str) -> None:
    """Copy directory tree, ignoring build output and IDE files."""
    def ignore_patterns(path, names):
        ignored = []
        for name in names:
            if name in IGNORED_COPY_NAMES or name.endswith(IGNORED_COPY_SUFFIXES):
                ignored.append(name)
        return ignored

    try:
        shutil.copytree(src, dst, ignore=ignore_patterns, dirs_exist_ok=True)
        _make_writable(dst)
    except OSError as exc:
        if exc.errno in (errno.ENOTDIR, errno.EINVAL):
            if os.path.isdir(dst):
                dst = os.path.join(dst, os.path.basename(src))
            copy_file(src, dst)
        else:
            raise


def find_replace(directory: str, find: str, replace: str, file_pattern: str) -> None:
    """Find and replace text in files matching pattern."""
    for path, dirs, files in os.walk(os.path.abspath(directory)):
        for filename in fnmatch.filter(files, file_pattern):
            filepath = os.path.join(path, filename)
            with open(filepath, encoding='utf-8') as f:
                s = f.read()
            s = s.replace(find, replace)
            with open(filepath, "w", encoding='utf-8') as f:
                f.write(s)


def copy_template(src: str, dst: str, renames: list[tuple[str, str]]) -> None:
    """Copy src's tree to dst without build output, IDE files or compiled assemblies, applying renames in order to
    each name below dst: a folder named find becomes replace, a file named find.<rest> becomes replace.<rest>."""
    skipped_suffixes = IGNORED_COPY_SUFFIXES + BUILT_FILE_SUFFIXES
    targets = {src: dst}
    for path, dirs, files in os.walk(src):
        target = targets[path]
        os.makedirs(target, exist_ok=True)
        dirs[:] = [d for d in dirs if d not in IGNORED_COPY_NAMES and not d.endswith(skipped_suffixes)]
        for name in dirs:
            new = name
            for find, replace in renames:
                if new == find:
                    new = replace
            targets[os.path.join(path, name)] = os.path.join(target, new)
        for name in files:
            if name in IGNORED_COPY_NAMES or name.endswith(skipped_suffixes):
                continue
            new = name
            for find, replace in renames:
                if fnmatch.fnmatch(new, find + '.*'):
                    new = replace + '.' + new.partition('.')[2]
            copy_file(os.path.join(path, name), os.path.join(target, new))


GLOBAL_PROPS_NAME = 'BroforceGlobal.props'
TARGETS_REL = os.path.join('Scripts', 'BroforceModBuild.targets')
WINDOWS_STEAM_BROFORCE = r'C:\Program Files (x86)\Steam\steamapps\common\Broforce'
# The targets' property: 'true' when LibPath was set before their default, the environment's LIBPATH aside
LIBPATH_USER_SET = '_LibPathUserSet'

# The layouts BroforceModBuild.targets probes under $(BroforcePath)/Mods, in its order; '*' is any one folder
LIBRARY_LAYOUTS = {
    'BroMakerLibPath': ('BroMaker/BroMakerLib.dll', 'BroMaker-BroMaker/*/BroMakerLib.dll'),
    'RocketLibPath': ('RocketLib/RocketLib.dll', 'RocketLib-RocketLib/*/RocketLib.dll'),
}


@dataclass(frozen=True)
class BuildProps:
    """The build properties BroforceModBuild.targets would see from the props files and its defaults.

    properties: every resolved property by name, the targets' defaults and BroforceReposRoot included.
    set_by_props: the names a found props file set to a non-empty value.
    parse_errors: each props file that could not be parsed, with the parser's error.
    skipped: a line per property or PropertyGroup skipped for a Condition the resolver cannot evaluate.
    """
    properties: dict[str, str]
    set_by_props: frozenset[str]
    global_props: Optional[str]
    local_props: Optional[str]
    parse_errors: tuple[tuple[str, str], ...] = ()
    skipped: tuple[str, ...] = ()

    @property
    def props_files(self) -> list[str]:
        return [p for p in (self.global_props, self.local_props) if p]

    def get(self, name: str) -> Optional[str]:
        lower = name.lower()
        return next((v for k, v in self.properties.items() if k.lower() == lower), None)

    def is_set_by_props(self, name: str) -> bool:
        return name.lower() in {n.lower() for n in self.set_by_props}


def _find_above(start_dir: str, rel: str) -> Optional[str]:
    """The path of rel in start_dir or its nearest ancestor holding it, as MSBuild's GetPathOfFileAbove."""
    search_dir = os.path.abspath(start_dir)
    while True:
        path = os.path.join(search_dir, rel)
        if os.path.exists(path):
            return path
        parent = os.path.dirname(search_dir)
        if parent == search_dir:
            return None
        search_dir = parent


def _windows_msbuild() -> bool:
    return is_windows() or is_wsl()


class _Properties:
    """MSBuild's property table: names compare case-insensitively, the environment is the bottom layer."""

    def __init__(self):
        self.values: dict[str, str] = {}
        self.names: dict[str, str] = {}
        self.env = {k.lower(): v for k, v in os.environ.items()}

    def set(self, name: str, value: str) -> None:
        self.names.setdefault(name.lower(), name)
        self.values[name.lower()] = value

    def lookup(self, name: str, this_dir: str) -> str:
        lower = name.lower()
        if lower == 'msbuildthisfiledirectory':
            return this_dir
        if lower in self.values:
            return self.values[lower]
        if lower in self.env:
            return self.env[lower]
        if lower == 'os':
            return 'Windows_NT' if _windows_msbuild() else 'Unix'
        return ''

    def expand(self, text: str, this_dir: str = '') -> str:
        return re.sub(r'\$\(([A-Za-z_][\w.-]*)\)', lambda m: self.lookup(m.group(1), this_dir), text)


class _UnsupportedCondition(Exception):
    pass


_CONDITION_TOKEN = re.compile(r"\s*('[^']*'|==|!=|!|\(|\)|[A-Za-z]+)")


def _evaluate_condition(condition: str, props: _Properties, this_dir: str) -> bool:
    """Evaluate the subset of MSBuild conditions the build files use: quoted ==/!= comparisons, Exists(),
    !, and, or and parentheses. Comparisons ignore case, as MSBuild's do."""
    tokens, pos = [], 0
    condition = condition.strip()
    while pos < len(condition):
        match = _CONDITION_TOKEN.match(condition, pos)
        if not match:
            raise _UnsupportedCondition(condition)
        tokens.append(match.group(1))
        pos = match.end()
    index = 0

    def peek() -> Optional[str]:
        return tokens[index] if index < len(tokens) else None

    def take() -> str:
        nonlocal index
        if index >= len(tokens):
            raise _UnsupportedCondition(condition)
        index += 1
        return tokens[index - 1]

    def string() -> str:
        token = take()
        if not token.startswith("'"):
            raise _UnsupportedCondition(condition)
        return props.expand(token[1:-1], this_dir)

    def term() -> bool:
        token = peek()
        if token == '!':
            take()
            return not term()
        if token == '(':
            take()
            value = disjunction()
            if take() != ')':
                raise _UnsupportedCondition(condition)
            return value
        if token is not None and token.lower() == 'exists':
            take()
            if take() != '(':
                raise _UnsupportedCondition(condition)
            path = string()
            if take() != ')':
                raise _UnsupportedCondition(condition)
            return bool(path) and os.path.exists(local_path(path))
        left = string()
        op = take()
        if op not in ('==', '!='):
            raise _UnsupportedCondition(condition)
        equal = left.lower() == string().lower()
        return equal if op == '==' else not equal

    def conjunction() -> bool:
        value = term()
        while (peek() or '').lower() == 'and':
            take()
            value = term() and value
        return value

    def disjunction() -> bool:
        value = conjunction()
        while (peek() or '').lower() == 'or':
            take()
            value = conjunction() or value
        return value

    result = disjunction()
    if index != len(tokens):
        raise _UnsupportedCondition(condition)
    return result


def _local_name(tag: str) -> str:
    return tag.rsplit('}', 1)[-1]


def _read_props_file(path: str, props: _Properties, set_by_props: set, parse_errors: list, skipped: list) -> None:
    """Apply the properties of path's top-level PropertyGroups, as an MSBuild Import of it would."""
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as e:
        parse_errors.append((path, str(e)))
        return
    this_dir = os.path.dirname(os.path.abspath(path)) + os.sep

    def met(element, what: str) -> bool:
        condition = element.get('Condition')
        if condition is None:
            return True
        try:
            return _evaluate_condition(condition, props, this_dir)
        except _UnsupportedCondition:
            skipped.append(f"{path}: {what} skipped: its Condition {condition!r} is not one bt evaluates")
            return False

    for group in root:
        if not isinstance(group.tag, str) or _local_name(group.tag) != 'PropertyGroup':
            continue
        if not met(group, 'a PropertyGroup'):
            continue
        for element in group:
            if not isinstance(element.tag, str):
                continue
            name = _local_name(element.tag)
            if not met(element, name):
                continue
            props.set(name, props.expand((element.text or '').strip(), this_dir))
            set_by_props.add(name)


def repo_of(start_dir: str) -> str:
    """The repo holding start_dir: the nearest folder with Scripts/BroforceModBuild.targets, else with .git."""
    targets = _find_above(start_dir, TARGETS_REL)
    if targets:
        return os.path.dirname(os.path.dirname(targets))
    git = _find_above(start_dir, '.git')
    return os.path.dirname(git) if git else os.path.abspath(start_dir)


def resolve_build_props(start_dir: str) -> BuildProps:
    """Resolve the build properties for a build under start_dir, as BroforceModBuild.targets does.

    BroforceGlobal.props and LocalBroforcePath.props are each the nearest at or above start_dir, read
    in that order, then the targets' defaults fill BroforcePath, LibPath, BroMakerLibPath and RocketLibPath. A LibPath
    equal to the environment's LIBPATH takes the default, as in the targets, and the libs folder beside the targets'
    Scripts folder, when there is one, replaces any other LibPath.
    """
    global_props = _find_above(start_dir, GLOBAL_PROPS_NAME)
    local_props = _find_above(start_dir, LOCAL_PROPS_NAME)
    if global_props:
        repos_root = os.path.dirname(global_props)
    elif local_props:
        repos_root = os.path.dirname(os.path.dirname(local_props))
    else:
        repos_root = os.path.dirname(repo_of(start_dir))

    props = _Properties()
    props.set('BroforceGlobalProps', global_props or '')
    props.set('LocalBroforceProps', local_props or '')
    props.set('BroforceReposRoot', repos_root)
    set_by_props: set = set()
    parse_errors: list = []
    skipped: list = []
    for path in (global_props, local_props):
        if path:
            _read_props_file(path, props, set_by_props, parse_errors, skipped)

    # A Developer PowerShell for VS sets the environment variable LIBPATH, so the targets treat that value as unset
    env_lib_path = os.environ.get('LIBPATH')
    if env_lib_path and props.lookup('LibPath', '').lower() == env_lib_path.lower():
        props.set('LibPath', '')
    set_names = frozenset(n for n in set_by_props if props.values.get(n.lower()))

    def default(name: str, value) -> None:
        # An environment variable is an MSBuild property too, so it also stops the default
        props.set(name, props.lookup(name, '') or value())

    default('BroforcePath', lambda: WINDOWS_STEAM_BROFORCE if _windows_msbuild()
            else props.expand('$(HOME)/.steam/steam/steamapps/common/Broforce'))
    if props.lookup('LibPath', ''):
        props.set(LIBPATH_USER_SET, 'true')
    targets = _find_above(start_dir, TARGETS_REL)
    own_libs = own_libs_dir(os.path.dirname(os.path.dirname(targets))) if targets else None
    if own_libs:
        props.set('LibPath', own_libs)
    default('LibPath', lambda: os.path.join(repos_root, 'BroforceMods', 'libs'))
    broforce_path = props.lookup('BroforcePath', '')
    mods = os.path.join(broforce_path, 'Mods')
    local_mods = os.path.join(local_path(broforce_path), 'Mods')
    for name, layouts in LIBRARY_LAYOUTS.items():
        patterns = [os.path.join(glob.escape(local_mods), *layout.split('/')) for layout in layouts]
        found = (path for pattern in patterns for path in glob.glob(pattern) if os.path.isfile(path))
        default(name, lambda: next(found, os.path.join(mods, *layouts[0].split('/'))))

    return BuildProps(
        properties={props.names[k]: v for k, v in props.values.items()},
        set_by_props=set_names,
        global_props=global_props,
        local_props=local_props,
        parse_errors=tuple(parse_errors),
        skipped=tuple(skipped),
    )
