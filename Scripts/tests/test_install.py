"""bt install: a Thunderstore package and its dependencies into an r2modman profile, as r2modman 3.2.20 does."""
import io
import json
import os
import time
import zipfile
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from broforce_tools import r2modman, thunderstore
from broforce_tools.cli import app
from conftest import WINDOWS

runner = CliRunner()


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.body


def zip_bytes(entries: dict) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def download_url(full_name: str, version: str) -> str:
    return f"https://example.test/{full_name}/{version}/"


def package(owner, name, versions, deprecated=False):
    """A listing entry; versions is [(version, dependencies)], newest first."""
    return {
        "name": name,
        "full_name": f"{owner}-{name}",
        "owner": owner,
        "package_url": f"https://thunderstore.io/c/broforce/p/{owner}/{name}/",
        "is_deprecated": deprecated,
        "versions": [{
            "name": name,
            "full_name": f"{owner}-{name}-{v}",
            "version_number": v,
            "description": f"{name} {v}: the description",
            "dependencies": deps,
            "download_url": download_url(f"{owner}-{name}", v),
            "is_active": True,
        } for v, deps in versions],
    }


META = {"manifest.json": b"{}", "icon.png": b"png", "README.md": b"readme"}

UMM_ZIP = {
    "UMM/Core/UnityModManager.dll": b"umm",
    "UMM/Core/Config.xml": b"config",
    "doorstop_config.ini": b"ini",
    "winhttp.dll": b"winhttp",
    ".doorstop_version": b"4",
    "doorstop_libs/libdoorstop.so": b"so",
    "run_umm.sh": b"#!/bin/sh",
    **META,
}

LISTING = [
    package("UMM", "UMM", [("1.0.0", [])]),
    package("RocketLib", "RocketLib", [("2.0.0", ["UMM-UMM-0.9.0"]), ("1.0.0", ["UMM-UMM-0.9.0"])]),
    package("BroMaker", "BroMaker", [("3.0.0", ["RocketLib-RocketLib-1.0.0", "UMM-UMM-1.0.0"])]),
    package("Author", "CoolBro", [("1.0.0", ["BroMaker-BroMaker-3.0.0"])]),
    package("Gorzontrok", "DresserMod", [("1.0.0", ["UMM-UMM-1.0.0"])], deprecated=True),
    package("Author", "Outfit", [("1.0.0", ["Gorzontrok-DresserMod-1.0.0"])]),
]

ZIPS = {
    download_url("UMM-UMM", "1.0.0"): UMM_ZIP,
    download_url("RocketLib-RocketLib", "2.0.0"): {
        "UMM/Mods/RocketLib/RocketLib.dll": b"rocket2", "UMM/Mods/RocketLib/Info.json": b"{}", **META},
    download_url("RocketLib-RocketLib", "1.0.0"): {
        "UMM/Mods/RocketLib/RocketLib.dll": b"rocket1", "UMM/Mods/RocketLib/Old.txt": b"old", **META},
    download_url("BroMaker-BroMaker", "3.0.0"): {
        "UMM/Mods/BroMaker/BroMakerLib.dll": b"bromaker", **META},
    download_url("Author-CoolBro", "1.0.0"): {
        "UMM/BroMaker_Storage/CoolBro/CoolBro.dll": b"bro", "UMM/BroMaker_Storage/CoolBro/CoolBro.mod.json": b"{}",
        **META},
    download_url("Gorzontrok-DresserMod", "1.0.0"): {"Mods/DresserMod/DresserMod.dll": b"dresser", **META},
    download_url("Author-Outfit", "1.0.0"): {
        "dm_wardrobes/Outfit/Outfit.fa.json": b"{}", "extra/notes.txt": b"notes", **META},
}


