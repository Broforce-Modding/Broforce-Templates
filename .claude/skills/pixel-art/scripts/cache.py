"""The per-user cache that extraction writes and staging reads: base-game art from the person's
own install, never committed or shipped.
"""
import json
import os
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath

ENV_OVERRIDE = "BROFORCE_PIXEL_ART_CACHE"
INDEX = "index.json"


class CacheError(ValueError):
    pass


def cache_dir(platform=None, environ=None):
    platform = sys.platform if platform is None else platform
    environ = os.environ if environ is None else environ
    override = environ.get(ENV_OVERRIDE)
    if override:
        return Path(os.path.expanduser(override))
    if platform == "win32":
        local = environ.get("LOCALAPPDATA") or str(PureWindowsPath(environ.get("USERPROFILE", "~"), "AppData", "Local"))
        return Path(str(PureWindowsPath(local, "broforce-pixel-art")))
    home = environ.get("HOME") or str(Path.home())
    if platform == "darwin":
        return Path(str(PurePosixPath(home, "Library", "Caches", "broforce-pixel-art")))
    return Path(str(PurePosixPath(home, ".cache", "broforce-pixel-art")))


def load_index(root=None):
    """The extraction index; its image paths are relative to the cache root."""
    root = cache_dir() if root is None else Path(root)
    path = root / INDEX
    if not path.is_file():
        raise CacheError(f"{path}: no extraction index; run extract.py first")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise CacheError(f"{path}: unreadable ({e})")


def write_index(index, root):
    path = Path(root) / INDEX
    path.write_text(json.dumps(index, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return path
