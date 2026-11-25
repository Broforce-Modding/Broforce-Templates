"""Read and follow Unity Mod Manager's Log.txt."""
import errno
import os
import re
import time
from pathlib import Path
from typing import Callable, Optional

from . import r2modman
from .paths import is_windows, is_wsl
from .project import local_path
from .templates import resolve_build_props

POLL_SECONDS = 0.25
STEAM_APP_ID = '274190'
PLAYER_LOG_DIR = ('Free Lives', 'Broforce')
# Unity Mod Manager's own installer puts it in the game's Managed folder, and it writes Log.txt beside its DLL
GAME_FOLDER_UMM_DIRS = (('Broforce_beta_Data', 'Managed', 'UnityModManager'),
                        ('Broforce_Data', 'Managed', 'UnityModManager'))
poll_wait = time.sleep


def log_path(start_dir: str, profile: Optional[str]) -> Path:
    """UMM's Log.txt: when a props file sets BroforcePath and no profile is named, the one beside a game folder's
    <Data>/Managed/UnityModManager/UnityModManager.dll, else <BroforcePath>/Core/Log.txt; otherwise
    UMM/Core/Log.txt of the profile install's rule picks.

    Raises r2modman.InstallError when the profile cannot be picked.
    """
    props = resolve_build_props(start_dir)
    if profile is None and props.is_set_by_props('BroforcePath'):
        root = Path(local_path(props.get('BroforcePath')))
        for parts in GAME_FOLDER_UMM_DIRS:
            folder = root.joinpath(*parts)
            if (folder / 'UnityModManager.dll').is_file():
                return folder / 'Log.txt'
        return root / 'Core' / 'Log.txt'
    return r2modman.select_profile(start_dir, profile).path / 'UMM' / 'Core' / 'Log.txt'


def player_log_paths() -> list[tuple[str, Path]]:
    """(label, path) of each place Unity's player log for Broforce is written: under WSL the Windows game's,
    when Windows' %USERPROFILE% can be read."""
    if is_windows():
        windows_home = os.environ.get('USERPROFILE') or str(Path.home())
    else:
        windows_home = r2modman.wsl_windows_env('USERPROFILE') if is_wsl() else None
    if windows_home:
        return [('Unity player log',
                 Path(windows_home).joinpath('AppData', 'LocalLow', *PLAYER_LOG_DIR, 'output_log.txt'))]
    home = Path.home()
    proton_user = home.joinpath('.steam', 'steam', 'steamapps', 'compatdata', STEAM_APP_ID, 'pfx', 'drive_c',
                                'users', 'steamuser')
    return [
        ('Unity player log (native)', home.joinpath('.config', 'unity3d', *PLAYER_LOG_DIR, 'Player.log')),
        ('Unity player log (Proton)', proton_user.joinpath('AppData', 'LocalLow', *PLAYER_LOG_DIR, 'output_log.txt')),
    ]


def _open_shared_windows(path: Path):
    """A binary read handle that lets UMM delete or rewrite the file while it is open."""
    import ctypes
    import msvcrt
    from ctypes import wintypes

    generic_read = 0x80000000
    share_all = 0x1 | 0x2 | 0x4  # FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE
    open_existing = 3
    file_attribute_normal = 0x80
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                     wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.CreateFileW(str(path), generic_read, share_all, None, open_existing, file_attribute_normal, None)
    if handle is None or handle == wintypes.HANDLE(-1).value:
        error = ctypes.get_last_error()
        # OSError maps the Windows error code to its subclass, FileNotFoundError included
        raise OSError(None, ctypes.FormatError(error), str(path), error)
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        kernel32.CloseHandle(handle)
        raise
    return os.fdopen(fd, 'rb')


def open_shared(path: Path):
    if is_windows():
        return _open_shared_windows(path)
    return open(path, 'rb')


# Under WSL a handle to a file Windows deleted, or deleted and recreated, fails its fstat or read with these
_REPLACED_ERRNOS = frozenset(getattr(errno, name) for name in ('ENOENT', 'ENODATA', 'ESTALE') if hasattr(errno, name))


def _decode(line: bytes) -> str:
    return line.decode('utf-8', errors='replace').rstrip('\r')


UMM_PREFIX = re.compile(r'^\[[^\]]+\] ')


class ModFilter:
    """Keep the lines UMM's ModLogger for mod Id writes: those prefixed '[<Id>] ', and the unprefixed
    continuation lines of a multi-line entry whose prefixed line was the mod's. No Id keeps every line."""

    def __init__(self, mod: Optional[str]):
        self.prefix = None if mod is None else f"[{mod}] "
        self.owned = False

    def reset(self) -> None:
        self.owned = False

    def __call__(self, lines: list[str]) -> list[str]:
        if self.prefix is None:
            return lines
        kept = []
        for line in lines:
            if line.startswith(self.prefix):
                self.owned = True
            elif UMM_PREFIX.match(line):
                self.owned = False
            if self.owned:
                kept.append(line)
        return kept


def last_lines(lines: list[str], tail: Optional[int]) -> list[str]:
    if tail is None:
        return lines
    return lines[-tail:] if tail else []


def read_lines(path: Path) -> list[str]:
    with open_shared(path) as handle:
        data = handle.read()
    return [_decode(line) for line in data.splitlines()]


def follow(path: Path, write: Callable[[list[str]], None], tail: Optional[int] = None,
           select: Optional[ModFilter] = None) -> None:
    """Write the file's lines as they are appended, following it by name until interrupted.

    A file whose st_ino changed, or that shrank, is read from its start; an absent one, or one whose fstat or read
    fails because it was replaced, is waited for.
    No handle is held between polls. tail limits the lines the first poll finds to the last tail of them.
    """
    select = select or ModFilter(None)
    offset, ident, pending = 0, None, b''
    first = True

    def flush_pending() -> None:
        nonlocal pending
        if pending:
            write(select([_decode(pending)]))
            pending = b''

    while True:
        data = None
        try:
            handle = open_shared(path)
        # Windows refuses a file deleted while another handle is open, and WSL one a Windows handle doesn't share reads of
        except ((FileNotFoundError, PermissionError) if is_windows() or is_wsl() else (FileNotFoundError,)):
            pass
        else:
            try:
                with handle:
                    stat = os.fstat(handle.fileno())
                    if stat.st_ino != ident or stat.st_size < offset:
                        flush_pending()
                        select.reset()
                        offset = 0
                    ident = stat.st_ino
                    handle.seek(offset)
                    data = handle.read()
            except OSError as e:
                if e.errno not in _REPLACED_ERRNOS:
                    raise
        if data is None:
            flush_pending()
            select.reset()
            offset, ident = 0, None
        else:
            offset += len(data)
            *complete, pending = (pending + data).split(b'\n')
            lines = select([_decode(line) for line in complete])
            if first:
                lines = last_lines(lines, tail)
            write(lines)
        first = False
        poll_wait(POLL_SECONDS)