@pytest.fixture
def env(tmp_path, monkeypatch):
    """An isolated HOME, a cwd with no props above it, and Thunderstore served from LISTING and ZIPS."""
    home = tmp_path / "home"
    home.mkdir()
    cwd = tmp_path / "work"
    cwd.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("BroforcePath", raising=False)
    monkeypatch.chdir(cwd)

    served = {"listing": json.dumps(LISTING).encode(), "zips": {u: zip_bytes(e) for u, e in ZIPS.items()}}
    requests = []

    def urlopen(request, timeout=None):
        url = request.full_url
        requests.append(url)
        if url == thunderstore.COMMUNITY_LISTING_URL and served["listing"] is not None:
            return FakeResponse(served["listing"])
        if url in served["zips"]:
            return FakeResponse(served["zips"][url])
        raise OSError("connection refused")

    monkeypatch.setattr("urllib.request.urlopen", urlopen)

    class Env:
        pass

    e = Env()
    e.home, e.cwd, e.served, e.requests, e.tmp = home, cwd, served, requests, tmp_path
    e.root = (tmp_path / "appdata" if WINDOWS else home / ".config") / "r2modmanPlus-local" / "Broforce"
    e.profile = e.root / "profiles" / "Default"
    return e


def bt_install(*args):
    return runner.invoke(app, ["install", *args])


def mods(profile: Path) -> list:
    return yaml.safe_load((profile / "mods.yml").read_text(encoding="utf-8"))


def entry(profile: Path, name: str) -> dict:
    found = [m for m in mods(profile) if m["name"] == name]
    assert len(found) == 1, found
    return found[0]


def tree(path: Path) -> dict:
    """Every file under path by relative path, with its bytes."""
    return {p.relative_to(path).as_posix(): p.read_bytes() for p in sorted(path.rglob("*")) if p.is_file()}


def write_props(folder: Path, broforce_path=None):
    body = f"<BroforcePath>{broforce_path}</BroforcePath>" if broforce_path is not None else "<LibPath>/libs</LibPath>"
    (folder / "LocalBroforcePath.props").write_text(
        f'<Project><PropertyGroup>{body}</PropertyGroup></Project>', encoding="utf-8")


def assert_manifest_entry(found: dict, owner: str, name: str, version: str, dependencies: list, online=True):
    assert list(found) == [
        "manifestVersion", "name", "authorName", "websiteUrl", "displayName", "description", "gameVersion",
        "networkMode", "packageType", "installMode", "installedAtTime", "loaders", "dependencies",
        "incompatibilities", "optionalDependencies", "versionNumber", "enabled", "onlineSource", "trustedPackage",
    ]
    major, minor, patch = (int(p) for p in version.split("."))
    assert found["manifestVersion"] == 1
    assert found["name"] == f"{owner}-{name}"
    assert found["authorName"] == owner
    assert found["websiteUrl"] == f"https://thunderstore.io/c/broforce/p/{owner}/{name}/"
    assert found["displayName"] == name
    assert found["description"] == f"{name} {version}: the description"
    assert found["gameVersion"] == "0"
    assert found["networkMode"] == "both"
    assert found["packageType"] == "other"
    assert found["installMode"] == "managed"
    assert isinstance(found["installedAtTime"], int)
    assert abs(found["installedAtTime"] - time.time() * 1000) < 60_000
    assert found["loaders"] == []
    assert found["dependencies"] == dependencies
    assert found["incompatibilities"] == []
    assert found["optionalDependencies"] == []
    assert found["versionNumber"] == {"major": major, "minor": minor, "patch": patch}
    assert found["enabled"] is True
    assert found["onlineSource"] is online
    assert found["trustedPackage"] is False


