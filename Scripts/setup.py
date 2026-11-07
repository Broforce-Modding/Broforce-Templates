"""Custom build that bundles templates from the repo root into the package.

When installed via pipx, templates are included as package data so the tool
works without needing access to the full Broforce-Templates repository.
"""
import importlib.util
import shutil
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py

REPO_ROOT = Path(__file__).parent.parent

TEMPLATE_DIRS = [
    'Bro Template',
    'Mod Template',
    'Wardrobe Template',
    'JSON Bro Template',
    'ThunderstorePackage',
]


def _load_sync():
    # Loaded by path so the package's __init__ (typer, questionary) never runs at build time
    spec = importlib.util.spec_from_file_location(
        'broforce_tools_sync', Path(__file__).parent / 'src' / 'broforce_tools' / 'sync.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sync = _load_sync()

TEMPLATE_IGNORE = shutil.ignore_patterns('bin', 'obj', '.vs', '.idea', '*.dll', '*.pdb', '*.suo', '*.user')


class BuildPyWithTemplates(build_py):
    """Custom build_py that copies templates into the package before building."""

    def run(self):
        self._copy_templates()
        super().run()

    def _copy_templates(self):
        dest_base = Path('src/broforce_tools/templates')
        if not REPO_ROOT.is_dir():
            return

        for template_dir in TEMPLATE_DIRS:
            src = REPO_ROOT / template_dir
            dst = dest_base / template_dir
            if src.is_dir():
                if dst.exists():
                    shutil.rmtree(dst)
                shutil.copytree(str(src), str(dst), ignore=TEMPLATE_IGNORE)

        for synced in sync.SYNCED_FILES:
            src = REPO_ROOT / synced.templates
            dst = dest_base / synced.templates
            if src.is_file():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(str(src), str(dst))


setup(
    cmdclass={'build_py': BuildPyWithTemplates},
)
