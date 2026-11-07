"""The json-bro type: a BroMaker bro made of JSON and PNGs, with no code."""
import glob
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from broforce_tools import prompts
from broforce_tools.cli import app
from broforce_tools.project import detect_project_type
from broforce_tools.project_types import PROJECT_TYPES
from conftest import STUB_DEPENDENCY_VERSIONS
from test_synced_files import _load_setup

runner = CliRunner()

SCRIPTS = Path(__file__).parent.parent
TEMPLATE = SCRIPTS.parent / "JSON Bro Template"
PNGS = ["avatar.png", "cutscene.png", "gunSprite.png", "special.png", "sprite.png"]
BROMAKER = f"BroMaker-BroMaker-{STUB_DEPENDENCY_VERSIONS['BroMaker']}"


def create(name: str, *extra: str):
    result = runner.invoke(app, ["create", "-t", "json-bro", "-n", name, "-a", "A", "-o", "TestRepo", "-y", *extra])
    assert result.exit_code == 0, result.output
    return result


def create_with_metadata(repo: Path, name: str = "Cool Bro") -> Path:
    create(name)
    result = runner.invoke(app, ["init-thunderstore", name, "-y", "-d", "d"])
    assert result.exit_code == 0, result.output
    return repo / "Releases" / name


def edit_json(path: Path, **fields) -> None:
    path.write_text(json.dumps(dict(json.loads(path.read_text()), **fields)))


class TestTemplate:
    def test_mod_file_names_the_bro_and_no_assemblies(self):
        mod = json.loads((TEMPLATE / "JSONBroTemplate.mod.json").read_text())
        assert mod["CustomBros"] == ["JSONBroTemplate.json"]
        assert mod["BroMakerVersion"] == "BROMAKER_VERSION"
        assert mod["Author"] == "AUTHOR_NAME"
        assert "Assemblies" not in mod

    def test_bro_file_references_pngs_the_template_holds(self):
        bro = json.loads((TEMPLATE / "JSONBroTemplate.json").read_text())
        referenced = [bro["parameters"][key] for key in ("Sprite", "GunSprite", "SpecialIcons", "Avatar")]
        referenced.append(bro["cutscene"]["spritePath"])
        assert sorted(referenced) == PNGS
        assert sorted(PROJECT_TYPES["json-bro"]["placeholder_files"]) == PNGS
        for png in PNGS:
            assert (TEMPLATE / png).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", png


class TestCreate:
    def test_files_are_renamed_and_filled_in(self, bt_env):
        result = create("Cool Bro")
        project = bt_env / "Cool Bro"
        assert sorted(p.name for p in project.iterdir()) == sorted(["CoolBro.json", "CoolBro.mod.json", *PNGS])
        mod = json.loads((project / "CoolBro.mod.json").read_text())
        assert mod == {"Version": "1.0.0", "BroMakerVersion": STUB_DEPENDENCY_VERSIONS["BroMaker"], "Name": "Cool Bro",
                       "Author": "A", "CustomBros": ["CoolBro.json"]}
        bro = json.loads((project / "CoolBro.json").read_text())
        assert bro["name"] == "Cool Bro"
        assert bro["cutscene"]["heading"] == "Cool Bro"
        assert not (bt_env / "Scripts").exists()
        assert "Edit CoolBro.json" in result.output
        assert "bt install BroMaker-BroMaker" in result.output
        assert "Build it" not in result.output and ".fa.json" not in result.output

    def test_interactive_menu_picks_json_bro(self, bt_env, monkeypatch):
        class Answer:
            def __init__(self, value):
                self.value = value

            def ask(self):
                return self.value

        menus = {}

        def select(message, choices, **kwargs):
            menus[message] = choices
            return Answer(next(c.value for c in choices if c.title == "JSON Bro"))

        monkeypatch.setattr(prompts, "has_terminal", lambda: True)
        monkeypatch.setattr("questionary.select", select)
        monkeypatch.setattr("questionary.confirm", lambda message, default=True: Answer(False))
        result = runner.invoke(app, ["create", "-n", "Menu Bro", "-a", "A", "-o", "TestRepo"])
        assert result.exit_code == 0, result.output
        choices = menus["What would you like to create?"]
        assert [c.value for c in choices] == list(PROJECT_TYPES)
        assert len({c.shortcut_key for c in choices}) == len(choices)
        assert (bt_env / "Menu Bro" / "MenuBro.mod.json").is_file()
        assert detect_project_type(str(bt_env / "Menu Bro")) == "json-bro"


class TestDetect:
    def test_mod_json_with_no_csproj_is_json_bro(self, tmp_path):
        (tmp_path / "Flat").mkdir()
        (tmp_path / "Flat" / "Flat.mod.json").write_text("{}")
        (tmp_path / "Flat" / "Flat.json").write_text("{}")
        assert detect_project_type(str(tmp_path / "Flat")) == "json-bro"

    def test_dll_bro_with_its_csproj_in_the_inner_folder_is_bro(self, tmp_path):
        inner = tmp_path / "DllBro" / "DllBro"
        (inner / "_ModContent").mkdir(parents=True)
        (inner / "_ModContent" / "DllBro.mod.json").write_text("{}")
        (inner / "DllBro.csproj").write_text("<Project/>")
        assert detect_project_type(str(tmp_path / "DllBro")) == "bro"

    def test_mod_with_a_wardrobe_file_and_a_csproj_is_mod(self, tmp_path):
        project = tmp_path / "Trained"
        (project / "_ModContent").mkdir(parents=True)
        (project / "_ModContent" / "Info.json").write_text("{}")
        (project / "_ModContent" / "Trained.fa.json").write_text("{}")
        (project / "Trained.csproj").write_text("<Project/>")
        assert detect_project_type(str(project)) == "mod"

    def test_created_projects_are_told_apart(self, bt_env):
        create("Json One")
        result = runner.invoke(app, ["create", "-t", "bro", "-n", "Dll One", "-a", "A", "-o", "TestRepo", "-y"])
        assert result.exit_code == 0, result.output
        assert detect_project_type(str(bt_env / "Json One")) == "json-bro"
        assert detect_project_type(str(bt_env / "Dll One")) == "bro"