class TestFiles:
    def test_a_library_lands_under_mods_with_its_dependency_and_metadata(self, env):
        result = bt_install("RocketLib-RocketLib")
        assert result.exit_code == 0, result.output
        assert result.output.splitlines() == [
            str(env.profile), "installed UMM-UMM 1.0.0", "installed RocketLib-RocketLib 2.0.0"]

        lib = env.profile / "UMM" / "Mods" / "RocketLib-RocketLib"
        assert tree(lib) == {"RocketLib/RocketLib.dll": b"rocket2", "RocketLib/Info.json": b"{}", **META}
        assert [m["name"] for m in mods(env.profile)] == ["UMM-UMM", "RocketLib-RocketLib"]
        assert_manifest_entry(entry(env.profile, "RocketLib-RocketLib"), "RocketLib", "RocketLib", "2.0.0",
                              ["UMM-UMM-0.9.0"])
        assert_manifest_entry(entry(env.profile, "UMM-UMM"), "UMM", "UMM", "1.0.0", [])
        assert (env.profile / "_state" / "installation_state.yml").read_text() == "currentState: []\n"

    def test_umm_copies_its_tracked_files_to_the_profile_root_and_nothing_else(self, env):
        result = bt_install("UMM-UMM")
        assert result.exit_code == 0, result.output
        assert sorted(os.listdir(env.profile)) == [
            ".doorstop_version", "UMM", "_state", "doorstop_config.ini", "doorstop_libs", "mods.yml", "run_umm.sh",
            "winhttp.dll"]
        assert tree(env.profile / "UMM") == {"Core/UnityModManager.dll": b"umm", "Core/Config.xml": b"config"}
        assert (env.profile / "doorstop_libs" / "libdoorstop.so").read_bytes() == b"so"
        assert (env.profile / "winhttp.dll").read_bytes() == b"winhttp"

    def test_a_bro_lands_under_bromaker_storage_and_its_other_files_under_mods(self, env):
        result = bt_install("Author-CoolBro")
        assert result.exit_code == 0, result.output
        assert tree(env.profile / "UMM" / "BroMaker_Storage" / "Author-CoolBro") == {
            "CoolBro/CoolBro.dll": b"bro", "CoolBro/CoolBro.mod.json": b"{}"}
        assert tree(env.profile / "UMM" / "Mods" / "Author-CoolBro") == META

    def test_a_wardrobe_lands_under_dm_wardrobes_whatever_the_folder_case(self, env):
        result = bt_install("Author-Outfit")
        assert result.exit_code == 0, result.output
        assert tree(env.profile / "UMM" / "DM_Wardrobes" / "Author-Outfit") == {"Outfit/Outfit.fa.json": b"{}"}
        # A file outside every rule folder lands flat, as r2modman copies it by its base name
        assert tree(env.profile / "UMM" / "Mods" / "Author-Outfit") == {"notes.txt": b"notes", **META}
        assert tree(env.profile / "UMM" / "Mods" / "Gorzontrok-DresserMod") == {
            "DresserMod/DresserMod.dll": b"dresser", **META}

    def test_mods_yml_indents_sequences_as_r2modman_writes_it(self, env):
        assert bt_install("RocketLib-RocketLib").exit_code == 0
        text = (env.profile / "mods.yml").read_text(encoding="utf-8")
        assert text.startswith("- manifestVersion: 1\n  name: UMM-UMM\n")
        assert "  dependencies:\n    - UMM-UMM-0.9.0\n" in text
        assert "  versionNumber:\n    major: 2\n    minor: 0\n    patch: 0\n" in text

    def test_mods_yml_gets_the_mode_a_plain_write_gives(self, env, umask_022):
        assert bt_install("UMM-UMM").exit_code == 0
        assert (env.profile / "mods.yml").stat().st_mode & 0o777 == 0o644


