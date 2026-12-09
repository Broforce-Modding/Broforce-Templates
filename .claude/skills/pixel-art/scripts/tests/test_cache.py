"""The per-user cache's location."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cache  # noqa: E402


def test_cache_dir_per_os_and_override():
    assert str(cache.cache_dir("linux", {"HOME": "/home/u"})) == "/home/u/.cache/broforce-pixel-art"
    assert str(cache.cache_dir("darwin", {"HOME": "/Users/u"})) == "/Users/u/Library/Caches/broforce-pixel-art"
    assert "broforce-pixel-art" in str(cache.cache_dir("win32", {"LOCALAPPDATA": "C:\\Users\\u\\AppData\\Local"}))
    assert str(cache.cache_dir("linux", {"HOME": "/home/u", "BROFORCE_PIXEL_ART_CACHE": "/tmp/c"})) == "/tmp/c"