class TestPackage:
    def test_zip_holds_the_folder_under_bromaker_storage_and_depends_on_bromaker(self, bt_env):
        releases = create_with_metadata(bt_env)
        result = runner.invoke(app, ["package", "Cool Bro", "-y"])
        assert result.exit_code == 0, result.output
        zip_path = releases / "Tester-Cool_Bro-1.0.0.zip"
        with zipfile.ZipFile(zip_path) as z:
            names = set(z.namelist())
            manifest = json.loads(z.read("manifest.json"))
            mod = json.loads(z.read("UMM/BroMaker_Storage/Cool Bro/CoolBro.mod.json"))
        folder = "UMM/BroMaker_Storage/Cool Bro/"
        assert {n for n in names if n.startswith("UMM/")} == {
            folder + f for f in ["CoolBro.json", "CoolBro.mod.json", *PNGS]}
        assert BROMAKER in manifest["dependencies"]
        assert mod["CustomBros"] == ["CoolBro.json"]

    def test_placeholder_png_warns(self, bt_env):
        create_with_metadata(bt_env)
        (bt_env / "Cool Bro" / "avatar.png").write_bytes((TEMPLATE / "avatar.png").read_bytes() + b"mine")
        result = runner.invoke(app, ["package", "Cool Bro", "-y"])
        assert result.exit_code == 0, result.output
        assert "Warning: sprite.png is still the JSON Bro Template's placeholder sprite.png" in result.output
        assert "avatar.png is still" not in result.output

    def test_declared_version_above_the_dependency_is_refused(self, bt_env):
        releases = create_with_metadata(bt_env)
        edit_json(bt_env / "Cool Bro" / "CoolBro.mod.json", BroMakerVersion="9.0.0")
        result = runner.invoke(app, ["package", "Cool Bro", "-y"])
        assert result.exit_code == 1
        assert f"CoolBro.mod.json declares BroMakerVersion 9.0.0, above the BroMaker " \
               f"{STUB_DEPENDENCY_VERSIONS['BroMaker']} manifest.json depends on" in result.output
        assert not list(releases.glob("*.zip"))

    def test_declared_version_raises_the_bromaker_dependency(self, bt_env):
        releases = create_with_metadata(bt_env)
        edit_json(bt_env / "Cool Bro" / "CoolBro.mod.json", BroMakerVersion="2.0.0")
        edit_json(releases / "manifest.json", dependencies=["UMM-UMM-1.0.0", "BroMaker-BroMaker-1.0.0"])
        result = runner.invoke(app, ["package", "Cool Bro", "-y", "--no-update-deps"])
        assert result.exit_code == 0, result.output
        assert json.loads((releases / "manifest.json").read_text())["dependencies"] == [
            "UMM-UMM-1.0.0", "BroMaker-BroMaker-2.0.0"]


def _install_as_the_wheel_would(tmp_path: Path, monkeypatch) -> Path:
    """Bundle the templates through setup.py's build_py and lay the package out as its wheel's package data."""
    tomllib = pytest.importorskip("tomllib")
    stage = tmp_path / "stage"
    shutil.copytree(SCRIPTS / "src", stage / "src", ignore=shutil.ignore_patterns("__pycache__", "templates"))
    _, build_py = _load_setup(monkeypatch)
    monkeypatch.chdir(stage)
    build_py.__new__(build_py)._copy_templates()

    package = stage / "src" / "broforce_tools"
    site = tmp_path / "install" / "lib" / "site"
    patterns = ["*.py"] + tomllib.loads((SCRIPTS / "pyproject.toml").read_text())["tool"]["setuptools"][
        "package-data"]["broforce_tools"]
    for pattern in patterns:
        for path in glob.glob(str(package / pattern), recursive=True):
            if os.path.isfile(path):
                target = site / "broforce_tools" / os.path.relpath(path, package)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
    return site


def test_bt_installed_from_the_bundle_creates_a_json_bro(bt_env, tmp_path, monkeypatch):
    site = _install_as_the_wheel_would(tmp_path, monkeypatch)
    env = {k: v for k, v in os.environ.items() if k != "BROFORCE_TEMPLATES_DIR"}
    env.update(PYTHONPATH=str(site), COLUMNS="80")
    result = subprocess.run(
        [sys.executable, "-m", "broforce_tools", "create", "-t", "json-bro", "-n", "Wheel Bro", "-a", "A",
         "-o", "TestRepo", "-y"],
        cwd=str(bt_env), env=env, stdin=subprocess.PIPE, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (site / "broforce_tools" / "templates" / "JSON Bro Template" / "JSONBroTemplate.json").is_file()
    assert sorted(p.name for p in (bt_env / "Wheel Bro").iterdir()) == sorted(
        ["WheelBro.json", "WheelBro.mod.json", *PNGS])