class TestCache:
    def test_each_package_is_cached_with_an_online_marker(self, env):
        assert bt_install("RocketLib-RocketLib").exit_code == 0
        assert tree(env.root / "cache" / "RocketLib-RocketLib" / "2.0.0") == {
            "UMM/Mods/RocketLib/RocketLib.dll": b"rocket2", "UMM/Mods/RocketLib/Info.json": b"{}", **META}
        assert sorted(os.listdir(env.root / "cache")) == ["RocketLib-RocketLib", "UMM-UMM", "_state"]
        online = env.root / "cache" / "_state" / "online"
        assert sorted(os.listdir(online)) == ["RocketLib-RocketLib-2.0.0", "UMM-UMM-1.0.0"]
        assert (online / "UMM-UMM-1.0.0").read_bytes() == b""

    def test_an_existing_cache_folder_is_used_without_a_download(self, env):
        cached = env.root / "cache" / "UMM-UMM" / "1.0.0"
        (cached / "UMM" / "Core").mkdir(parents=True)
        (cached / "UMM" / "Core" / "UnityModManager.dll").write_bytes(b"local")
        del env.served["zips"][download_url("UMM-UMM", "1.0.0")]

        result = bt_install("UMM-UMM")
        assert result.exit_code == 0, result.output
        assert download_url("UMM-UMM", "1.0.0") not in env.requests
        assert (env.profile / "UMM" / "Core" / "UnityModManager.dll").read_bytes() == b"local"
        # With no marker, r2modman records the package as not from an online source
        assert not (env.root / "cache" / "_state" / "online" / "UMM-UMM-1.0.0").exists()
        assert entry(env.profile, "UMM-UMM")["onlineSource"] is False

    def test_a_failed_extraction_leaves_nothing_at_the_cache_path(self, env):
        env.served["zips"][download_url("RocketLib-RocketLib", "2.0.0")] = b"this is no zip"
        result = bt_install("RocketLib-RocketLib")
        assert result.exit_code == 1
        assert "Error:" in result.output
        assert os.listdir(env.root / "cache" / "RocketLib-RocketLib") == []
        assert not (env.root / "cache" / "_state" / "online" / "RocketLib-RocketLib-2.0.0").exists()
        assert not env.profile.exists()

    def test_a_cache_folder_gets_the_mode_a_plain_mkdir_gives(self, env, umask_022):
        assert bt_install("UMM-UMM").exit_code == 0
        assert (env.root / "cache" / "UMM-UMM" / "1.0.0").stat().st_mode & 0o777 == 0o755


class TestResolving:
    def test_dependencies_come_at_their_latest_versions_recursively_whatever_the_pin(self, env):
        result = bt_install("Author-CoolBro")
        assert result.exit_code == 0, result.output
        assert result.output.splitlines()[1:] == [
            "installed UMM-UMM 1.0.0", "installed RocketLib-RocketLib 2.0.0", "installed BroMaker-BroMaker 3.0.0",
            "installed Author-CoolBro 1.0.0"]
        assert entry(env.profile, "RocketLib-RocketLib")["versionNumber"] == {"major": 2, "minor": 0, "patch": 0}

    def test_a_dependency_mods_yml_lists_is_skipped(self, env):
        env.profile.mkdir(parents=True)
        listed = {"manifestVersion": 1, "name": "UMM-UMM", "versionNumber": {"major": 0, "minor": 5, "patch": 0},
                  "enabled": True}
        (env.profile / "mods.yml").write_text(yaml.safe_dump([listed]), encoding="utf-8")

        result = bt_install("RocketLib-RocketLib")
        assert result.exit_code == 0, result.output
        assert result.output.splitlines()[1:] == ["installed RocketLib-RocketLib 2.0.0"]
        assert mods(env.profile)[0] == listed
        assert not (env.root / "cache" / "UMM-UMM").exists()

    def test_a_deprecated_dependency_resolves(self, env):
        result = bt_install("Author-Outfit")
        assert result.exit_code == 0, result.output
        assert "installed Gorzontrok-DresserMod 1.0.0" in result.output.splitlines()

    def test_version_installs_that_version(self, env):
        result = bt_install("RocketLib-RocketLib", "--version", "1.0.0")
        assert result.exit_code == 0, result.output
        assert entry(env.profile, "RocketLib-RocketLib")["versionNumber"] == {"major": 1, "minor": 0, "patch": 0}

    @pytest.mark.parametrize("args", [["Nobody-Nothing"], ["RocketLib-RocketLib", "--version", "9.9.9"]])
    def test_an_unknown_package_or_version_names_bt_search_and_writes_nothing(self, env, args):
        result = bt_install(*args)
        assert result.exit_code == 1
        assert "Error:" in result.output
        assert "bt search" in result.output
        assert not (env.home / ".config").exists()
        assert not [u for u in env.requests if u != thunderstore.COMMUNITY_LISTING_URL]

    def test_an_unreachable_thunderstore_is_an_error_line(self, env):
        env.served["listing"] = None
        result = bt_install("RocketLib-RocketLib")
        assert result.exit_code == 1
        assert result.output.startswith("Error: Could not fetch the Thunderstore package list")
        assert "Traceback" not in result.output
        assert not (env.home / ".config").exists()

    def test_a_failed_download_is_an_error_line_and_leaves_no_profile(self, env):
        del env.served["zips"][download_url("RocketLib-RocketLib", "2.0.0")]
        result = bt_install("RocketLib-RocketLib")
        assert result.exit_code == 1
        assert f"Error: {download_url('RocketLib-RocketLib', '2.0.0')}" in result.output
        assert not env.profile.exists()


