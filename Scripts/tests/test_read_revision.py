"""The Revision: comments the sync compares."""
from pathlib import Path

import pytest

from broforce_tools.sync import SYNCED_FILES, read_revision

REPO_ROOT = Path(__file__).parent.parent.parent


@pytest.mark.parametrize('content, revision', [
    ('<Project>\n</Project>\n', 0),
    ('<?xml version="1.0" encoding="utf-8"?>\n<!-- Revision: 7 -->\n<Project />\n', 7),
    ('# Makefile.common\n# Revision: 12\n', 12),
    ('  <!--Revision:3-->\n# Revision: 4\n', 3),
])
def test_read_revision(tmp_path, content, revision):
    path = tmp_path / 'file'
    path.write_text(content)
    assert read_revision(path) == revision


def test_read_revision_skips_a_byte_order_mark(tmp_path):
    path = tmp_path / 'file'
    path.write_bytes(b'\xef\xbb\xbf<!-- Revision: 5 -->\n<Project />\n')
    assert read_revision(path) == 5


def test_every_synced_file_carries_a_revision():
    for f in SYNCED_FILES:
        assert read_revision(REPO_ROOT / f.templates) >= 1, f.templates
