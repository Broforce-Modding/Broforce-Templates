"""Every script run as a command treats -h and --help as a request for its usage and exits 0."""
import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent
SCRIPTS = sorted(p for p in SCRIPTS_DIR.glob("*.py") if '__name__ == "__main__"' in p.read_text(encoding="utf-8"))


def test_every_command_script_is_covered():
    assert {p.name for p in SCRIPTS} >= {"case.py", "config.py", "extract.py", "inputs.py", "requirements.py",
                                          "judging.py", "prompts.py", "run.py"}


def help_env(tmp_path):
    return dict(os.environ, PYTHONDONTWRITEBYTECODE="1", BROFORCE_PIXEL_ART_CONFIG=str(tmp_path / "none.json"),
                BROFORCE_PIXEL_ART_CACHE=str(tmp_path / "cache"))


@pytest.mark.parametrize("flag", ["-h", "--help"])
@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_help_prints_usage_and_exits_zero(script, flag, tmp_path):
    out = subprocess.run([sys.executable, str(script), flag], capture_output=True, text=True, env=help_env(tmp_path),
                         timeout=60)
    assert out.returncode == 0, out.stderr
    assert out.stderr == ""
    source = script.read_text(encoding="utf-8")
    if "argparse.ArgumentParser" in source:
        assert out.stdout.startswith("usage:")
    else:
        assert out.stdout.strip() == ast.get_docstring(ast.parse(source), clean=False).strip()


NO_PILLOW = "import runpy, sys; sys.modules['PIL'] = None; s = sys.argv[1]; sys.argv = sys.argv[1:]; runpy.run_path(s, run_name='__main__')"


@pytest.mark.parametrize("flag", ["-h", "--help"])
@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_help_needs_no_pillow(script, flag, tmp_path):
    out = subprocess.run([sys.executable, "-c", NO_PILLOW, str(script), flag], capture_output=True, text=True,
                         env=help_env(tmp_path), timeout=60)
    assert out.returncode == 0, out.stderr
    assert out.stderr == ""
    assert out.stdout.strip() != ""


@pytest.mark.parametrize("args", [["set", "aseprite", "--help"], ["--help", "show"]])
def test_config_help_stores_nothing(args, tmp_path, monkeypatch, capsys):
    sys.path.insert(0, str(SCRIPTS_DIR))
    import config

    path = tmp_path / "config.json"
    monkeypatch.setenv("BROFORCE_PIXEL_ART_CONFIG", str(path))
    assert config.main(args) == 0
    assert not path.exists()
    assert capsys.readouterr().out.startswith("The pixel-art skill's per-user config file")