class TestProfile:
    def other_root_profile(self, env, name="Custom"):
        profile = env.tmp / "elsewhere" / "r2" / "profiles" / name
        profile.mkdir(parents=True)
        return profile

    def test_profile_names_the_profile_under_the_standard_root(self, env):
        result = bt_install("UMM-UMM", "--profile", "Work")
        assert result.exit_code == 0, result.output
        work = env.root / "profiles" / "Work"
        assert result.output.splitlines()[0] == str(work)
        assert (work / "winhttp.dll").exists()
        assert not env.profile.exists()

    def test_profile_with_a_broforce_path_profile_keeps_its_root(self, env):
        custom = self.other_root_profile(env)
        other = custom.parent / "Other"
        other.mkdir()
        write_props(env.cwd, f"{custom}/UMM")
        result = bt_install("UMM-UMM", "--profile", "Other")
        assert result.exit_code == 0, result.output
        assert result.output.splitlines()[0] == str(other)
        assert (other / "winhttp.dll").exists()

    @pytest.mark.parametrize("form", ["backslash", "trailing"])
    def test_a_broforce_path_naming_a_profile_picks_it_and_its_root(self, env, form):
        custom = self.other_root_profile(env)
        umm = f"{custom}/UMM"
        write_props(env.cwd, umm.replace("/", "\\") if form == "backslash" else umm + "/")
        result = bt_install("UMM-UMM")
        assert result.exit_code == 0, result.output
        assert result.output.splitlines()[0] == str(custom)
        assert (custom / "winhttp.dll").exists()
        assert (custom.parent.parent / "cache" / "UMM-UMM" / "1.0.0").is_dir()
        assert not (env.home / ".config").exists()

    def test_props_that_set_no_broforce_path_mean_default(self, env):
        write_props(env.cwd)
        result = bt_install("UMM-UMM")
        assert result.exit_code == 0, result.output
        assert result.output.splitlines()[0] == str(env.profile)
        assert (env.profile / "winhttp.dll").exists()

    def test_no_props_means_default_and_creates_the_missing_profile(self, env):
        assert not env.root.exists()
        result = bt_install("UMM-UMM")
        assert result.exit_code == 0, result.output
        assert result.output.splitlines()[0] == str(env.profile)
        assert (env.profile / "mods.yml").exists()

    def test_a_broforce_path_outside_any_profile_names_the_flag(self, env):
        write_props(env.cwd, str(env.tmp / "steam" / "Broforce"))
        result = bt_install("UMM-UMM")
        assert result.exit_code == 1
        assert "Error:" in result.output and "--profile" in result.output
        assert not (env.home / ".config").exists()
        assert env.requests == []

    def test_a_missing_profile_under_another_root_names_the_path(self, env):
        missing = env.tmp / "elsewhere" / "r2" / "profiles" / "Gone"
        write_props(env.cwd, f"{missing}/UMM")
        result = bt_install("UMM-UMM")
        assert result.exit_code == 1
        assert f"Error: Profile folder {missing} does not exist" in result.output
        assert not (env.tmp / "elsewhere").exists()
        assert env.requests == []

    def test_xdg_config_home_moves_the_standard_root(self, env, monkeypatch):
        monkeypatch.setattr(r2modman, "is_windows", lambda: False)
        xdg = env.tmp / "xdg"
        monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
        result = bt_install("UMM-UMM")
        assert result.exit_code == 0, result.output
        profile = xdg / "r2modmanPlus-local" / "Broforce" / "profiles" / "Default"
        assert result.output.splitlines()[0] == str(profile)
        assert (profile / "winhttp.dll").exists()
        assert not (env.home / ".config").exists()

    def test_only_a_flatpak_r2modman_puts_the_default_profile_in_its_data_folder(self, env, monkeypatch):
        monkeypatch.setattr(r2modman, "is_windows", lambda: False)
        (env.home / ".var" / "app" / r2modman.FLATPAK_APP_ID).mkdir(parents=True)
        result = bt_install("UMM-UMM")
        assert result.exit_code == 0, result.output
        profile = flatpak_root(env.home) / "profiles" / "Default"
        assert result.output.splitlines()[0] == str(profile)
        assert (profile / "winhttp.dll").exists()
        assert (flatpak_root(env.home) / "cache" / "UMM-UMM" / "1.0.0").is_dir()
        assert not (env.home / ".config").exists()


