"""bt's build-system seeding and the setup.py bundle both take the synced files from sync.SYNCED_FILES."""
import importlib.util
import subprocess
import sys
from pathlib import Path

from broforce_tools import cli, sync, templates

SCRIPTS = Path(__file__).parent.parent
REPO_ROOT = SCRIPTS.parent

EXTRA = sync.SyncedFile('Scripts/Extra.props', 'Extra.props')


def test_seeding_copies_every_synced_file_to_its_consumer_path(tmp_path, monkeypatch, isolated_home):
    monkeypatch.setattr(sync, 'SYNCED_FILES', sync.SYNCED_FILES + (EXTRA,))
    template_dir = tmp_path / 'templates'
    for f in sync.SYNCED_FILES:
        (template_dir / f.templates).parent.mkdir(parents=True, exist_ok=True)
        (template_dir / f.templates).write_text(f"source of {f.templates}")
    repo = tmp_path / 'repos' / 'NewRepo'
    repo.mkdir(parents=True)

    cli._seed_build_system(str(repo), 'NewRepo', str(template_dir), str(tmp_path / 'repos'))

    for f in sync.SYNCED_FILES:
        assert (repo / f.consumer).read_text() == f"source of {f.templates}", f.consumer


_STUB_SETUPTOOLS = '''
import sys, types
setuptools = types.ModuleType('setuptools')
setuptools.setup = lambda **kwargs: setuptools.__dict__.update(captured=kwargs)
command = types.ModuleType('setuptools.command')
build_py_module = types.ModuleType('setuptools.command.build_py')
class build_py:
    def run(self):
        pass
build_py_module.build_py = build_py
STUBS = {'setuptools': setuptools, 'setuptools.command': command, 'setuptools.command.build_py': build_py_module}
'''


def _load_setup(monkeypatch):
    namespace = {}
    exec(_STUB_SETUPTOOLS, namespace)
    for name, stub in namespace['STUBS'].items():
        monkeypatch.setitem(sys.modules, name, stub)
    spec = importlib.util.spec_from_file_location('bt_setup', SCRIPTS / 'setup.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    build_py = sys.modules['setuptools'].captured['cmdclass']['build_py']
    return module, build_py


def test_the_bundle_holds_every_synced_file_at_its_templates_path(tmp_path, monkeypatch):
    setup_module, build_py = _load_setup(monkeypatch)
    extra = setup_module.sync.SyncedFile('Scripts/pyproject.toml', 'pyproject.toml')
    monkeypatch.setattr(setup_module.sync, 'SYNCED_FILES', setup_module.sync.SYNCED_FILES + (extra,))
    monkeypatch.chdir(tmp_path)

    build_py.__new__(build_py)._copy_templates()

    bundle = tmp_path / 'src' / 'broforce_tools' / 'templates'
    for f in sync.SYNCED_FILES + (extra,):
        assert (bundle / f.templates).read_bytes() == (REPO_ROOT / f.templates).read_bytes(), f.templates


def test_the_package_ships_the_gpl_text():
    pyproject = (SCRIPTS / 'pyproject.toml').read_text(encoding='utf-8')
    assert '"gpl-3.0.txt"' in pyproject
    assert Path(templates.LICENSE_TEXT).is_file()


def test_the_root_license_starts_with_the_gpl_text():
    assert (REPO_ROOT / 'LICENSE').read_bytes().startswith(Path(templates.LICENSE_TEXT).read_bytes())


def test_setup_py_loads_the_file_list_without_importing_the_package():
    code = _STUB_SETUPTOOLS + f'''
import runpy
sys.modules.update(STUBS)
module = runpy.run_path({str(SCRIPTS / 'setup.py')!r})
print(len(module['sync'].SYNCED_FILES), 'broforce_tools' in sys.modules, 'typer' in sys.modules)
'''
    result = subprocess.run([sys.executable, '-I', '-c', code], cwd=str(SCRIPTS), capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == [str(len(sync.SYNCED_FILES)), 'False', 'False']
