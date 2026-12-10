"""bt doctor: read-only checks of the current repo, each warning or failure printing its fix."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from broforce_tools import cli
from broforce_tools.colors import ARROW
from broforce_tools.project import repo_name_of
from broforce_tools.sync import SYNCED_FILES, read_revision
from conftest import WINDOWS, shell_quoted, templates_checkout

TARGETS = "Scripts/BroforceModBuild.targets"
BUNDLE_REVISION = 5
MSBUILD_VSWHERE_FIND = r"MSBuild\**\Bin\MSBuild.exe"
VSWHERE_QUERY = ["-latest", "-products", "*", "-requires", "Microsoft.Component.MSBuild", "-find", MSBUILD_VSWHERE_FIND]
NO_MONO_ON_WINDOWS = pytest.mark.skipif(WINDOWS, reason="doctor's mono check runs only outside Windows")
NO_MSBUILD_VARIABLE_ON_WINDOWS = pytest.mark.skipif(WINDOWS, reason="doctor reads MSBUILD only outside Windows")
NO_WSL_ON_WINDOWS = pytest.mark.skipif(WINDOWS, reason="WSL runs Linux Python")


def revision_text(revision, body="source"):
    header = f"# Revision: {revision}\n" if revision is not None else ""
    return f"{header}{body}\n"


def stand_in(path: Path, script: str, batch: str = "exit /b 0") -> Path:
    """A command at path running script under /bin/sh, or on Windows path.cmd running batch; returns the path a
    PATH lookup finds."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if WINDOWS:
        path.with_name(f"{path.name}.cmd").write_text(f"@echo off\n{batch}\n")
        return Path(shutil.which(path.name, path=str(path.parent)))
    path.write_text(f"#!/bin/sh\n{script}\n")
    path.chmod(0o755)
    return path


def placeholder(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


def vswhere_stand_in(monkeypatch, program_files: Path, found) -> None:
    """A vswhere.exe printing found for doctor's query, and noise on stderr. Windows runs only a real executable as
    vswhere.exe, so there the run of a placeholder is faked."""
    vswhere = program_files / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    if not WINDOWS:
        stand_in(vswhere, f"echo 'noise on stderr' >&2\n"
                          f"[ \"$*\" = '{' '.join(VSWHERE_QUERY)}' ] && printf '%s\\n' '{found}'")
        return
    placeholder(vswhere)
    run = subprocess.run

    def run_vswhere(command, **kwargs):
        if command[0] != str(vswhere):
            return run(command, **kwargs)
        out = f"{found}\r\n" if command[1:] == VSWHERE_QUERY else ""
        return subprocess.CompletedProcess(command, 0, out, "noise on stderr\r\n")

    monkeypatch.setattr(subprocess, "run", run_vswhere)


def library(mods: Path, folder: str, name: str, version):
    """A published library layout: <Mods>/<folder>/<name>/<name>.dll beside its Info.json."""
    lib_dir = mods / folder / name
    lib_dir.mkdir(parents=True, exist_ok=True)
    (lib_dir / f"{name}.dll").write_bytes(b"")
    if version is not None:
        (lib_dir / "Info.json").write_text(json.dumps({"Id": name, "Version": version}))
    return lib_dir / f"{name}.dll"


def umm(profile: Path):
    (profile / "Core").mkdir(parents=True, exist_ok=True)
    (profile / "Core" / "UnityModManager.dll").write_bytes(b"")


def mono_install(tmp: Path, bin_dir: Path, reference_assemblies: bool) -> Path:
    prefix = tmp / "mono-prefix"
    real = stand_in(prefix / "bin" / "mono-sgen", "exit 0")
    (bin_dir / "mono").symlink_to(real)
    if reference_assemblies:
        (prefix / "lib" / "mono" / "2.0-api").mkdir(parents=True)
        (prefix / "lib" / "mono" / "2.0-api" / "mscorlib.dll").write_bytes(b"")
    return prefix


class World:
    """A repo that passes every check: registered under repos_parent, props naming an r2modman profile holding
    Unity Mod Manager, BroMakerLib 2.7.0 and RocketLib 2.4.3, a bro referencing both, BroforceMods/libs beside it, a stand-in msbuild
    alone on PATH, and the shared build files matching bt's bundle."""

    def __init__(self, tmp: Path, monkeypatch):
        self.tmp = tmp
        self.monkeypatch = monkeypatch
        self.root = tmp / "repos"
        self.repo = self.root / "TestRepo"
        self.bundle = tmp / "bundle"
        self.config = tmp / "config"
        self.bin = tmp / "bin"
        self.xdg = tmp / "xdg"
        self.profile = self.xdg / "r2modmanPlus-local" / "Broforce" / "profiles" / "Default" / "UMM"
        self.mods = self.profile / "Mods"

        for folder in ("home", "xdg", "appdata", "localappdata", "programfiles86"):
            (tmp / folder).mkdir()
        monkeypatch.setenv("HOME", str(tmp / "home"))
        monkeypatch.setenv("XDG_CONFIG_HOME", str(self.xdg))
        monkeypatch.setenv("APPDATA", str(tmp / "appdata"))
        monkeypatch.setenv("LOCALAPPDATA", str(tmp / "localappdata"))
        monkeypatch.setenv("ProgramFiles(x86)", str(tmp / "programfiles86"))
        monkeypatch.setenv("BROFORCE_CONFIG_DIR", str(self.config))
        monkeypatch.setenv("BROFORCE_REPOS_PARENT", str(self.root))
        monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(self.bundle))
        monkeypatch.setenv("PATH", str(self.bin))
        self.proc_version = tmp / "proc_version"
        self.proc_version.write_text("Linux version 6.18.59 (nixbld@localhost)\n")
        monkeypatch.setattr("broforce_tools.paths.PROC_VERSION", str(self.proc_version))
        monkeypatch.delenv("NO_COLOR", raising=False)
        monkeypatch.delenv("MSBUILD", raising=False)
        for key in list(os.environ):
            if key.lower() in ("libpath", "broforcepath", "bromakerlibpath", "rocketlibpath"):
                monkeypatch.delenv(key)

        self.config.mkdir()
        self.set_repos(["TestRepo"])
        (self.root / "BroforceMods" / "libs").mkdir(parents=True)
        self.repo.mkdir()
        self.write_props(BroforcePath=str(self.profile))
        umm(self.profile)
        library(self.mods, "BroMaker-BroMaker", "BroMakerLib", "2.7.0")
        library(self.mods, "RocketLib-RocketLib", "RocketLib", "2.4.3")
        self.project("MyBro", ["BroMakerLib", "RocketLib"])
        self.msbuild = stand_in(self.bin / "msbuild", "exit 0")

        for f in SYNCED_FILES:
            source = self.bundle / f.templates
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_text(revision_text(BUNDLE_REVISION, f"bundle {f.consumer}"))
            self.write_build_file(f.consumer, source.read_text())
        monkeypatch.chdir(self.repo)

    def set_repos(self, repos):
        (self.config / "config.json").write_text(json.dumps({"repos": repos}))

    def write_props(self, **properties):
        lines = "".join(f"    <{k}>{v}</{k}>\n" for k, v in properties.items())
        (self.repo / "LocalBroforcePath.props").write_text(
            f"<Project>\n  <PropertyGroup>\n{lines}  </PropertyGroup>\n</Project>\n")

    def project(self, name, references):
        source = self.repo / name / name
        (source / "_ModContent").mkdir(parents=True)
        (source / "_ModContent" / "Info.json").write_text(json.dumps({"Id": name, "Version": "1.0.0"}))
        refs = "".join(f'    <Reference Include="{r}"><HintPath>$({r}Path)</HintPath></Reference>\n'
                       for r in references)
        (source / f"{name}.csproj").write_text(f"<Project>\n  <ItemGroup>\n{refs}  </ItemGroup>\n</Project>\n")

    def write_build_file(self, consumer, text):
        path = self.repo / consumer
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def snapshot(self):
        return {str(p): p.read_bytes() for p in sorted(self.tmp.rglob("*")) if p.is_file()}


