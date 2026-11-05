"""Template file operations and props file parsing."""
import errno
import fnmatch
import os
import re
import shutil
import stat
import subprocess
import uuid
import xml.etree.ElementTree as ET
from typing import Optional

from .colors import Colors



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

DEFAULT_GITIGNORE = f"{LOCAL_PROPS_NAME}\nbin/\nobj/\n**/_ModContent/*.dll\n"


def write_default_gitignore(repo_path: str) -> bool:
    path = os.path.join(repo_path, '.gitignore')
    if os.path.exists(path):
        return False
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(DEFAULT_GITIGNORE)
    return True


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
    path = os.path.join(repo_path, '.gitignore')
    existing = b''
    if os.path.exists(path):
        with open(path, 'rb') as f:
            existing = f.read()
    separator = b'\n' if existing and not existing.endswith(b'\n') else b''
    with open(path, 'ab') as f:
        f.write(separator + LOCAL_PROPS_NAME.encode() + b'\n')
    return True


_GUID_SOURCES = (
    ('*.csproj', re.compile(r'<ProjectGuid>\{([0-9A-Fa-f-]{36})\}</ProjectGuid>')),
    ('*.sln', re.compile(r'SolutionGuid = \{([0-9A-Fa-f-]{36})\}')),
)


def regenerate_guids(directory: str) -> None:
    files = []
    for path, dirs, names in os.walk(directory):
        files.extend(os.path.join(path, n) for n in names if n.endswith(('.csproj', '.sln', '.cs')))

    old_guids = set()
    for pattern, regex in _GUID_SOURCES:
        for filepath in files:
            if fnmatch.fnmatch(os.path.basename(filepath), pattern):
                with open(filepath, encoding='utf-8-sig') as f:
                    old_guids.update(g.lower() for g in regex.findall(f.read()))
    if not old_guids:
        return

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


IGNORED_COPY_NAMES = {'.vs', '.idea', 'bin', 'obj'}
IGNORED_COPY_SUFFIXES = ('.suo', '.user')
BUILT_FILE_SUFFIXES = ('.dll', '.pdb')


def copyanything(src: str, dst: str, exclude_built: bool = False) -> None:
    """Copy directory tree, ignoring build output and IDE files, and with exclude_built compiled assemblies."""
    suffixes = IGNORED_COPY_SUFFIXES + (BUILT_FILE_SUFFIXES if exclude_built else ())

    def ignore_patterns(path, names):
        ignored = []
        for name in names:
            if name in IGNORED_COPY_NAMES or name.endswith(suffixes):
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


def rename_files(directory: str, find: str, replace: str) -> None:
    """Rename files and directories matching pattern."""
    for path, dirs, files in os.walk(os.path.abspath(directory)):
        for filename in fnmatch.filter(files, find + '.*'):
            filepath = os.path.join(path, filename)
            os.rename(filepath, os.path.join(path, replace) + '.' + filename.partition('.')[2])
        for dir in dirs:
            filepath = os.path.join(path, dir)
            if dir == find:
                os.rename(filepath, os.path.join(path, replace))
                rename_files(os.path.join(path, replace), find, replace)
            else:
                rename_files(filepath, find, replace)


def find_props_file(start_dir: str, filename: str) -> Optional[str]:
    """Search for a props file in current dir and parents."""
    search_dir = os.path.abspath(start_dir)
    while True:
        props_path = os.path.join(search_dir, filename)
        if os.path.exists(props_path):
            return props_path
        parent = os.path.dirname(search_dir)
        if parent == search_dir:
            return None
        search_dir = parent


def parse_props_file(props_file: str, property_name: str) -> Optional[str]:
    """Extract a property value from props file."""
    try:
        tree = ET.parse(props_file)
        root = tree.getroot()

        ns = {'msbuild': 'http://schemas.microsoft.com/developer/msbuild/2003'}

        for prop_group in root.findall('.//msbuild:PropertyGroup', ns):
            prop = prop_group.find(f'.//msbuild:{property_name}', ns)
            if prop is not None and prop.text:
                return prop.text.strip()

        for prop_group in root.findall('.//PropertyGroup'):
            prop = prop_group.find(f'.//{property_name}')
            if prop is not None and prop.text:
                return prop.text.strip()

        return None
    except Exception as e:
        print(f"{Colors.WARNING}Warning: Could not parse {props_file}: {e}{Colors.ENDC}")
        return None
