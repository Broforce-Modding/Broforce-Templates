"""bt with no command: the menu's entries reach their commands' functions with the answered arguments."""
import pytest
from typer.testing import CliRunner

from broforce_tools import cli, prompts, umm_log
from broforce_tools.cli import app

runner = CliRunner()

MENU = "What would you like to do?"


class Answer:
    def __init__(self, value):
        self.value = value

    def ask(self):
        return self.value


@pytest.fixture
def menu(bt_env, monkeypatch):
    """Answers the menu's prompts in order from a script of (kind, answer), recording each prompt asked."""
    asked = []
    script = []

    def prompt(kind):
        def ask(message, *args, **kwargs):
            asked.append((kind, message, kwargs.get("choices", args[0] if args else None)))
            expected, answer = script.pop(0)
            assert expected == kind, f"{message!r} was a {kind}, the script expected a {expected}"
            return Answer(answer)
        return ask

    monkeypatch.setattr(prompts, "has_terminal", lambda: True)
    for kind in ("select", "text", "confirm", "autocomplete"):
        monkeypatch.setattr(f"questionary.{kind}", prompt(kind))

    def run(*answers):
        script[:] = list(answers)
        result = runner.invoke(app, [])
        assert not script, f"unanswered: {script}\n{result.output}"
        return result

    run.asked = asked
    return run


@pytest.fixture
def record(monkeypatch):
    """Replaces cli's function for a command with one recording its keyword arguments."""
    calls = []

    def patch(attr):
        monkeypatch.setattr(cli, attr, lambda **kwargs: calls.append(kwargs))
        return calls
    return patch


def command_callback(name):
    return next(c.callback for c in app.registered_commands if (c.name or c.callback.__name__) == name)


@pytest.mark.parametrize("command, attr", [
    ("init-repo", "init_repo"), ("doctor", "doctor_cmd"), ("update-build-files", "update_build_files"),
    ("list", "list_projects"), ("search", "search"), ("install", "install"), ("log", "log_cmd"),
])
def test_each_new_entry_is_its_commands_function(command, attr):
    assert command_callback(command) is getattr(cli, attr)


def test_menu_shortcut_keys_are_unique_and_follow_the_groups(menu):
    menu(("select", None))
    _, _, choices = menu.asked[0]
    keys = [c.shortcut_key for c in choices]
    assert len(set(keys)) == len(keys)
    assert [c.value for c in choices] == [
        "init-repo", "doctor", "update-build-files",
        "create", "list", "init", "package", "unreleased", "changelog",
        "search", "install", "deps", "log", "config", "help",
    ]


def test_doctor(menu, record):
    calls = record("doctor_cmd")
    result = menu(("select", "doctor"))
    assert result.exit_code == 0, result.output
    assert calls == [{"json_output": False}]


def test_list(menu, record):
    calls = record("list_projects")
    result = menu(("select", "list"))
    assert result.exit_code == 0, result.output
    assert calls == [{"all_repos": False, "json_output": False}]


class TestInitRepo:
    def test_answered_folder(self, menu, record, tmp_path):
        calls = record("init_repo")
        result = menu(("select", "init-repo"), ("text", f"  {tmp_path / 'New'}  "))
        assert result.exit_code == 0, result.output
        assert calls == [{"path": str(tmp_path / "New"), "game_path": None, "no_license": False}]

    def test_empty_folder_means_the_cwd(self, menu, record):
        calls = record("init_repo")
        menu(("select", "init-repo"), ("text", ""))
        assert calls == [{"path": None, "game_path": None, "no_license": False}]

    def test_asks_the_game_path_only_when_init_repo_would(self, menu, bt_env, tmp_path):
        target = tmp_path / "Fresh"
        result = menu(("select", "init-repo"), ("text", str(target)), ("text", str(tmp_path / "Game" / "UMM")))
        assert result.exit_code == 0, result.output
        assert [kind for kind, _, _ in menu.asked] == ["select", "text", "text"]
        assert "BroforcePath" in menu.asked[2][1]
        assert (tmp_path / "Game" / "UMM").as_posix() in (target / "LocalBroforcePath.props").read_text()

    def test_no_game_path_prompt_when_a_default_profile_exists(self, menu, r2modman_config, tmp_path):
        umm = r2modman_config / "r2modmanPlus-local" / "Broforce" / "profiles" / "Default" / "UMM"
        umm.mkdir(parents=True)
        target = tmp_path / "Fresh"
        result = menu(("select", "init-repo"), ("text", str(target)))
        assert result.exit_code == 0, result.output
        assert [kind for kind, _, _ in menu.asked] == ["select", "text"]
        assert umm.as_posix() in (target / "LocalBroforcePath.props").read_text()