@pytest.fixture
def world(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


def run_doctor(monkeypatch, capfd, *args):
    """bt doctor in process, so the platform check can be faked; returns (exit code, stdout, stderr)."""
    monkeypatch.setattr(sys, "argv", ["bt", "doctor", *args])
    with pytest.raises(SystemExit) as exit_info:
        cli.run()
    out, err = capfd.readouterr()
    return exit_info.value.code, out, err


def checks_of(monkeypatch, capfd):
    code, out, err = run_doctor(monkeypatch, capfd, "--json")
    document = json.loads(out)
    return code, document, {c["name"]: c for c in document["checks"]}


def failing(document):
    return [c["name"] for c in document["checks"] if c["status"] != "pass"]


def fix_line(fix):
    return f"    {ARROW} {fix}\n"


def fake_windows(monkeypatch):
    monkeypatch.setattr("broforce_tools.doctor.is_windows", lambda: True)
    return Path(os.environ["ProgramFiles(x86)"])


class TestCompleteFixture:
    def test_every_check_passes_with_exit_0(self, world, monkeypatch, capfd):
        before = world.snapshot()

        code, out, err = run_doctor(monkeypatch, capfd)

        assert code == 0, out + err
        names = [line.split(":", 1)[0].split(" ", 1)[1] for line in out.splitlines()]
        assert names == ["config", "repo", "LibPath", "BroforcePath", "props", "RocketLib", "BroMakerLib", "toolchain",
                         *[f.consumer for f in SYNCED_FILES]]
        assert ARROW not in out
        assert world.snapshot() == before

    def test_json_gives_the_documented_shape_on_pass(self, world, monkeypatch, capfd):
        code, out, err = run_doctor(monkeypatch, capfd, "--json")

        assert code == 0, err
        document = json.loads(out)
        assert set(document) == {"ok", "checks"}
        assert document["ok"] is True
        for check in document["checks"]:
            assert set(check) == {"name", "status", "message", "fix"}
            assert check["status"] == "pass" and check["fix"] is None
        assert "config: repos_parent" in err
        assert "\033[" not in out + err


class TestEachCheckFailingAlone:
    def assert_fails_alone(self, monkeypatch, capfd, name, fix):
        code, out, err = run_doctor(monkeypatch, capfd)
        assert code == 1, out + err
        assert fix_line(fix) in out
        _, document, checks = checks_of(monkeypatch, capfd)
        assert failing(document) == [name]
        assert checks[name]["status"] == "fail" and checks[name]["fix"] == fix
        return checks[name]

    def test_an_unreadable_config_file(self, world, monkeypatch, capfd):
        (world.config / "config.nix.json").write_text("{not json")

        check = self.assert_fails_alone(monkeypatch, capfd, "config", "fix the JSON in the file named, or remove it")
        assert "config.nix.json cannot be read" in check["message"]

    def test_repos_parent_not_a_folder(self, world, monkeypatch, capfd):
        monkeypatch.setenv("BROFORCE_REPOS_PARENT", str(world.tmp / "missing"))
        world.set_repos([str(world.repo)])

        check = self.assert_fails_alone(monkeypatch, capfd, "config", "bt config set repos_parent <path>")
        assert "is not an existing folder" in check["message"]

    def test_an_unregistered_repo(self, world, monkeypatch, capfd):
        world.set_repos([])

        self.assert_fails_alone(monkeypatch, capfd, "repo",
                                f"bt config add-repo {shell_quoted(repo_name_of(str(world.repo)))}")

    def test_a_missing_default_libpath_gives_bro0003s_text(self, world, monkeypatch, capfd):
        (world.root / "BroforceMods" / "libs").rmdir()
        lib_path = world.root / "BroforceMods" / "libs"

        self.assert_fails_alone(
            monkeypatch, capfd, "LibPath",
            f"LibPath does not exist: {lib_path}. Clone BroforceMods beside this repo, or set LibPath in "
            f"LocalBroforcePath.props to the libs folder of a BroforceMods or Broforce-Templates clone.")

    def test_a_missing_libpath_the_props_set_gives_bro0003s_text(self, world, monkeypatch, capfd):
        missing = world.tmp / "nolibs"
        world.write_props(BroforcePath=str(world.profile), LibPath=str(missing))

        self.assert_fails_alone(
            monkeypatch, capfd, "LibPath",
            f"LibPath is set to {missing} but that directory does not exist. Set LibPath in "
            f"LocalBroforcePath.props or BroforceGlobal.props to the libs folder of a BroforceMods or "
            f"Broforce-Templates clone.")

    def test_the_environments_libpath_is_not_libpath(self, world, monkeypatch, capfd):
        framework = world.tmp / "Framework" / "v4.0.30319"
        framework.mkdir(parents=True)
        monkeypatch.setenv("LIBPATH", str(framework))

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 0, document
        assert checks["LibPath"]["message"] == str(world.root / "BroforceMods" / "libs")

    def test_a_missing_default_libpath_with_the_environments_libpath_gives_the_default_text(self, world, monkeypatch,
                                                                                            capfd):
        (world.root / "BroforceMods" / "libs").rmdir()
        framework = world.tmp / "Framework"
        framework.mkdir()
        monkeypatch.setenv("LIBPATH", str(framework))

        self.assert_fails_alone(
            monkeypatch, capfd, "LibPath",
            f"LibPath does not exist: {world.root / 'BroforceMods' / 'libs'}. Clone BroforceMods beside this repo, "
            f"or set LibPath in LocalBroforcePath.props to the libs folder of a BroforceMods or Broforce-Templates "
            f"clone.")

    def test_a_libpath_the_props_set_wins_over_the_environments_libpath(self, world, monkeypatch, capfd):
        missing = world.tmp / "nolibs"
        world.write_props(BroforcePath=str(world.profile), LibPath=str(missing))
        monkeypatch.setenv("LIBPATH", str(world.tmp))

        self.assert_fails_alone(
            monkeypatch, capfd, "LibPath",
            f"LibPath is set to {missing} but that directory does not exist. Set LibPath in "
            f"LocalBroforcePath.props or BroforceGlobal.props to the libs folder of a BroforceMods or "
            f"Broforce-Templates clone.")

    def test_no_props_file_names_init_repo(self, world, monkeypatch, capfd):
        (world.repo / "LocalBroforcePath.props").unlink()
        steam = Path(os.environ["HOME"]) / ".steam/steam/steamapps/common/Broforce"
        monkeypatch.setattr("broforce_tools.templates.WINDOWS_STEAM_BROFORCE", str(steam))
        library(steam / "Mods", "BroMaker-BroMaker", "BroMakerLib", "2.7.0")
        library(steam / "Mods", "", "RocketLib", "2.4.3")

        self.assert_fails_alone(monkeypatch, capfd, "BroforcePath", "bt init-repo")

    def test_a_missing_profile_names_installing_umm(self, world, monkeypatch, capfd):
        other = world.profile.parent.parent / "Other" / "UMM"
        world.write_props(BroforcePath=str(other),
                          BroMakerLibPath=str(world.mods / "BroMaker-BroMaker/BroMakerLib/BroMakerLib.dll"),
                          RocketLibPath=str(world.mods / "RocketLib-RocketLib/RocketLib/RocketLib.dll"))

        check = self.assert_fails_alone(monkeypatch, capfd, "BroforcePath", "bt install UMM-UMM")
        assert check["message"] == f"{other} is not an existing folder"

    def test_a_missing_game_folder_in_the_repos_props_names_the_file(self, world, monkeypatch, capfd):
        world.write_props(BroforcePath=str(world.tmp / "nogame"),
                          BroMakerLibPath=str(world.mods / "BroMaker-BroMaker/BroMakerLib/BroMakerLib.dll"),
                          RocketLibPath=str(world.mods / "RocketLib-RocketLib/RocketLib/RocketLib.dll"))

        self.assert_fails_alone(
            monkeypatch, capfd, "BroforcePath",
            f"set BroforcePath in {world.repo / 'LocalBroforcePath.props'} to the Broforce folder, or to an "
            f"r2modman profile's UMM folder")

    def test_a_missing_library_dll(self, world, monkeypatch, capfd):
        (world.mods / "RocketLib-RocketLib" / "RocketLib" / "RocketLib.dll").unlink()

        check = self.assert_fails_alone(monkeypatch, capfd, "RocketLib", "bt install RocketLib-RocketLib")
        assert "referenced by MyBro" in check["message"]

    def test_a_profile_without_unity_mod_manager_names_installing_umm(self, world, monkeypatch, capfd):
        (world.profile / "Core" / "UnityModManager.dll").unlink()

        check = self.assert_fails_alone(monkeypatch, capfd, "BroforcePath", "bt install UMM-UMM")
        assert check["message"] == (f"{world.profile} has no Unity Mod Manager: "
                                    f"{world.profile / 'Core' / 'UnityModManager.dll'} does not exist")

    def test_a_library_with_no_info_json(self, world, monkeypatch, capfd):
        (world.mods / "BroMaker-BroMaker" / "BroMakerLib" / "Info.json").unlink()

        check = self.assert_fails_alone(monkeypatch, capfd, "BroMakerLib", "bt install BroMaker-BroMaker")
        assert "no Info.json" in check["message"]

    def test_no_msbuild_on_path(self, world, monkeypatch, capfd):
        world.msbuild.unlink()

        self.assert_fails_alone(
            monkeypatch, capfd, "toolchain",
            "install Visual Studio 2022 or its Build Tools with MSBuild, or the .NET SDK" if WINDOWS else
            "install mono's msbuild, or set MSBUILD to a build command on PATH, such as "
            "MSBUILD=\"dotnet msbuild -restore\"")

    def test_a_behind_build_file(self, world, monkeypatch, capfd):
        world.write_build_file("Scripts/Makefile.common", revision_text(3))

        check = self.assert_fails_alone(monkeypatch, capfd, "Scripts/Makefile.common", "bt update-build-files")
        assert check["message"].startswith("revision 3, behind")

    def test_a_build_file_with_no_revision_comment(self, world, monkeypatch, capfd):
        world.write_build_file(".editorconfig", revision_text(None))

        check = self.assert_fails_alone(monkeypatch, capfd, ".editorconfig", "bt update-build-files")
        assert check["message"].startswith("no Revision: comment")

    def test_an_edited_build_file_names_overwrite(self, world, monkeypatch, capfd):
        world.write_build_file(TARGETS, revision_text(BUNDLE_REVISION, "edited"))

        self.assert_fails_alone(monkeypatch, capfd, TARGETS, "bt update-build-files --overwrite")

    def test_a_higher_revision_build_file_than_the_bundle_names_reinstalling_bt(self, world, monkeypatch, capfd):
        world.write_build_file(TARGETS, revision_text(BUNDLE_REVISION + 2, "newer"))

        self.assert_fails_alone(monkeypatch, capfd, TARGETS, "reinstall bt")

    def test_no_targets_names_init_repo(self, world, monkeypatch, capfd):
        (world.repo / TARGETS).unlink()

        self.assert_fails_alone(monkeypatch, capfd, TARGETS, "bt init-repo")

    def test_json_gives_the_documented_shape_on_fail_and_exits_1(self, world, monkeypatch, capfd):
        world.set_repos([])

        code, out, err = run_doctor(monkeypatch, capfd, "--json")

        assert code == 1
        document = json.loads(out)
        assert document["ok"] is False
        checkout = repo_name_of(str(world.repo))
        assert {"name": "repo", "status": "fail", "message": f"{checkout} is not registered",
                "fix": f"bt config add-repo {shell_quoted(checkout)}"} in document["checks"]
        assert "error" not in document
        assert fix_line(f"bt config add-repo {shell_quoted(checkout)}") in err


class TestProps:
    MALFORMED = "<Project>\n  <PropertyGroup>\n    <BroforcePath>x</BroforcePath>\n"

    def test_a_malformed_local_props_fails_alone_where_a_global_props_would_pass(self, world, monkeypatch, capfd):
        (world.root / "BroforceGlobal.props").write_text(
            f"<Project>\n  <PropertyGroup>\n    <BroforcePath>{world.profile}</BroforcePath>\n"
            f"  </PropertyGroup>\n</Project>\n")
        local = world.repo / "LocalBroforcePath.props"
        local.write_text(self.MALFORMED)

        code, out, err = run_doctor(monkeypatch, capfd)

        assert code == 1, out + err
        assert fix_line(f"fix the XML in {local}") in out
        _, document, checks = checks_of(monkeypatch, capfd)
        assert failing(document) == ["props"]
        assert checks["props"]["message"].startswith(f"{local} cannot be parsed: ")
        assert not {"LibPath", "BroforcePath", "RocketLib", "BroMakerLib"} & set(checks)

    def test_a_malformed_local_props_alone_fails_only_the_props_check(self, world, monkeypatch, capfd):
        local = world.repo / "LocalBroforcePath.props"
        local.write_text(self.MALFORMED)

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 1
        assert failing(document) == ["props"]
        assert checks["props"]["fix"] == f"fix the XML in {local}"

    def test_a_property_skipped_for_its_condition_warns_naming_it(self, world, monkeypatch, capfd):
        props = world.repo / "LocalBroforcePath.props"
        props.write_text(props.read_text().replace(
            "  </PropertyGroup>", "    <Extra Condition=\"'$(OS)'.StartsWith('W')\">1</Extra>\n  </PropertyGroup>"))

        code, out, err = run_doctor(monkeypatch, capfd)

        assert code == 0, out + err
        _, document, checks = checks_of(monkeypatch, capfd)
        assert failing(document) == ["props"]
        assert checks["props"]["status"] == "warn"
        assert checks["props"]["message"].startswith(f"{props}: Extra skipped: its Condition ")
        assert fix_line(checks["props"]["fix"]) in out


class TestLibraries:
    def test_only_libraries_a_project_references_are_checked(self, world, monkeypatch, capfd):
        for csproj in world.repo.rglob("*.csproj"):
            csproj.write_text(csproj.read_text().replace('Include="BroMakerLib"', 'Include="Other"'))
        (world.mods / "BroMaker-BroMaker" / "BroMakerLib" / "BroMakerLib.dll").unlink()

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 0, document
        assert "BroMakerLib" not in checks
        assert checks["RocketLib"]["status"] == "pass"

    @pytest.mark.parametrize("folder", ["BroMaker", "BroMaker-BroMaker/BroMakerLib", "BroMaker-BroMaker/BroMaker"])
    def test_bromakerlib_passes_from_a_source_build_or_any_thunderstore_folder(self, world, monkeypatch, capfd,
                                                                               folder):
        shutil.rmtree(world.mods / "BroMaker-BroMaker")
        lib_dir = world.mods / folder
        lib_dir.mkdir(parents=True)
        (lib_dir / "BroMakerLib.dll").write_bytes(b"")
        (lib_dir / "Info.json").write_text(json.dumps({"Id": "BroMakerLib", "Version": "2.7.0"}))

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 0, document
        assert checks["BroMakerLib"]["message"] == f"2.7.0 at {lib_dir / 'BroMakerLib.dll'}"

    @pytest.mark.parametrize("folder,name,package,version,minimum", [
        ("BroMaker-BroMaker", "BroMakerLib", "BroMaker-BroMaker", "2.6.2", "2.7.0"),
    ])
    def test_a_library_below_the_templates_minimum_fails(self, world, monkeypatch, capfd, folder, name, package,
                                                          version, minimum):
        dll = library(world.mods, folder, name, version)

        code, out, err = run_doctor(monkeypatch, capfd)

        fix = f"bt install {package}, to update {name} {version} to {minimum} or later"
        assert code == 1, out + err
        assert fix_line(fix) in out
        _, document, checks = checks_of(monkeypatch, capfd)
        assert failing(document) == [name]
        assert checks[name] == {"name": name, "status": "fail", "fix": fix,
                                "message": f"{version} at {dll}, below {minimum}, the lowest the templates build "
                                           f"against (referenced by MyBro)"}

    @pytest.mark.parametrize("folder,name,version", [
        ("BroMaker-BroMaker", "BroMakerLib", "2.7.0"),
        ("BroMaker-BroMaker", "BroMakerLib", "2.10.0"),
        ("RocketLib-RocketLib", "RocketLib", "2.4.2"),
    ])
    def test_a_library_at_or_above_its_minimum_or_without_one_passes(self, world, monkeypatch, capfd, folder, name,
                                                                     version):
        dll = library(world.mods, folder, name, version)

        code, document, checks = checks_of(monkeypatch, capfd)

        assert checks[name] == {"name": name, "status": "pass", "message": f"{version} at {dll}", "fix": None}
        assert code == 0, document

    def test_no_bromakerlib_installed_names_the_source_build_path(self, world, monkeypatch, capfd):
        shutil.rmtree(world.mods / "BroMaker-BroMaker")

        _, _, checks = checks_of(monkeypatch, capfd)

        assert checks["BroMakerLib"]["status"] == "fail"
        fallback = world.mods / "BroMaker" / "BroMakerLib.dll"
        assert checks["BroMakerLib"]["message"].startswith(f"{fallback} does not exist")


class TestProfileWithoutMods:
    def test_warns_and_exits_0(self, world, monkeypatch, capfd):
        empty = world.profile.parent.parent / "Empty" / "UMM"
        umm(empty)
        world.write_props(BroforcePath=str(empty),
                          BroMakerLibPath=str(world.mods / "BroMaker-BroMaker/BroMakerLib/BroMakerLib.dll"),
                          RocketLibPath=str(world.mods / "RocketLib-RocketLib/RocketLib/RocketLib.dll"))

        code, out, err = run_doctor(monkeypatch, capfd)

        assert code == 0, out + err
        assert fix_line("bt install a library, or launch the game once through r2modman") in out
        _, document, checks = checks_of(monkeypatch, capfd)
        assert document["ok"] is True
        assert failing(document) == ["BroforcePath"]
        assert checks["BroforcePath"]["status"] == "warn"


class TestToolchain:
    def test_a_stand_in_msbuild_on_path(self, world, monkeypatch, capfd):
        code, document, checks = checks_of(monkeypatch, capfd)

        message = f"msbuild {world.msbuild}" if WINDOWS else f"msbuild ({world.msbuild})"
        assert checks["toolchain"] == {"name": "toolchain", "status": "pass", "message": message, "fix": None}

    @NO_MONO_ON_WINDOWS
    def test_mono_without_its_2_0_reference_assemblies_fails(self, world, monkeypatch, capfd):
        prefix = mono_install(world.tmp, world.bin, reference_assemblies=False)
        mscorlib = prefix / "lib" / "mono" / "2.0-api" / "mscorlib.dll"

        code, out, err = run_doctor(monkeypatch, capfd)

        fix = "install mono's .NET 2.0 reference assemblies (lib/mono/2.0-api), which the build compiles against"
        assert code == 1, out + err
        assert fix_line(fix) in out
        _, document, checks = checks_of(monkeypatch, capfd)
        assert failing(document) == ["toolchain"]
        assert checks["toolchain"] == {
            "name": "toolchain", "status": "fail", "fix": fix,
            "message": f"msbuild ({world.bin / 'msbuild'}), but mono {prefix / 'bin' / 'mono-sgen'} has no .NET 2.0 "
                       f"reference assemblies: {mscorlib} does not exist"}

    @NO_MONO_ON_WINDOWS
    def test_mono_with_its_2_0_reference_assemblies_passes(self, world, monkeypatch, capfd):
        mono_install(world.tmp, world.bin, reference_assemblies=True)

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 0, document
        assert checks["toolchain"] == {"name": "toolchain", "status": "pass",
                                       "message": f"msbuild ({world.bin / 'msbuild'})", "fix": None}

    @NO_MONO_ON_WINDOWS
    def test_dotnet_as_msbuild_is_not_held_to_monos_reference_assemblies(self, world, monkeypatch, capfd):
        mono_install(world.tmp, world.bin, reference_assemblies=False)
        stand_in(world.bin / "dotnet", "exit 0")
        monkeypatch.setenv("MSBUILD", "dotnet msbuild -restore")

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 0, document
        assert checks["toolchain"]["status"] == "pass"

    @NO_WSL_ON_WINDOWS
    def test_a_windows_msbuild_exe_on_wsl_is_not_held_to_monos_reference_assemblies(self, world, monkeypatch, capfd):
        world.proc_version.write_text("Linux version 6.6.87.2-microsoft-standard-WSL2\n")
        mono_install(world.tmp, world.bin, reference_assemblies=False)
        msbuild_exe = world.tmp / "Program Files" / "MSBuild" / "MSBuild.exe"
        stand_in(msbuild_exe, "exit 0")
        monkeypatch.setenv("MSBUILD", str(msbuild_exe))

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 0, document
        assert checks["toolchain"] == {"name": "toolchain", "status": "pass",
                                       "message": f"MSBUILD {msbuild_exe} ({msbuild_exe})", "fix": None}

    @NO_MSBUILD_VARIABLE_ON_WINDOWS
    def test_msbuild_naming_another_command_on_linux(self, world, monkeypatch, capfd):
        world.msbuild.unlink()
        stand_in(world.bin / "xbuild-wrapper", "exit 0")
        monkeypatch.setenv("MSBUILD", "xbuild-wrapper -restore")

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 0, document
        assert checks["toolchain"]["status"] == "pass"
        assert checks["toolchain"]["message"] == f"MSBUILD xbuild-wrapper -restore ({world.bin / 'xbuild-wrapper'})"

    @NO_MSBUILD_VARIABLE_ON_WINDOWS
    def test_msbuild_naming_a_missing_command_on_linux_fails(self, world, monkeypatch, capfd):
        monkeypatch.setenv("MSBUILD", "nothere -restore")

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 1
        assert checks["toolchain"]["message"] == "nothere is not on PATH (from MSBUILD)"

    def test_msbuild_on_path_on_windows(self, world, monkeypatch, capfd):
        fake_windows(monkeypatch)

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 0, document
        assert checks["toolchain"]["message"] == f"msbuild {world.msbuild}"

    def vswhere_finds(self, world, monkeypatch, found):
        world.msbuild.unlink()
        vswhere_stand_in(monkeypatch, fake_windows(monkeypatch), found)

    @staticmethod
    def vs_message(reported):
        return (f"Visual Studio's MSBuild {reported}; it is not on PATH, so from Git Bash run make with its folder "
                f"on PATH, or build with msbuild -restore from a Developer PowerShell for VS")

    def test_a_stand_in_vswhere_finding_msbuild_on_windows(self, world, monkeypatch, capfd):
        found = str(world.tmp) + r"\Microsoft Visual Studio\2022\BuildTools\MSBuild\Current\Bin\MSBuild.exe"
        self.vswhere_finds(world, monkeypatch, found)

        code, out, err = run_doctor(monkeypatch, capfd, "--json")

        assert code == 0, err
        checks = {c["name"]: c for c in json.loads(out)["checks"]}
        assert checks["toolchain"] == {
            "name": "toolchain", "status": "pass", "fix": None,
            "message": self.vs_message(found)}
        assert f"toolchain: {checks['toolchain']['message']}\n" in err
        assert "noise" not in out + err

    def test_vswhere_reports_the_64_bit_msbuild_beside_the_one_it_finds(self, world, monkeypatch, capfd):
        bin_dir = world.tmp / "Program Files (x86)" / "BuildTools" / "MSBuild" / "Current" / "Bin"
        placeholder(bin_dir / "MSBuild.exe")
        amd64 = placeholder(bin_dir / "amd64" / "MSBuild.exe")
        self.vswhere_finds(world, monkeypatch, bin_dir / "MSBuild.exe")

        code, out, err = run_doctor(monkeypatch, capfd)

        assert code == 0, out + err
        assert f"toolchain: {self.vs_message(amd64)}\n" in out
        assert ARROW not in out

    def test_vswhere_reports_the_msbuild_it_finds_without_a_64_bit_one(self, world, monkeypatch, capfd):
        bin_dir = world.tmp / "Program Files (x86)" / "BuildTools" / "MSBuild" / "Current" / "Bin"
        found = placeholder(bin_dir / "MSBuild.exe")
        (bin_dir / "amd64").mkdir()
        self.vswhere_finds(world, monkeypatch, found)

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 0, document
        assert checks["toolchain"]["message"] == self.vs_message(found)

    def test_a_stand_in_dotnet_with_an_sdk_on_windows(self, world, monkeypatch, capfd):
        world.msbuild.unlink()
        fake_windows(monkeypatch)
        dotnet = stand_in(world.bin / "dotnet",
                          "[ \"$1\" = --list-sdks ] && printf '9.0.320 [C:\\dotnet\\sdk]\\n10.0.403 [C:\\dotnet\\sdk]\\n'\n"
                          "[ \"$1\" = --version ] && echo 10.0.403",
                          'if "%1"=="--list-sdks" (echo 9.0.320 [C:\\dotnet\\sdk]& echo 10.0.403 [C:\\dotnet\\sdk])\n'
                          'if "%1"=="--version" echo 10.0.403')

        code, out, err = run_doctor(monkeypatch, capfd, "--json")

        assert code == 0, err
        checks = {c["name"]: c for c in json.loads(out)["checks"]}
        assert checks["toolchain"] == {
            "name": "toolchain", "status": "pass", "fix": None,
            "message": f"the .NET SDK 10.0.403 ({dotnet}); build with dotnet build, or from Git Bash "
                       f"with make MSBUILD=\"dotnet msbuild -restore\""}

    def test_dotnet_without_an_sdk_and_no_msbuild_fails_on_windows(self, world, monkeypatch, capfd):
        world.msbuild.unlink()
        fake_windows(monkeypatch)
        stand_in(world.bin / "dotnet", "echo 'No .NET SDKs were found.' >&2\nexit 145",
                 "echo No .NET SDKs were found. 1>&2\nexit /b 145")

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 1
        assert failing(document) == ["toolchain"]
        assert checks["toolchain"] == {
            "name": "toolchain", "status": "fail",
            "message": "no msbuild on PATH, no Visual Studio MSBuild through vswhere, and no dotnet with an SDK",
            "fix": "install Visual Studio 2022 or its Build Tools with MSBuild, or the .NET SDK"}

    def test_msbuild_on_path_wins_over_vswhere_on_windows(self, world, monkeypatch, capfd):
        vswhere_stand_in(monkeypatch, fake_windows(monkeypatch), r"C:\other.exe")

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 0, document
        assert checks["toolchain"] == {"name": "toolchain", "status": "pass",
                                       "message": f"msbuild {world.msbuild}", "fix": None}


@NO_WSL_ON_WINDOWS
class TestWslToolchain:
    def wsl(self, world, msbuild_path):
        world.proc_version.write_text("Linux version 5.15.167.4-microsoft-standard-WSL2\n")
        makefile = revision_text(BUNDLE_REVISION, f"ifdef IS_WSL\n    MSBUILD ?= {msbuild_path}\nelse\n"
                                                  f"    MSBUILD ?= msbuild\nendif")
        (world.bundle / "Scripts" / "Makefile.common").write_text(makefile)
        world.write_build_file("Scripts/Makefile.common", makefile)

    def test_passes_with_makefile_commons_wsl_default_present(self, world, monkeypatch, capfd):
        msbuild = world.tmp / "Program Files" / "MSBuild.exe"
        msbuild.parent.mkdir()
        msbuild.write_bytes(b"")
        world.msbuild.unlink()
        self.wsl(world, msbuild)

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 0, document
        assert checks["toolchain"]["message"] == f"Makefile.common's WSL default MSBUILD {msbuild}"

    def test_fails_with_makefile_commons_wsl_default_absent_even_with_msbuild_on_path(self, world, monkeypatch,
                                                                                      capfd):
        missing = world.tmp / "Program Files" / "MSBuild.exe"
        self.wsl(world, missing)

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 1
        assert failing(document) == ["toolchain"]
        assert checks["toolchain"]["message"] == f"{missing}, Makefile.common's WSL default MSBUILD, does not exist"
        assert checks["toolchain"]["fix"] == ("install Visual Studio 2022, or set MSBUILD to your Visual Studio's "
                                              "MSBuild.exe")

    def test_msbuild_set_overrides_the_wsl_default(self, world, monkeypatch, capfd):
        self.wsl(world, world.tmp / "missing.exe")
        monkeypatch.setenv("MSBUILD", "msbuild")

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 0, document
        assert checks["toolchain"]["status"] == "pass"


class TestOneSource:
    def test_compares_against_a_newer_templates_checkout_under_repos_parent(self, world, monkeypatch, capfd):
        checkout = world.root / "Broforce-Templates"
        for f in SYNCED_FILES:
            path = checkout / f.templates
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(revision_text(BUNDLE_REVISION + 1, f"checkout {f.consumer}"))

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 1
        assert failing(document) == [f.consumer for f in SYNCED_FILES]
        for f in SYNCED_FILES:
            check = checks[f.consumer]
            assert check["message"] == (f"revision {BUNDLE_REVISION}, behind {checkout / f.templates} at revision "
                                        f"{BUNDLE_REVISION + 1}")
            assert check["fix"] == "bt update-build-files"

    def test_a_higher_revision_copy_than_the_checkout_names_updating_it(self, world, monkeypatch, capfd):
        checkout = world.root / "Broforce-Templates"
        for f in SYNCED_FILES:
            path = checkout / f.templates
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text((world.repo / f.consumer).read_text())
        world.write_build_file(TARGETS, revision_text(BUNDLE_REVISION + 3, "newer"))

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 1
        assert failing(document) == [TARGETS]
        assert checks[TARGETS]["fix"] == f"update the Broforce-Templates checkout at {checkout}"

    @pytest.mark.parametrize("running", ["main", "worktree"])
    def test_run_from_a_templates_checkout_compares_against_its_files(self, world, monkeypatch, capfd, running):
        main = templates_checkout(world.root / "Broforce-Templates")
        checkouts = {"main": main, "worktree": templates_checkout(main / ".worktrees" / "wt", main)}
        for offset, (name, checkout) in enumerate(checkouts.items(), 1):
            for f in SYNCED_FILES:
                path = checkout / f.templates
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(revision_text(BUNDLE_REVISION + offset, f"{name} {f.consumer}"))
        source = checkouts[running]
        monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(source))
        world.write_build_file(TARGETS, revision_text(BUNDLE_REVISION + 3, "newer"))

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 1
        assert failing(document) == [f.consumer for f in SYNCED_FILES]
        for f in SYNCED_FILES[1:]:
            assert checks[f.consumer]["message"] == (f"revision {BUNDLE_REVISION}, behind {source / f.templates} at "
                                                     f"revision {read_revision(source / f.templates)}")
        assert checks[TARGETS]["message"].endswith(f"above {source / TARGETS} at revision "
                                                   f"{read_revision(source / TARGETS)}")
        assert checks[TARGETS]["fix"] == f"update the Broforce-Templates checkout at {source}"