def flatpak_root(home: Path) -> Path:
    return home / ".var" / "app" / r2modman.FLATPAK_APP_ID / "config" / "r2modmanPlus-local" / "Broforce"


class TestStandardRoot:
    @pytest.fixture
    def home(self, tmp_path, monkeypatch):
        home = tmp_path / "home"
        home.mkdir()
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setenv("USERPROFILE", str(home))
        monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
        monkeypatch.setattr(r2modman, "is_windows", lambda: False)
        return home

    @staticmethod
    def native(config: Path) -> Path:
        (config / "r2modmanPlus-local").mkdir(parents=True)
        return config / "r2modmanPlus-local" / "Broforce"

    @staticmethod
    def flatpak(home: Path) -> Path:
        (home / ".var" / "app" / r2modman.FLATPAK_APP_ID).mkdir(parents=True)
        return flatpak_root(home)

    def test_the_native_folder_when_it_exists(self, home):
        native = self.native(home / ".config")
        assert r2modman.standard_root() == native

    def test_the_flatpak_folder_when_only_the_flatpak_app_folder_exists(self, home):
        flatpak = self.flatpak(home)
        assert r2modman.standard_root() == flatpak

    def test_the_native_folder_when_both_exist(self, home):
        native = self.native(home / ".config")
        self.flatpak(home)
        assert r2modman.standard_root() == native

    def test_the_native_folder_when_neither_exists(self, home):
        assert r2modman.standard_root() == home / ".config" / "r2modmanPlus-local" / "Broforce"
        assert not (home / ".config").exists()

    def test_xdg_config_home_holding_the_native_folder(self, home, tmp_path, monkeypatch):
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
        native = self.native(tmp_path / "xdg")
        self.flatpak(home)
        assert r2modman.standard_root() == native

    def test_xdg_config_home_without_the_native_folder_and_a_flatpak_app_folder_under_home(
            self, home, tmp_path, monkeypatch):
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
        self.native(home / ".config")
        flatpak = self.flatpak(home)
        assert r2modman.standard_root() == flatpak