def test_init_repo_folder_prompt_defaults_to_the_cwd(menu, record, monkeypatch, tmp_path):
    record("init_repo")
    monkeypatch.chdir(tmp_path)
    defaults = []
    real_text = prompts.text

    def text(message, hint, **kwargs):
        defaults.append(kwargs.get("default"))
        return real_text(message, hint, **kwargs)

    monkeypatch.setattr(prompts, "text", text)
    menu(("select", "init-repo"), ("text", str(tmp_path)))
    assert defaults == [str(tmp_path)]


class TestUpdateBuildFiles:
    def test_dry_run_then_write(self, menu, record):
        calls = record("update_build_files")
        result = menu(("select", "update-build-files"), ("confirm", True), ("confirm", True))
        assert result.exit_code == 0, result.output
        assert calls == [{"dry_run": True, "force": False, "overwrite": False},
                         {"dry_run": False, "force": False, "overwrite": False}]

    def test_dry_run_only(self, menu, record):
        calls = record("update_build_files")
        menu(("select", "update-build-files"), ("confirm", True), ("confirm", False))
        assert calls == [{"dry_run": True, "force": False, "overwrite": False}]

    def test_write_without_dry_run(self, menu, record):
        calls = record("update_build_files")
        menu(("select", "update-build-files"), ("confirm", False), ("confirm", True))
        assert calls == [{"dry_run": False, "force": False, "overwrite": False}]


class TestSearch:
    def test_answered_text(self, menu, record):
        calls = record("search")
        result = menu(("select", "search"), ("text", " rocket "))
        assert result.exit_code == 0, result.output
        assert calls == [{"text": "rocket", "json_output": False}]

    def test_empty_text_lists_every_package(self, menu, record):
        calls = record("search")
        menu(("select", "search"), ("text", ""))
        assert calls == [{"text": None, "json_output": False}]


LISTING = [
    {"full_name": "Gorzontrok-RocketLib", "is_deprecated": False,
     "versions": [{"version_number": "2.1.0", "is_active": True, "description": "lib", "dependencies": []}]},
    {"full_name": "Gone-OldLib", "is_deprecated": True,
     "versions": [{"version_number": "1.0.0", "is_active": True, "description": "old", "dependencies": []}]},
    {"full_name": "Alex-Furibrosa", "is_deprecated": False,
     "versions": [{"version_number": "1.4.0", "is_active": True, "description": "bro", "dependencies": []}]},
]


class TestInstall:
    def test_offers_search_results(self, menu, record, monkeypatch):
        monkeypatch.setattr(cli, "fetch_community_listing", lambda: LISTING)
        calls = record("install")
        result = menu(("select", "install"), ("autocomplete", "Alex-Furibrosa"))
        assert result.exit_code == 0, result.output
        assert menu.asked[1][2] == ["Gorzontrok-RocketLib", "Alex-Furibrosa"]
        assert calls == [{"package_name": "Alex-Furibrosa", "version": None, "profile": None}]

    def test_takes_free_text(self, menu, record, monkeypatch):
        monkeypatch.setattr(cli, "fetch_community_listing", lambda: LISTING)
        calls = record("install")
        menu(("select", "install"), ("autocomplete", "Someone-Unlisted"))
        assert calls == [{"package_name": "Someone-Unlisted", "version": None, "profile": None}]

    def test_unreachable_thunderstore_exits_one(self, menu, record, monkeypatch):
        def offline():
            raise cli.CommunityListingUnavailable("Could not fetch the Thunderstore package list: offline")

        monkeypatch.setattr(cli, "fetch_community_listing", offline)
        calls = record("install")
        result = menu(("select", "install"))
        assert result.exit_code == 1
        assert "Error: Could not fetch the Thunderstore package list" in result.output
        assert calls == []


