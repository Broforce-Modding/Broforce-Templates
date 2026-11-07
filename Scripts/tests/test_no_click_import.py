"""bt imports without click: typer 0.26+ no longer depends on it, so a fresh install has none."""
import os
import subprocess
import sys

from conftest import SRC_DIR

BLOCK_CLICK_AND_IMPORT_ALL = """
import importlib
import pkgutil
import sys

import typer  # noqa: F401  (typer 0.19 imports click itself)

for name in [n for n in sys.modules if n == "click" or n.startswith("click.")]:
    del sys.modules[name]
sys.modules["click"] = None

import broforce_tools

for module in pkgutil.iter_modules(broforce_tools.__path__):
    importlib.import_module("broforce_tools." + module.name)
"""


def test_every_module_imports_with_click_blocked():
    env = dict(os.environ, PYTHONPATH=str(SRC_DIR))
    result = subprocess.run([sys.executable, "-c", BLOCK_CLICK_AND_IMPORT_ALL], env=env,
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
