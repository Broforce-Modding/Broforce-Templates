"""The pixel-art skill's per-user config file: the locations of Aseprite, the aseprite-mcp server checkout
and the game's data folder.

config.py path                      prints the config file's path
config.py show                      prints the stored locations as JSON
config.py set KEY VALUE [KEY VALUE ...]   stores locations; KEY is aseprite, server or game_data
"""
import json
import os
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath

KEYS = ("aseprite", "server", "game_data")
ENV_OVERRIDE = "BROFORCE_PIXEL_ART_CONFIG"


class ConfigError(ValueError):
    pass


def config_path(platform=None, environ=None):
    platform = sys.platform if platform is None else platform
    environ = os.environ if environ is None else environ
    override = environ.get(ENV_OVERRIDE)
    if override:
        return Path(os.path.expanduser(override))
    if platform == "win32":
        appdata = environ.get("APPDATA") or str(PureWindowsPath(environ.get("USERPROFILE", "~"), "AppData", "Roaming"))
        return Path(str(PureWindowsPath(appdata, "broforce-pixel-art", "config.json")))
    home = environ.get("HOME") or str(Path.home())
    if platform == "darwin":
        return Path(str(PurePosixPath(home, "Library", "Application Support", "broforce-pixel-art", "config.json")))
    return Path(str(PurePosixPath(home, ".config", "broforce-pixel-art", "config.json")))


def load(path=None):
    """The stored locations by key; a missing file is an empty config."""
    path = config_path() if path is None else Path(path)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ConfigError(f"{path}: unreadable ({e})")
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: not a JSON object")
    return {k: data[k] for k in KEYS if isinstance(data.get(k), str) and data[k]}


def save(values, path=None):
    """Merges values into the stored locations and writes the file; returns its path."""
    unknown = sorted(set(values) - set(KEYS))
    if unknown:
        raise ConfigError(f"unknown config key(s): {', '.join(unknown)}; known: {', '.join(KEYS)}")
    path = config_path() if path is None else Path(path)
    merged = load(path)
    merged.update(values)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    return path


def main(argv):
    if any(a in ("-h", "--help") for a in argv):
        print(__doc__.strip())
    elif argv[:1] == ["path"] and len(argv) == 1:
        print(config_path())
    elif argv[:1] == ["show"] and len(argv) == 1:
        print(json.dumps(load(), indent=2))
    elif argv[:1] == ["set"] and len(argv) >= 3 and len(argv) % 2 == 1:
        pairs = dict(zip(argv[1::2], argv[2::2]))
        values = {k: os.path.abspath(os.path.expanduser(v)) for k, v in pairs.items()}
        print(save(values))
    else:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except ConfigError as e:
        print(f"config.py: {e}", file=sys.stderr)
        sys.exit(1)
