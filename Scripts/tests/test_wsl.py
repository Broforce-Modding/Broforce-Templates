"""Under WSL (Linux Python, Windows' MSBuild): BroforcePath in Windows form, and Windows r2modman's folder."""
import errno
import json
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from broforce_tools import doctor, paths, r2modman, umm_log
from broforce_tools.cli import app
from broforce_tools.config import get_release_dir, load_config
from broforce_tools.paths import get_repos_parent, get_templates_dir
from broforce_tools.project import build_path, detect_current_repo, get_repos_to_search, local_path
from broforce_tools.templates import WINDOWS_STEAM_BROFORCE, resolve_build_props
from conftest import WINDOWS
from test_config import answers  # noqa: F401

pytestmark = pytest.mark.skipif(WINDOWS, reason="WSL runs Linux Python")

runner = CliRunner()

WINDOWS_ROOT = "C:/Users/Alex/AppData/Roaming/r2modmanPlus-local/Broforce"


def cmd_output(args, text: str) -> bytes:
    """text as cmd.exe writes it to a pipe: UTF-16-LE with /u, else the console's code page 437."""
    return text.encode("utf-16-le") if "/u" in args else text.encode("cp437", errors="replace")


@pytest.fixture
def wsl(tmp_path, monkeypatch):
    """WSL detected, drives mounted under tmp_path/mnt, %APPDATA% read through a faked cmd.exe."""
    proc_version = tmp_path / "proc_version"
    proc_version.write_text("Linux version 5.15.167.4-microsoft-standard-WSL2\n")
    monkeypatch.setattr("broforce_tools.paths.PROC_VERSION", str(proc_version))
    mount = tmp_path / "mnt"
    monkeypatch.setattr("broforce_tools.project.WSL_MOUNT", str(mount))
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("BroforcePath", raising=False)
    cwd = tmp_path / "work"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    r2modman.wsl_windows_env.cache_clear()
    calls = []

    windows_env = {"APPDATA": "C:\\Users\\Alex\\AppData\\Roaming", "USERPROFILE": "C:\\Users\\Alex"}

    real_run = subprocess.run

    def fake_run(args, **kwargs):
        if not str(args[0]).endswith("cmd.exe"):
            return real_run(args, **kwargs)
        calls.append(args)
        name = args[-1].removeprefix("echo %").removesuffix("%")
        value = windows_env.get(name, args[-1].removeprefix("echo "))
        return subprocess.CompletedProcess(args, 0, cmd_output(args, f"{value}\r\n"), b"")

    monkeypatch.setattr(r2modman.subprocess, "run", fake_run)

    class World:
        pass

    w = World()
    w.mount, w.home, w.cwd, w.calls, w.tmp = mount, home, cwd, calls, tmp_path
    w.root = mount / "c" / "Users" / "Alex" / "AppData" / "Roaming" / "r2modmanPlus-local" / "Broforce"
    yield w
    r2modman.wsl_windows_env.cache_clear()


def write_props(folder: Path, broforce_path: str) -> None:
    (folder / "LocalBroforcePath.props").write_text(
        f"<Project><PropertyGroup><BroforcePath>{broforce_path}</BroforcePath></PropertyGroup></Project>",
        encoding="utf-8")


class TestLocalPath:
    @pytest.mark.parametrize("path", ["C:/Users/Alex/UMM", "C:\\Users\\Alex\\UMM", "c:/Users/Alex/UMM"])
    def test_a_windows_drive_path_is_its_mount_form(self, wsl, path):
        assert local_path(path) == f"{wsl.mount}/c/Users/Alex/UMM"

    def test_a_linux_path_is_unchanged(self, wsl):
        assert local_path("/home/alex/UMM") == "/home/alex/UMM"

    def test_unchanged_outside_wsl(self, tmp_path, monkeypatch):
        (tmp_path / "proc_version").write_text("Linux version 6.18.59 (nixbld@localhost)\n")
        monkeypatch.setattr("broforce_tools.paths.PROC_VERSION", str(tmp_path / "proc_version"))
        assert local_path("C:/Users/Alex/UMM") == "C:/Users/Alex/UMM"
        assert build_path("/mnt/c/Users/Alex/UMM") == "/mnt/c/Users/Alex/UMM"

    def test_build_path_turns_a_mount_path_back_into_the_drive_form(self, wsl):
        assert build_path(f"{wsl.mount}/d/Games/UMM") == "D:/Games/UMM"