class TestReinstall:
    def test_another_version_leaves_one_entry_and_no_old_file(self, env):
        assert bt_install("RocketLib-RocketLib", "--version", "1.0.0").exit_code == 0
        lib = env.profile / "UMM" / "Mods" / "RocketLib-RocketLib"
        assert (lib / "RocketLib" / "Old.txt").exists()

        result = bt_install("RocketLib-RocketLib")
        assert result.exit_code == 0, result.output
        assert result.output.splitlines()[1:] == ["installed RocketLib-RocketLib 2.0.0"]
        assert [m["name"] for m in mods(env.profile)] == ["UMM-UMM", "RocketLib-RocketLib"]
        assert entry(env.profile, "RocketLib-RocketLib")["versionNumber"] == {"major": 2, "minor": 0, "patch": 0}
        assert tree(lib) == {"RocketLib/RocketLib.dll": b"rocket2", "RocketLib/Info.json": b"{}", **META}

    def test_a_failed_download_on_reinstall_leaves_the_profile_unchanged(self, env):
        assert bt_install("RocketLib-RocketLib", "--version", "1.0.0").exit_code == 0
        before = tree(env.profile)
        del env.served["zips"][download_url("RocketLib-RocketLib", "2.0.0")]

        result = bt_install("RocketLib-RocketLib")
        assert result.exit_code == 1
        assert "Error:" in result.output
        assert tree(env.profile) == before

    def test_an_entry_bt_did_not_write_stays(self, env):
        env.profile.mkdir(parents=True)
        foreign = {"manifestVersion": 2, "name": "Local-Import", "authorName": "Local", "custom": "kept",
                   "versionNumber": {"major": 0, "minor": 1, "patch": 0}, "enabled": True}
        (env.profile / "mods.yml").write_text(yaml.safe_dump([foreign]), encoding="utf-8")
        (env.profile / "UMM" / "Mods" / "Local-Import").mkdir(parents=True)
        (env.profile / "UMM" / "Mods" / "Local-Import" / "Local.dll").write_bytes(b"local")

        assert bt_install("RocketLib-RocketLib").exit_code == 0
        assert mods(env.profile)[0] == foreign
        assert [m["name"] for m in mods(env.profile)] == ["Local-Import", "UMM-UMM", "RocketLib-RocketLib"]
        assert (env.profile / "UMM" / "Mods" / "Local-Import" / "Local.dll").read_bytes() == b"local"

    def test_a_disabled_mod_stays_disabled_and_in_place_on_reinstall(self, env):
        assert bt_install("RocketLib-RocketLib", "--version", "1.0.0").exit_code == 0
        listed = mods(env.profile)
        listed[1]["enabled"] = False
        listed.append({"manifestVersion": 1, "name": "Local-Last", "enabled": True,
                       "versionNumber": {"major": 1, "minor": 0, "patch": 0}})
        (env.profile / "mods.yml").write_text(yaml.safe_dump(listed), encoding="utf-8")

        assert bt_install("RocketLib-RocketLib").exit_code == 0
        assert [m["name"] for m in mods(env.profile)] == ["UMM-UMM", "RocketLib-RocketLib", "Local-Last"]
        assert entry(env.profile, "RocketLib-RocketLib")["enabled"] is False
        assert sorted(tree(env.profile / "UMM" / "Mods" / "RocketLib-RocketLib")) == [
            "README.md.old", "RocketLib/Info.json.old", "RocketLib/RocketLib.dll.old", "icon.png.old",
            "manifest.json.old"]

    def test_a_disabled_umm_stays_disabled_with_its_files_not_renamed(self, env):
        assert bt_install("UMM-UMM").exit_code == 0
        listed = mods(env.profile)
        listed[0]["enabled"] = False
        (env.profile / "mods.yml").write_text(yaml.safe_dump(listed), encoding="utf-8")

        assert bt_install("UMM-UMM").exit_code == 0
        assert entry(env.profile, "UMM-UMM")["enabled"] is False
        assert tree(env.profile / "UMM") == {"Core/UnityModManager.dll": b"umm", "Core/Config.xml": b"config"}
        assert (env.profile / "winhttp.dll").read_bytes() == b"winhttp"
        assert not [p for p in env.profile.rglob("*.old")]
