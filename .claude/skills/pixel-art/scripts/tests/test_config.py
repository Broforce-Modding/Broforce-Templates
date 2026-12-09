"""The pixel-art skill's per-user config file."""
import json
import os
import sys
from pathlib import PureWindowsPath

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402


def test_linux_path():
    assert str(config.config_path("linux", {"HOME": "/home/u"})) == "/home/u/.config/broforce-pixel-art/config.json"


def test_macos_path():
    path = config.config_path("darwin", {"HOME": "/Users/u"})
    assert str(path) == "/Users/u/Library/Application Support/broforce-pixel-art/config.json"


def test_windows_path():
    path = config.config_path("win32", {"APPDATA": "C:\\Users\\u\\AppData\\Roaming"})
    assert PureWindowsPath(str(path)) == PureWindowsPath("C:/Users/u/AppData/Roaming/broforce-pixel-art/config.json")


@pytest.mark.parametrize("platform", ["linux", "darwin", "win32"])
def test_override_wins_on_every_os(platform, tmp_path):
    override = tmp_path / "scratch.json"
    environ = {"BROFORCE_PIXEL_ART_CONFIG": str(override), "HOME": "/home/u", "APPDATA": "C:\\x"}
    assert config.config_path(platform, environ) == override


def test_missing_file_is_empty(tmp_path):
    assert config.load(tmp_path / "none.json") == {}


def test_save_merges_and_load_reads_back(tmp_path):
    path = tmp_path / "sub" / "config.json"
    config.save({"aseprite": "/opt/aseprite"}, path)
    config.save({"server": "/src/aseprite-mcp", "game_data": "/games/Broforce_Data"}, path)
    assert config.load(path) == {"aseprite": "/opt/aseprite", "server": "/src/aseprite-mcp",
                                 "game_data": "/games/Broforce_Data"}


def test_save_rejects_unknown_key(tmp_path):
    with pytest.raises(config.ConfigError):
        config.save({"aseprit": "/x"}, tmp_path / "c.json")
    assert not (tmp_path / "c.json").exists()


def test_load_ignores_unknown_and_empty_keys(tmp_path):
    path = tmp_path / "c.json"
    path.write_text(json.dumps({"aseprite": "", "server": "/s", "other": "/o"}))
    assert config.load(path) == {"server": "/s"}


def test_unreadable_file_raises(tmp_path):
    path = tmp_path / "c.json"
    path.write_text("{not json")
    with pytest.raises(config.ConfigError):
        config.load(path)


def test_default_load_and_save_follow_the_override(tmp_path, monkeypatch):
    path = tmp_path / "c.json"
    monkeypatch.setenv("BROFORCE_PIXEL_ART_CONFIG", str(path))
    assert config.save({"game_data": "/g"}) == path
    assert config.load() == {"game_data": "/g"}


def test_cli_set_stores_absolute_paths(tmp_path, monkeypatch, capsys):
    path = tmp_path / "c.json"
    monkeypatch.setenv("BROFORCE_PIXEL_ART_CONFIG", str(path))
    monkeypatch.chdir(tmp_path)
    assert config.main(["set", "server", "aseprite-mcp"]) == 0
    assert config.load() == {"server": str(tmp_path / "aseprite-mcp")}
    assert config.main(["path"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == str(path)


def test_cli_usage_error():
    assert config.main(["set", "server"]) == 2
