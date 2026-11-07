"""ANSI color codes for terminal output.

Color scheme:
  GREEN - Actions taken (files created/modified)
  CYAN - Key information (version, package name, selected project)
  BLUE - Status info (already correct, no change needed)
  WARNING (yellow) - Warnings and prompts
  FAIL (red) - Errors
"""
import locale
import os
import sys

_windows_console_initialized = False


def _supports_unicode() -> bool:
    """Check if the terminal likely supports unicode characters."""
    try:
        encoding = (getattr(sys.stdout, 'encoding', None)
                    or locale.getpreferredencoding(False))
        return encoding.lower().replace('-', '') == 'utf8'
    except Exception:
        return False


_CODES = {
    'HEADER': '\033[95m',
    'BLUE': '\033[94m',
    'CYAN': '\033[96m',
    'GREEN': '\033[92m',
    'WARNING': '\033[93m',
    'FAIL': '\033[91m',
    'ENDC': '\033[0m',
    'BOLD': '\033[1m',
    'UNDERLINE': '\033[4m',
}


class Colors:
    """ANSI color codes, empty strings when stdout is not a terminal or NO_COLOR is set."""
    HEADER = BLUE = CYAN = GREEN = WARNING = FAIL = ENDC = BOLD = UNDERLINE = ''


def colors_enabled() -> bool:
    if os.environ.get('NO_COLOR'):
        return False
    try:
        return sys.stdout.isatty()
    except (AttributeError, ValueError):
        return False


def init_colors() -> None:
    """Set Colors for the current stdout, and enable ANSI support on a Windows console."""
    global _windows_console_initialized
    enabled = colors_enabled()
    for name, code in _CODES.items():
        setattr(Colors, name, code if enabled else '')

    if enabled and sys.platform == 'win32' and not _windows_console_initialized:
        _windows_console_initialized = True
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            kernel32.SetConsoleMode(kernel32.GetStdHandle(-11), 7)
        except Exception:
            pass


init_colors()

_unicode = _supports_unicode()

CHECK = "✓" if _unicode else "[OK]"
WARNING_ICON = "⚠️ " if _unicode else "[!] "
CROSS = "✗" if _unicode else "[X]"
ARROW = "→" if _unicode else "->"