@NO_WSL_ON_WINDOWS
class TestWslPaths:
    @pytest.mark.parametrize("slashes", ["/", "\\"])
    def test_a_windows_form_broforce_path_and_its_libraries_pass(self, world, monkeypatch, capfd, slashes):
        world.proc_version.write_text("Linux version 5.15.167.4-microsoft-standard-WSL2\n")
        mount = world.tmp / "mnt"
        monkeypatch.setattr("broforce_tools.project.WSL_MOUNT", str(mount))
        profile = mount / "c" / "Users" / "Alex" / "r2" / "profiles" / "Default" / "UMM"
        umm(profile)
        library(profile / "Mods", "BroMaker-BroMaker", "BroMakerLib", "2.7.0")
        library(profile / "Mods", "RocketLib-RocketLib", "RocketLib", "2.4.3")
        world.write_props(BroforcePath="C:/Users/Alex/r2/profiles/Default/UMM".replace("/", slashes))

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 0, document
        assert checks["BroforcePath"]["status"] == "pass"
        assert checks["RocketLib"]["message"] == (f"2.4.3 at "
                                                  f"{profile / 'Mods/RocketLib-RocketLib/RocketLib/RocketLib.dll'}")
        assert checks["BroMakerLib"]["status"] == "pass"

    def test_a_windows_form_profile_without_unity_mod_manager_names_installing_umm(self, world, monkeypatch, capfd):
        world.proc_version.write_text("Linux version 5.15.167.4-microsoft-standard-WSL2\n")
        mount = world.tmp / "mnt"
        monkeypatch.setattr("broforce_tools.project.WSL_MOUNT", str(mount))
        profile = mount / "c" / "Users" / "Alex" / "r2" / "profiles" / "Default" / "UMM"
        library(profile / "Mods", "BroMaker-BroMaker", "BroMakerLib", "2.7.0")
        library(profile / "Mods", "RocketLib-RocketLib", "RocketLib", "2.4.3")
        world.write_props(BroforcePath="C:/Users/Alex/r2/profiles/Default/UMM")

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 1
        assert failing(document) == ["BroforcePath"]
        assert checks["BroforcePath"] == {
            "name": "BroforcePath", "status": "fail", "fix": "bt install UMM-UMM",
            "message": f"C:/Users/Alex/r2/profiles/Default/UMM has no Unity Mod Manager: "
                       f"{profile / 'Core' / 'UnityModManager.dll'} does not exist"}

    def test_a_bromakerlib_below_the_minimum_through_the_mount_fails(self, world, monkeypatch, capfd):
        world.proc_version.write_text("Linux version 5.15.167.4-microsoft-standard-WSL2\n")
        mount = world.tmp / "mnt"
        monkeypatch.setattr("broforce_tools.project.WSL_MOUNT", str(mount))
        profile = mount / "c" / "Users" / "Alex" / "r2" / "profiles" / "Default" / "UMM"
        umm(profile)
        dll = library(profile / "Mods", "BroMaker-BroMaker", "BroMakerLib", "2.6.2")
        library(profile / "Mods", "RocketLib-RocketLib", "RocketLib", "2.4.3")
        world.write_props(BroforcePath="C:/Users/Alex/r2/profiles/Default/UMM")

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 1
        assert failing(document) == ["BroMakerLib"]
        assert checks["BroMakerLib"]["message"] == (f"2.6.2 at {dll}, below 2.7.0, the lowest the templates build "
                                                    f"against (referenced by MyBro)")
        assert checks["BroMakerLib"]["fix"] == "bt install BroMaker-BroMaker, to update BroMakerLib 2.6.2 to 2.7.0 or later"


    def test_the_targets_source_build_layout_resolves_through_the_mount(self, world, monkeypatch, capfd):
        world.proc_version.write_text("Linux version 5.15.167.4-microsoft-standard-WSL2\n")
        mount = world.tmp / "mnt"
        monkeypatch.setattr("broforce_tools.project.WSL_MOUNT", str(mount))
        mods = mount / "d" / "Games" / "UMM" / "Mods"
        for folder, name, version in (("BroMaker", "BroMakerLib", "2.7.0"), ("RocketLib", "RocketLib", "2.4.3")):
            (mods / folder).mkdir(parents=True)
            (mods / folder / f"{name}.dll").write_bytes(b"")
            (mods / folder / "Info.json").write_text(json.dumps({"Id": name, "Version": version}))
        world.write_props(BroforcePath="D:\\Games\\UMM")

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 0, document
        assert checks["BroMakerLib"]["message"] == f"2.7.0 at {mods / 'BroMaker' / 'BroMakerLib.dll'}"
        assert checks["RocketLib"]["message"] == f"2.4.3 at {mods / 'RocketLib' / 'RocketLib.dll'}"


class TestDisabledLibrary:
    def test_the_fix_enables_it_in_r2modman(self, world, monkeypatch, capfd):
        (world.profile.parent / "mods.yml").write_text(
            "- name: RocketLib-RocketLib\n  enabled: false\n- name: Other-Mod\n  enabled: true\n")
        for path in (world.mods / "RocketLib-RocketLib" / "RocketLib").iterdir():
            path.rename(path.with_name(path.name + ".old"))

        code, document, checks = checks_of(monkeypatch, capfd)

        assert code == 1
        assert failing(document) == ["RocketLib"]
        assert checks["RocketLib"]["fix"] == "enable RocketLib-RocketLib in r2modman's Default profile"

    def test_an_enabled_entry_keeps_bt_install(self, world, monkeypatch, capfd):
        (world.profile.parent / "mods.yml").write_text("- name: RocketLib-RocketLib\n  enabled: true\n")
        (world.mods / "RocketLib-RocketLib" / "RocketLib" / "RocketLib.dll").unlink()

        code, document, checks = checks_of(monkeypatch, capfd)

        assert checks["RocketLib"]["fix"] == "bt install RocketLib-RocketLib"