class TestLog:
    def test_follow_with_a_mod(self, menu, record):
        calls = record("log_cmd")
        result = menu(("select", "log"), ("confirm", True), ("text", " MyMod "))
        assert result.exit_code == 0, result.output
        assert calls == [{"profile": None, "tail": None, "mod": "MyMod", "follow": True}]

    def test_no_follow_every_line(self, menu, record):
        calls = record("log_cmd")
        menu(("select", "log"), ("confirm", False), ("text", ""))
        assert calls == [{"profile": None, "tail": None, "mod": None, "follow": False}]

    def test_follow_ends_at_ctrl_c_with_exit_zero(self, menu, monkeypatch, tmp_path):
        log = tmp_path / "Log.txt"
        log.write_text("line\n")
        monkeypatch.setattr(umm_log, "log_path", lambda cwd, profile: log)

        def interrupted(*args, **kwargs):
            raise KeyboardInterrupt

        monkeypatch.setattr(umm_log, "follow", interrupted)
        result = menu(("select", "log"), ("confirm", True), ("text", ""))
        assert result.exit_code == 0, result.output


@pytest.mark.parametrize("answers", [
    [("select", "init-repo"), ("text", None)],
    [("select", "update-build-files"), ("confirm", None)],
    [("select", "search"), ("text", None)],
    [("select", "log"), ("confirm", None)],
])
def test_a_canceled_prompt_runs_nothing(menu, record, answers):
    calls = [record(attr) for attr in ("init_repo", "update_build_files", "search", "log_cmd")]
    result = menu(*answers)
    assert result.exit_code == 0, result.output
    assert calls == [[]] * 4


class TestWithoutReposParent:
    @pytest.fixture
    def unset(self, menu, bt_env, monkeypatch, tmp_path):
        """No BROFORCE_REPOS_PARENT, no repos_parent in the config, and templates that are not a checkout."""
        templates = tmp_path / "bundled-templates"
        (templates / "Mod Template").mkdir(parents=True)
        monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(templates))
        monkeypatch.delenv("BROFORCE_REPOS_PARENT")
        return menu

    def test_the_menu_opens_and_runs_an_entry_that_needs_no_repos_parent(self, unset, record):
        calls = record("doctor_cmd")
        result = unset(("select", "doctor"))
        assert result.exit_code == 0, result.output
        assert calls == [{"json_output": False}]

    @pytest.mark.parametrize("entry", ["init", "package"])
    def test_an_entry_needing_it_gives_the_error(self, unset, entry):
        result = unset(("select", entry))
        assert result.exit_code == 1
        assert "Error: repos_parent is not set" in result.output

    def test_config_entry_opens(self, unset, record):
        calls = record("config_show")
        result = unset(("select", "config"), ("select", "show"))
        assert result.exit_code == 0, result.output
        assert calls == [{}]


def test_canceling_add_a_repo_at_the_current_repo_prompt_exits_without_saving(menu, bt_env, monkeypatch, tmp_path):
    repo = bt_env.parent / "NewRepo"
    repo.mkdir()
    monkeypatch.chdir(repo)
    config = tmp_path / "config" / "config.json"
    before = config.read_text()
    result = menu(("select", "config"), ("select", "add"), ("confirm", None))
    assert result.exit_code == 0, result.output
    assert config.read_text() == before