class TestStandardRoot:
    def test_is_windows_r2modmans_folder(self, wsl):
        assert r2modman.standard_root() == wsl.root
        assert wsl.calls and wsl.calls[0][-1] == "echo %APPDATA%"

    @pytest.mark.parametrize("failure", ["exec", "exit", "unexpanded"])
    def test_falls_back_to_wsls_own_folder_without_interop(self, wsl, monkeypatch, failure):
        def run(args, **kwargs):
            if failure == "exec":
                raise OSError(8, "Exec format error")
            if failure == "exit":
                return subprocess.CompletedProcess(args, 1, b"", b"")
            return subprocess.CompletedProcess(args, 0, cmd_output(args, "%APPDATA%\r\n"), b"")

        monkeypatch.setattr(r2modman.subprocess, "run", run)
        assert r2modman.standard_root() == wsl.home / ".config" / "r2modmanPlus-local" / "Broforce"


class TestInstallProfile:
    @pytest.mark.parametrize("slashes", ["/", "\\"])
    def test_a_windows_form_broforce_path_names_its_profile(self, wsl, slashes):
        profile = wsl.root / "profiles" / "Work"
        profile.mkdir(parents=True)
        write_props(wsl.cwd, f"{WINDOWS_ROOT}/profiles/Work/UMM".replace("/", slashes))
        target = r2modman.select_profile(str(wsl.cwd), None)
        assert target.path == profile

    def test_no_broforce_path_means_windows_r2modmans_default_profile(self, wsl):
        assert r2modman.select_profile(str(wsl.cwd), None).path == wsl.root / "profiles" / "Default"


class TestLog:
    def test_a_windows_form_broforce_path_is_read_through_the_mount(self, wsl):
        umm = wsl.root / "profiles" / "Default" / "UMM"
        (umm / "Core").mkdir(parents=True)
        (umm / "Core" / "Log.txt").write_text("[MyMod] hello\n")
        write_props(wsl.cwd, f"{WINDOWS_ROOT}/profiles/Default/UMM".replace("/", "\\"))
        assert umm_log.log_path(str(wsl.cwd), None) == umm / "Core" / "Log.txt"
        result = runner.invoke(app, ["log"])
        assert result.exit_code == 0, result.output
        assert "[MyMod] hello" in result.output

    def test_a_windows_form_game_folder_reads_the_log_beside_its_managed_unity_mod_manager(self, wsl):
        umm = wsl.mount / "d" / "SteamLibrary" / "steamapps" / "common" / "Broforce" / "Broforce_beta_Data" / \
            "Managed" / "UnityModManager"
        umm.mkdir(parents=True)
        (umm / "UnityModManager.dll").write_bytes(b"")
        (umm / "Log.txt").write_text("[MyMod] game folder\n")
        write_props(wsl.cwd, "D:\\SteamLibrary\\steamapps\\common\\Broforce")
        assert umm_log.log_path(str(wsl.cwd), None) == umm / "Log.txt"
        result = runner.invoke(app, ["log"])
        assert result.exit_code == 0, result.output
        assert "[MyMod] game folder" in result.output

    def test_a_windows_form_profile_without_unity_mod_manager_names_installing_it(self, wsl):
        core = wsl.root / "profiles" / "Default" / "UMM" / "Core"
        core.parent.mkdir(parents=True)
        write_props(wsl.cwd, f"{WINDOWS_ROOT}/profiles/Default/UMM")
        result = runner.invoke(app, ["log"])
        assert result.exit_code == 1
        assert result.stdout.splitlines() == [
            f"Error: no UMM log at {core / 'Log.txt'}; that profile has no Unity Mod Manager "
            f"({core / 'UnityModManager.dll'} does not exist): bt install UMM-UMM"]


class TestFollowLog:
    def test_an_open_refused_while_windows_recreates_the_log_is_waited_for(self, wsl, monkeypatch):
        umm = wsl.root / "profiles" / "Default" / "UMM"
        log = umm / "Core" / "Log.txt"
        log.parent.mkdir(parents=True)
        log.write_text("[A] old\n")
        write_props(wsl.cwd, f"{WINDOWS_ROOT}/profiles/Default/UMM")
        real_open = umm_log.open_shared
        refused = []

        def open_shared(path):
            if refused:
                refused.pop()
                raise PermissionError(errno.EACCES, "Permission denied", str(path))
            return real_open(path)

        steps = [lambda: refused.append(True), lambda: log.write_text("[A] new\n")]

        def poll_wait(seconds):
            if not steps:
                raise KeyboardInterrupt
            steps.pop(0)()

        monkeypatch.setattr(umm_log, "open_shared", open_shared)
        monkeypatch.setattr(umm_log, "poll_wait", poll_wait)
        result = runner.invoke(app, ["log", "-f"])
        assert result.exit_code == 0, result.output
        assert result.stdout.splitlines() == ["[A] old", "[A] new"]


class TestInitRepoProps:
    def test_the_default_profile_is_written_in_drive_form(self, wsl, monkeypatch):
        (wsl.root / "profiles" / "Default" / "UMM").mkdir(parents=True)
        monkeypatch.setenv("BROFORCE_CONFIG_DIR", str(wsl.tmp / "config"))
        monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(Path(__file__).parent.parent.parent))
        repo = wsl.tmp / "repos" / "NewRepo"
        result = runner.invoke(app, ["init-repo", str(repo)])
        assert result.exit_code == 0, result.output
        assert f"<BroforcePath>{WINDOWS_ROOT}/profiles/Default/UMM</BroforcePath>" in \
            (repo / "LocalBroforcePath.props").read_text()

    @pytest.mark.parametrize("given", ["C:\\Games\\UMM", "C:/Games/UMM"])
    def test_a_windows_form_game_path_is_kept(self, wsl, monkeypatch, given):
        monkeypatch.setenv("BROFORCE_CONFIG_DIR", str(wsl.tmp / "config"))
        monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(Path(__file__).parent.parent.parent))
        repo = wsl.tmp / "repos" / "NewRepo"
        result = runner.invoke(app, ["init-repo", str(repo), "--game-path", given])
        assert result.exit_code == 0, result.output
        assert "<BroforcePath>C:/Games/UMM</BroforcePath>" in (repo / "LocalBroforcePath.props").read_text()


class TestResolverFollowsWindowsMsbuild:
    def test_the_default_broforce_path_is_windows_steams(self, wsl):
        write_props(wsl.cwd, "")
        build = resolve_build_props(str(wsl.cwd))
        assert not build.is_set_by_props("BroforcePath")
        assert build.get("BroforcePath") == WINDOWS_STEAM_BROFORCE

    def test_doctor_checks_the_default_through_the_mount(self, wsl):
        game = wsl.mount / "c" / "Program Files (x86)" / "Steam" / "steamapps" / "common" / "Broforce"
        (game / "Mods").mkdir(parents=True)
        write_props(wsl.cwd, "")
        check = doctor._broforce_path_check(resolve_build_props(str(wsl.cwd)), str(wsl.cwd))
        assert (check.status, check.message) == (doctor.PASS, WINDOWS_STEAM_BROFORCE)

    def test_os_is_windows_nt_and_exists_reads_a_drive_path_through_the_mount(self, wsl):
        (wsl.mount / "d" / "Games").mkdir(parents=True)
        (wsl.cwd / "LocalBroforcePath.props").write_text(
            "<Project><PropertyGroup>"
            "<Platform Condition=\"'$(OS)' == 'Windows_NT'\">windows</Platform>"
            "<Found Condition=\"Exists('D:\\Games')\">yes</Found>"
            "</PropertyGroup></Project>", encoding="utf-8")
        build = resolve_build_props(str(wsl.cwd))
        assert (build.get("Platform"), build.get("Found")) == ("windows", "yes")


class TestProfileCase:
    @pytest.mark.parametrize("form", ["drive", "mount"])
    def test_a_windows_path_names_its_profile_in_any_case(self, wsl, form):
        (wsl.mount / "c" / "r2" / "profiles" / "Delta" / "UMM").mkdir(parents=True)
        given = "C:\\r2\\PROFILES\\Delta\\umm" if form == "drive" else f"{wsl.mount}/c/r2/PROFILES/Delta/umm"
        write_props(wsl.cwd, given)
        target = r2modman.select_profile(str(wsl.cwd), None)
        assert target.path == wsl.mount / "c" / "r2" / "profiles" / "Delta"

    def test_a_linux_path_keeps_its_case(self, wsl):
        assert r2modman.profile_in(str(wsl.home / "r2" / "PROFILES" / "Delta" / "umm")) is None

    def test_a_missing_profile_under_the_standard_root_in_another_case_is_created(self, wsl):
        wsl.root.mkdir(parents=True)
        write_props(wsl.cwd, "c:/users/alex/appdata/roaming/r2modmanPlus-local/broforce/profiles/New/UMM")
        assert r2modman.select_profile(str(wsl.cwd), None).name == "New"


class TestPlayerLog:
    def test_is_the_windows_games_output_log(self, wsl):
        assert umm_log.player_log_paths() == [
            ("Unity player log",
             wsl.mount / "c" / "Users" / "Alex" / "AppData" / "LocalLow" / "Free Lives" / "Broforce" / "output_log.txt")]

    def test_a_non_ascii_user_folder_is_read_intact(self, wsl, monkeypatch):
        user = "C:\\Users\\José Ñandú 日本"
        monkeypatch.setattr(r2modman.subprocess, "run", lambda args, **kwargs: subprocess.CompletedProcess(
            args, 0, cmd_output(args, f"{user}\r\n"), b""))
        assert umm_log.player_log_paths()[0][1] == wsl.mount / "c" / "Users" / "José Ñandú 日本" / "AppData" / \
            "LocalLow" / "Free Lives" / "Broforce" / "output_log.txt"

    def test_without_interop_is_wsls_own(self, wsl, monkeypatch):
        monkeypatch.setattr(r2modman.subprocess, "run", lambda args, **kwargs: subprocess.CompletedProcess(args, 1, b"", b""))
        assert [label for label, _ in umm_log.player_log_paths()] == [
            "Unity player log (native)", "Unity player log (Proton)"]


class TestConfigPaths:
    @pytest.fixture
    def config_dir(self, wsl, monkeypatch):
        monkeypatch.setenv("BROFORCE_CONFIG_DIR", str(wsl.tmp / "config"))
        monkeypatch.delenv("BROFORCE_REPOS_PARENT", raising=False)

    @pytest.mark.parametrize("key", ["repos_parent", "release_dir", "templates_dir"])
    @pytest.mark.parametrize("given", ["C:\\bt\\winrepos", "C:/bt/winrepos"])
    def test_set_stores_a_windows_form_path_in_its_mount_form(self, wsl, config_dir, key, given):
        result = runner.invoke(app, ["config", "set", key, given])
        assert result.exit_code == 0, result.output
        assert load_config()[key] == str(wsl.mount / "c" / "bt" / "winrepos")

    def test_stored_windows_form_paths_are_read_through_the_mount(self, wsl, config_dir, monkeypatch):
        winrepos = wsl.mount / "c" / "bt" / "winrepos"
        (winrepos / "Broforce-Templates" / "Mod Template").mkdir(parents=True)
        config = wsl.tmp / "config"
        config.mkdir()
        (config / "config.json").write_text(
            '{"repos_parent": "C:\\\\bt\\\\winrepos", "release_dir": "C:/bt/releases"}', encoding="utf-8")
        monkeypatch.delenv("BROFORCE_TEMPLATES_DIR", raising=False)
        monkeypatch.setattr(paths, "_get_script_dir", lambda: wsl.tmp / "no-checkout" / "src" / "pkg")
        assert get_repos_parent() == winrepos
        assert get_templates_dir() == winrepos / "Broforce-Templates"
        assert get_release_dir() == str(wsl.mount / "c" / "bt" / "releases")
        (config / "config.json").write_text('{"templates_dir": "C:/bt/winrepos/Broforce-Templates"}', encoding="utf-8")
        assert get_templates_dir() == winrepos / "Broforce-Templates"
        monkeypatch.setenv("BROFORCE_REPOS_PARENT", "C:\\bt\\winrepos")
        assert get_repos_parent() == winrepos

    def test_a_windows_form_repos_entry_is_its_mount_path(self, wsl, config_dir, monkeypatch):
        other = wsl.mount / "c" / "Users" / "YourName" / "OtherMods"
        (other / "Sub").mkdir(parents=True)
        (wsl.tmp / "repos").mkdir()
        config = wsl.tmp / "config"
        config.mkdir()
        (config / "config.json").write_text(json.dumps(
            {"repos_parent": str(wsl.tmp / "repos"), "repos": ["C:/Users/YourName/OtherMods"]}), encoding="utf-8")
        monkeypatch.chdir(other / "Sub")
        assert detect_current_repo(str(wsl.tmp / "repos")) == str(other)
        assert get_repos_to_search(str(wsl.tmp / "repos"), use_all_repos=True)[0] == [str(other)]
        assert doctor._registered_check(str(other), str(wsl.tmp / "repos")).status == doctor.PASS
        assert "already in configured repos" in runner.invoke(app, ["config", "add-repo", str(other)]).output
        result = runner.invoke(app, ["config", "remove-repo", str(other)])
        assert result.exit_code == 0, result.output
        assert load_config()["repos"] == []

    @pytest.mark.parametrize("given", ["C:\\bt\\repos\\Foo", "Foo"])
    def test_a_windows_form_entry_inside_repos_parent_matches_its_name_and_path(self, wsl, config_dir, given):
        (wsl.mount / "c" / "bt" / "repos" / "Foo").mkdir(parents=True)
        config = wsl.tmp / "config"
        config.mkdir()
        (config / "config.json").write_text(json.dumps(
            {"repos_parent": "C:/bt/repos", "repos": ["C:/bt/repos/Foo"]}), encoding="utf-8")
        assert "already in configured repos" in runner.invoke(app, ["config", "add-repo", given]).output
        result = runner.invoke(app, ["config", "remove-repo", given])
        assert result.exit_code == 0, result.output
        assert load_config()["repos"] == []

    def test_remove_repo_takes_a_windows_form_path(self, wsl, config_dir):
        elsewhere = wsl.mount / "c" / "bt" / "Elsewhere"
        elsewhere.mkdir(parents=True)
        assert runner.invoke(app, ["config", "set", "repos_parent", str(wsl.tmp / "repos")]).exit_code == 0
        assert runner.invoke(app, ["config", "add-repo", str(elsewhere)]).exit_code == 0
        result = runner.invoke(app, ["config", "remove-repo", "C:\\bt\\Elsewhere"])
        assert result.exit_code == 0, result.output
        assert load_config()["repos"] == []

    def test_init_offers_the_repos_in_a_windows_form_repos_parent(self, wsl, config_dir, answers):
        (wsl.mount / "c" / "bt" / "winrepos" / "RepoA").mkdir(parents=True)
        answers[:] = [("text", "C:\\bt\\winrepos"), ("checkbox", ["RepoA"]), ("text", ""), ("text", ""),
                      ("text", "")]
        result = runner.invoke(app, ["config", "init"])
        assert result.exit_code == 0, result.output
        assert load_config()["repos"] == ["RepoA"]

    def test_add_repo_takes_a_windows_form_path(self, wsl, config_dir):
        (wsl.mount / "c" / "bt" / "Elsewhere").mkdir(parents=True)
        assert runner.invoke(app, ["config", "set", "repos_parent", str(wsl.tmp / "repos")]).exit_code == 0
        result = runner.invoke(app, ["config", "add-repo", "C:\\bt\\Elsewhere"])
        assert result.exit_code == 0, result.output
        assert load_config()["repos"] == [str(wsl.mount / "c" / "bt" / "Elsewhere")]

    def test_init_repo_reads_a_windows_form_lib_path_through_the_mount(self, wsl, config_dir, monkeypatch):
        monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(Path(__file__).parent.parent.parent))
        (wsl.mount / "c" / "bt" / "mylibs").mkdir(parents=True)
        (wsl.mount / "c" / "bt" / "BroforceGlobal.props").write_text(
            "<Project><PropertyGroup><LibPath>C:\\bt\\mylibs</LibPath></PropertyGroup></Project>", encoding="utf-8")
        result = runner.invoke(app, ["init-repo", "C:\\bt\\NewRepo", "--game-path", "C:/Games/UMM"])
        assert result.exit_code == 0, result.output
        assert "LibPath" not in result.output

    def test_init_repo_sets_up_a_windows_form_folder_through_the_mount(self, wsl, config_dir, monkeypatch):
        monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(Path(__file__).parent.parent.parent))
        result = runner.invoke(app, ["init-repo", "C:\\bt\\NewRepo", "--game-path", "C:/Games/UMM"])
        assert result.exit_code == 0, result.output
        assert (wsl.mount / "c" / "bt" / "NewRepo" / "Scripts" / "BroforceModBuild.targets").is_file()
