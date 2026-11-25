"""Tests for config module - loading and saving configuration."""
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from broforce_tools.cli import app
from broforce_tools.config import (
    get_config_file,
    load_config,
    load_nix_config,
    load_user_config,
    nix_managed_option,
    save_config,
    get_configured_repos,
    get_defaults,
    get_ignored_projects,
    get_release_dir,
)

from conftest import WINDOWS, run_bt

runner = CliRunner()

TEMPLATES = Path(__file__).parent.parent.parent


class TestLoadConfig:
    def test_valid_config(self, isolated_config):
        config = {"repos": ["Repo1", "Repo2"], "defaults": {"namespace": "Test"}}
        (isolated_config / "config.json").write_text(json.dumps(config))
        result = load_config()
        assert result["repos"] == ["Repo1", "Repo2"]
        assert result["defaults"]["namespace"] == "Test"

    def test_missing_file(self, isolated_config):
        result = load_config()
        assert result == {"repos": []}

    def test_invalid_json(self, isolated_config):
        (isolated_config / "config.json").write_text("not json{{{")
        result = load_config()
        assert result == {"repos": []}

    def test_empty_file(self, isolated_config):
        (isolated_config / "config.json").write_text("")
        result = load_config()
        assert result == {"repos": []}

    def test_file_with_bom(self, isolated_config):
        (isolated_config / "config.json").write_bytes(b"\xef\xbb\xbf" + json.dumps({"repos": ["Repo1"]}).encode())
        assert load_config()["repos"] == ["Repo1"]


class TestUnreadableConfigFile:
    BAD_FILES = {
        "json-array": (b"[1, 2]", "does not hold a JSON object"),
        "non-utf8": (b"\xff\xfe{\x00}\x00", "cannot be read"),
    }

    @pytest.fixture(params=["config.json", "config.nix.json"])
    def bad_file(self, request, bt_env):
        return bt_env.parent.parent / "config" / request.param

    @pytest.mark.parametrize("kind", BAD_FILES)
    def test_loaders_read_it_as_empty(self, isolated_config, kind):
        (isolated_config / "config.json").write_bytes(self.BAD_FILES[kind][0])
        (isolated_config / "config.nix.json").write_bytes(self.BAD_FILES[kind][0])
        assert load_user_config() == {}
        assert load_nix_config() == {}
        assert load_config() == {"repos": []}

    @pytest.mark.parametrize("kind", BAD_FILES)
    @pytest.mark.parametrize("args", [["list"], ["config", "show"]])
    def test_reading_commands_run_without_a_traceback(self, bt_env, bad_file, kind, args):
        bad_file.write_bytes(self.BAD_FILES[kind][0])
        result = run_bt(args, bt_env, separate_stderr=True)
        assert result.returncode == 0, result.stdout + result.stderr
        assert "Traceback" not in result.stdout + result.stderr

    @pytest.mark.parametrize("kind", BAD_FILES)
    def test_doctor_names_the_problem(self, bt_env, bad_file, kind):
        content, problem = self.BAD_FILES[kind]
        bad_file.write_bytes(content)
        result = run_bt(["doctor", "--json"], bt_env, separate_stderr=True)
        assert "Traceback" not in result.stdout + result.stderr
        document = json.loads(result.stdout)
        check = next(c for c in document["checks"] if c["name"] == "config")
        assert check["status"] == "fail"
        assert f"{bad_file} {problem}" in check["message"]


IGNORE_SHAPE = "an object mapping each repo to a list of project names"

WRONG_SHAPES = {
    "ignore-list": ({"ignore": ["SomeProject"], "release_dir": "/rel"}, "ignore", IGNORE_SHAPE, {"release_dir": "/rel"}),
    "ignore-string-projects": ({"ignore": {"TestRepo": "Proj"}, "release_dir": "/rel"}, "ignore", IGNORE_SHAPE,
                               {"release_dir": "/rel"}),
    "repos-parent-number": ({"repos_parent": 5, "release_dir": "/rel"}, "repos_parent", "a string",
                            {"release_dir": "/rel"}),
    "repos-string": ({"repos": "TestRepo", "release_dir": "/rel"}, "repos", "a list of repo names or paths",
                     {"release_dir": "/rel"}),
    "repos-number-entry": ({"repos": [1], "release_dir": "/rel"}, "repos", "a list of repo names or paths",
                           {"release_dir": "/rel"}),
    "defaults-list": ({"defaults": ["x"], "release_dir": "/rel"}, "defaults", "an object", {"release_dir": "/rel"}),
    "defaults-namespace-number": ({"defaults": {"namespace": 5, "website_url": "https://x.example"}},
                                  "defaults.namespace", "a string", {"defaults.website_url": "https://x.example"}),
    "release-dir-list": ({"release_dir": ["a"], "ignore": {"TestRepo": ["P"]}},
                         "release_dir", "a string", {"ignore": {"TestRepo": ["P"]}}),
    "templates-dir-number": ({"templates_dir": 3, "release_dir": "/rel"}, "templates_dir", "a string",
                             {"release_dir": "/rel"}),
}


def _lookup(config, dotted):
    for part in dotted.split("."):
        if not isinstance(config, dict) or part not in config:
            return None
        config = config[part]
    return config


class TestWrongShapedKeys:
    @pytest.fixture(params=WRONG_SHAPES)
    def case(self, request):
        return WRONG_SHAPES[request.param]

    @pytest.fixture
    def config_dir(self, bt_env, monkeypatch, tmp_path):
        monkeypatch.delenv("BROFORCE_REPOS_PARENT")
        templates = tmp_path / "repos" / "Broforce-Templates"
        (templates / ".git").mkdir(parents=True)
        (templates / "Mod Template").mkdir()
        monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(templates))
        return tmp_path / "config"

    @pytest.fixture(params=["config.json", "config.nix.json"])
    def bad_file(self, request, config_dir):
        return config_dir / request.param

    @pytest.fixture
    def written(self, bad_file, case):
        bad_file.write_text(json.dumps(case[0]))
        return bad_file.read_bytes()

    def test_loaders_drop_only_the_wrong_key(self, bad_file, written, case):
        _, key, _, kept = case
        loaded = load_user_config() if bad_file.name == "config.json" else load_nix_config()
        assert _lookup(loaded, key) is None
        for kept_key, value in kept.items():
            assert _lookup(loaded, kept_key) == value

    def test_unknown_keys_pass_through(self, isolated_config):
        (isolated_config / "config.json").write_text(json.dumps({"future": {"a": 1}, "ignore": ["X"]}))
        assert load_user_config() == {"future": {"a": 1}}

    @pytest.mark.parametrize("args", [["list"], ["config", "show"], ["doctor", "--json"]])
    def test_reading_commands_run_without_a_traceback(self, bt_env, written, args):
        result = run_bt(args, bt_env, separate_stderr=True)
        assert "Traceback" not in result.stdout + result.stderr
        if args[0] != "doctor":
            assert result.returncode == 0, result.stdout + result.stderr

    def test_config_show_keeps_the_other_keys(self, bt_env, written, case):
        _, key, _, kept = case
        result = run_bt(["config", "show"], bt_env)
        text = result.stdout
        shown = json.JSONDecoder().raw_decode(text[text.index("\n{") + 1:])[0]
        assert _lookup(shown, key) != _lookup(case[0], key)
        for kept_key, value in kept.items():
            assert _lookup(shown, kept_key) == value

    def test_doctor_names_the_key(self, bt_env, bad_file, written, case):
        _, key, shape, _ = case
        result = run_bt(["doctor", "--json"], bt_env, separate_stderr=True)
        assert "Traceback" not in result.stdout + result.stderr
        check = next(c for c in json.loads(result.stdout)["checks"] if c["name"] == "config")
        assert check["status"] == "fail"
        assert f'{bad_file} "{key}" must be {shape}' in check["message"]

    def test_a_writer_refuses_and_leaves_the_file_unchanged(self, config_dir, case):
        path = config_dir / "config.json"
        path.write_text(json.dumps(case[0]))
        written = path.read_bytes()
        _, key, shape, _ = case
        result = runner.invoke(app, ["config", "add-repo", "NewRepo"])
        assert result.exit_code == 1, result.output
        assert f'Error: {path} "{key}" must be {shape}' in result.output
        assert path.read_bytes() == written


class TestWrongShapedDefaultsAreNotWrittenInto:
    def test_set_refuses_when_defaults_is_a_list(self, isolated_config):
        path = isolated_config / "config.json"
        path.write_text('{"defaults": ["x"]}')
        result = runner.invoke(app, ["config", "set", "defaults.namespace", "Someone"])
        assert result.exit_code == 1, result.output
        assert f'Error: {path} "defaults" must be an object' in result.output
        assert path.read_text() == '{"defaults": ["x"]}'


class TestSaveConfig:
    def test_round_trip(self, isolated_config):
        config = {"repos": ["A", "B"], "defaults": {"namespace": "X"}}
        assert save_config(config)
        result = load_config()
        assert result == config

    def test_creates_directory(self, tmp_path, monkeypatch):
        new_dir = tmp_path / "subdir" / "config"
        monkeypatch.setenv("BROFORCE_CONFIG_DIR", str(new_dir))
        assert save_config({"repos": ["Test"]})
        assert (new_dir / "config.json").exists()


class TestGetConfiguredRepos:
    def test_returns_repos(self, isolated_config):
        (isolated_config / "config.json").write_text('{"repos": ["A", "B"]}')
        assert get_configured_repos() == ["A", "B"]

    def test_empty_when_no_config(self, isolated_config):
        assert get_configured_repos() == []


class TestGetDefaults:
    def test_returns_defaults(self, isolated_config):
        config = {"repos": [], "defaults": {"namespace": "Test", "website_url": "http://x"}}
        (isolated_config / "config.json").write_text(json.dumps(config))
        defaults = get_defaults()
        assert defaults["namespace"] == "Test"

    def test_empty_when_no_defaults(self, isolated_config):
        assert get_defaults() == {}


class TestGetIgnoredProjects:
    def test_returns_ignored(self, isolated_config):
        config = {"repos": [], "ignore": {"MyRepo": ["IgnoredMod", "OtherMod"]}}
        (isolated_config / "config.json").write_text(json.dumps(config))
        assert get_ignored_projects("MyRepo") == ["IgnoredMod", "OtherMod"]

    def test_repo_not_in_ignore(self, isolated_config):
        config = {"repos": [], "ignore": {"OtherRepo": ["Foo"]}}
        (isolated_config / "config.json").write_text(json.dumps(config))
        assert get_ignored_projects("MyRepo") == []

    def test_no_ignore_config(self, isolated_config):
        assert get_ignored_projects("MyRepo") == []


class TestGetReleaseDir:
    def test_returns_path(self, isolated_config):
        releases = str(isolated_config / "releases")
        config = {"repos": [], "release_dir": releases}
        (isolated_config / "config.json").write_text(json.dumps(config))
        assert get_release_dir() == releases

    def test_expands_tilde(self, isolated_config):
        config = {"repos": [], "release_dir": "~/releases"}
        (isolated_config / "config.json").write_text(json.dumps(config))
        assert get_release_dir() == str(Path.home() / "releases")

    def test_returns_none_when_not_set(self, isolated_config):
        assert get_release_dir() is None


class TestMigration:
    def test_migration_copies_old_windows_config(self, tmp_path, monkeypatch):
        monkeypatch.setattr("broforce_tools.config.is_windows", lambda: True)
        # Set up old config at script-relative location
        old_dir = tmp_path / "old"
        old_dir.mkdir()
        old_config = old_dir / "broforce-tools.json"
        old_config.write_text('{"repos": ["OldRepo"]}')
        monkeypatch.setattr("broforce_tools.paths._get_script_dir", lambda: old_dir)
        # Set up new config location
        new_dir = tmp_path / "new"
        monkeypatch.setenv("BROFORCE_CONFIG_DIR", str(new_dir))
        config = load_config()
        assert config["repos"] == ["OldRepo"]
        assert (new_dir / "config.json").exists()

    def test_migration_skips_if_new_exists(self, tmp_path, monkeypatch):
        monkeypatch.setattr("broforce_tools.config.is_windows", lambda: True)
        old_dir = tmp_path / "old"
        old_dir.mkdir()
        (old_dir / "broforce-tools.json").write_text('{"repos": ["OldRepo"]}')
        monkeypatch.setattr("broforce_tools.paths._get_script_dir", lambda: old_dir)
        new_dir = tmp_path / "new"
        new_dir.mkdir()
        (new_dir / "config.json").write_text('{"repos": ["NewRepo"]}')
        monkeypatch.setenv("BROFORCE_CONFIG_DIR", str(new_dir))
        config = load_config()
        assert config["repos"] == ["NewRepo"]

    def test_migration_skips_on_linux(self, tmp_path, monkeypatch):
        monkeypatch.setattr("broforce_tools.config.is_windows", lambda: False)
        monkeypatch.setenv("BROFORCE_CONFIG_DIR", str(tmp_path))
        config = load_config()
        assert config == {"repos": []}


class TestConfigMerge:
    def test_nix_only(self, isolated_config):
        nix = {"repos": ["NixRepo"], "repos_parent": "~/repos"}
        (isolated_config / "config.nix.json").write_text(json.dumps(nix))
        config = load_config()
        assert config["repos"] == ["NixRepo"]
        assert config["repos_parent"] == "~/repos"

    def test_user_only(self, isolated_config):
        user = {"repos": ["UserRepo"]}
        (isolated_config / "config.json").write_text(json.dumps(user))
        config = load_config()
        assert config["repos"] == ["UserRepo"]

    def test_nix_overrides_user(self, isolated_config):
        nix = {"repos": ["NixRepo"], "repos_parent": "~/nix-repos"}
        user = {"repos": ["UserRepo"], "templates_dir": "/user/templates"}
        (isolated_config / "config.nix.json").write_text(json.dumps(nix))
        (isolated_config / "config.json").write_text(json.dumps(user))
        config = load_config()
        assert config["repos"] == ["NixRepo"]
        assert config["repos_parent"] == "~/nix-repos"
        assert config["templates_dir"] == "/user/templates"

    def test_nested_dict_merge(self, isolated_config):
        nix = {"repos": [], "defaults": {"namespace": "NixUser"}}
        user = {"repos": [], "defaults": {"namespace": "UserName", "website_url": "https://user"}}
        (isolated_config / "config.nix.json").write_text(json.dumps(nix))
        (isolated_config / "config.json").write_text(json.dumps(user))
        config = load_config()
        assert config["defaults"]["namespace"] == "NixUser"
        assert config["defaults"]["website_url"] == "https://user"

    def test_neither_exists(self, isolated_config):
        config = load_config()
        assert config == {"repos": []}


class TestConfigCommands:
    def test_config_path(self, isolated_config):
        result = runner.invoke(app, ["config", "path"])
        assert result.exit_code == 0
        assert str(isolated_config) in result.output

    def test_config_show_no_config(self, isolated_config):
        result = runner.invoke(app, ["config", "show"])
        assert result.exit_code == 0
        assert "does not exist" in result.output

    def test_config_show_with_config(self, isolated_config):
        (isolated_config / "config.json").write_text('{"repos": ["TestRepo"]}')
        result = runner.invoke(app, ["config", "show"])
        assert result.exit_code == 0
        assert "TestRepo" in result.output

    def test_config_set_simple(self, isolated_config):
        repos = str(isolated_config / "repos")
        result = runner.invoke(app, ["config", "set", "repos_parent", repos])
        assert result.exit_code == 0
        assert "repos_parent" in result.output
        config = load_config()
        assert config["repos_parent"] == repos

    def test_config_set_dotted(self, isolated_config):
        result = runner.invoke(app, ["config", "set", "defaults.namespace", "TestAuthor"])
        assert result.exit_code == 0
        config = load_config()
        assert config["defaults"]["namespace"] == "TestAuthor"

    def test_config_set_clear(self, isolated_config):
        (isolated_config / "config.json").write_text('{"repos": [], "repos_parent": "/old"}')
        result = runner.invoke(app, ["config", "set", "repos_parent", ""])
        assert result.exit_code == 0
        assert "Cleared" in result.output
        config = load_config()
        assert "repos_parent" not in config

    def test_config_set_invalid_key(self, isolated_config):
        result = runner.invoke(app, ["config", "set", "invalid_key", "value"])
        assert result.exit_code == 1
        assert "Unknown config key" in result.output

    def test_config_add_repo(self, isolated_config):
        result = runner.invoke(app, ["config", "add-repo", "MyRepo"])
        assert result.exit_code == 0
        assert "Added" in result.output
        config = load_config()
        assert "MyRepo" in config["repos"]

    def test_config_add_repo_duplicate(self, isolated_config):
        (isolated_config / "config.json").write_text('{"repos": ["MyRepo"]}')
        result = runner.invoke(app, ["config", "add-repo", "MyRepo"])
        assert result.exit_code == 0
        assert "already" in result.output

    def test_config_remove_repo(self, isolated_config):
        (isolated_config / "config.json").write_text('{"repos": ["MyRepo", "OtherRepo"]}')
        result = runner.invoke(app, ["config", "remove-repo", "MyRepo"])
        assert result.exit_code == 0
        assert "Removed" in result.output
        config = load_config()
        assert "MyRepo" not in config["repos"]
        assert "OtherRepo" in config["repos"]

    def test_config_remove_repo_not_found(self, isolated_config):
        (isolated_config / "config.json").write_text('{"repos": []}')
        result = runner.invoke(app, ["config", "remove-repo", "Nope"])
        assert result.exit_code == 0
        assert "not in" in result.output


class TestRepoEntryForms:
    """A stored repos entry and an argument naming the same repo match whichever form each takes."""

    @pytest.fixture
    def parent(self, tmp_path, isolated_config, monkeypatch):
        parent = tmp_path / "parent"
        (parent / "Foo").mkdir(parents=True)
        monkeypatch.setenv("BROFORCE_REPOS_PARENT", str(parent))
        (isolated_config / "config.json").write_text(json.dumps({"repos": [(parent / "Foo").as_posix()]}))
        return parent

    @pytest.mark.parametrize("given", ["path", "name"])
    def test_remove_repo_removes_a_stored_absolute_path(self, parent, given):
        result = runner.invoke(app, ["config", "remove-repo", str(parent / "Foo") if given == "path" else "Foo"])
        assert result.exit_code == 0, result.output
        assert load_config()["repos"] == []

    @pytest.mark.parametrize("given", ["path", "name"])
    def test_add_repo_keeps_one_entry(self, parent, given):
        result = runner.invoke(app, ["config", "add-repo", str(parent / "Foo") if given == "path" else "Foo"])
        assert result.exit_code == 0, result.output
        assert "already in configured repos" in result.output
        assert load_config()["repos"] == [(parent / "Foo").as_posix()]

    @pytest.mark.skipif(not WINDOWS, reason="Paths ignore case only on Windows")
    def test_remove_repo_ignores_case_on_windows(self, tmp_path, isolated_config, monkeypatch):
        other = tmp_path / "Other"
        other.mkdir()
        monkeypatch.setenv("BROFORCE_REPOS_PARENT", str(tmp_path / "parent"))
        (isolated_config / "config.json").write_text(json.dumps({"repos": [other.as_posix().upper()]}))
        result = runner.invoke(app, ["config", "remove-repo", str(other).lower()])
        assert result.exit_code == 0, result.output
        assert load_config()["repos"] == []

    def test_init_repo_finds_the_repo_registered(self, parent, monkeypatch):
        monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(Path(__file__).parent.parent.parent))
        result = runner.invoke(app, ["init-repo", str(parent / "Foo"), "--game-path", str(parent / "UMM"),
                                     "--no-license"])
        assert result.exit_code == 0, result.output
        assert "'Foo' is already in configured repos" in result.output
        assert load_config()["repos"] == [(parent / "Foo").as_posix()]


def _write_nix_config(config_dir, data):
    (config_dir / "config.nix.json").write_text(json.dumps(data))


class TestNixManagedOption:
    def test_key_present_in_nix_config(self, isolated_config):
        _write_nix_config(isolated_config, {"repos_parent": "~/nix-repos"})
        assert nix_managed_option("repos_parent") == "programs.broforce-tools.reposParent"

    def test_key_absent_from_nix_config(self, isolated_config):
        _write_nix_config(isolated_config, {"repos": ["NixRepo"]})
        assert nix_managed_option("repos_parent") is None

    def test_dotted_key(self, isolated_config):
        _write_nix_config(isolated_config, {"defaults": {"website_url": "https://nix"}})
        assert nix_managed_option("defaults.website_url") == "programs.broforce-tools.defaults.websiteUrl"
        assert nix_managed_option("defaults.namespace") is None

    def test_key_without_nix_option(self, isolated_config):
        _write_nix_config(isolated_config, {"templates_dir": "/nix/templates"})
        assert nix_managed_option("templates_dir") is None

    def test_no_nix_config(self, isolated_config):
        assert nix_managed_option("repos_parent") is None


class TestNixManagedRefusal:
    def test_set_refuses_managed_key(self, isolated_config):
        _write_nix_config(isolated_config, {"repos_parent": "~/nix-repos"})
        result = runner.invoke(app, ["config", "set", "repos_parent", "/tmp/repos"])
        assert result.exit_code == 1
        assert "programs.broforce-tools.reposParent" in result.output
        assert not (isolated_config / "config.json").exists()

    def test_set_refuses_managed_dotted_key(self, isolated_config):
        _write_nix_config(isolated_config, {"defaults": {"namespace": "NixUser"}})
        result = runner.invoke(app, ["config", "set", "defaults.namespace", "Someone"])
        assert result.exit_code == 1
        assert "programs.broforce-tools.defaults.namespace" in result.output

    def test_add_repo_refuses_managed_repos(self, isolated_config):
        _write_nix_config(isolated_config, {"repos": ["NixRepo"]})
        result = runner.invoke(app, ["config", "add-repo", "MyRepo"])
        assert result.exit_code == 1
        assert "programs.broforce-tools.repos" in result.output

    def test_remove_repo_refuses_managed_repos(self, isolated_config):
        _write_nix_config(isolated_config, {"repos": ["NixRepo"]})
        result = runner.invoke(app, ["config", "remove-repo", "NixRepo"])
        assert result.exit_code == 1
        assert "programs.broforce-tools.repos" in result.output

    def test_set_unmanaged_key_writes_only_user_keys(self, isolated_config):
        _write_nix_config(isolated_config, {
            "repos": ["NixRepo"],
            "repos_parent": "~/nix-repos",
            "defaults": {"namespace": "NixUser"},
        })
        templates = str(isolated_config / "templates")
        result = runner.invoke(app, ["config", "set", "templates_dir", templates])
        assert result.exit_code == 0
        assert load_user_config() == {"templates_dir": templates}
        assert load_nix_config()["repos"] == ["NixRepo"]
        assert load_config()["repos_parent"] == "~/nix-repos"


BROKEN_CONFIG = '{"repos": ["Kept"], "release_dir": "/releases",\n'


class TestUnreadableConfigIsNeverOverwritten:
    @pytest.fixture
    def broken(self, isolated_config, isolated_home, monkeypatch):
        monkeypatch.delenv("BROFORCE_REPOS_PARENT", raising=False)
        monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(TEMPLATES))
        path = isolated_config / "config.json"
        path.write_text(BROKEN_CONFIG)
        return path

    @pytest.mark.parametrize("args", [
        ["config", "set", "defaults.namespace", "Someone"],
        ["config", "set", "repos_parent", "/elsewhere"],
        ["config", "add-repo", "MyRepo"],
        ["config", "remove-repo", "Kept"],
        ["config", "init"],
    ])
    def test_config_command_refuses_naming_the_parse_error(self, broken, args):
        result = runner.invoke(app, args)
        assert result.exit_code == 1, result.output
        assert f"Error: {broken} cannot be read: Expecting property name enclosed in double quotes" in result.output
        assert broken.read_text() == BROKEN_CONFIG

    def test_init_repo_refuses_before_writing_anything(self, broken, tmp_path):
        repo = tmp_path / "NewRepo"
        result = runner.invoke(app, ["init-repo", str(repo), "--game-path", str(tmp_path / "UMM")])
        assert result.exit_code == 1, result.output
        assert f"Error: {broken} cannot be read: Expecting property name" in result.output
        assert broken.read_text() == BROKEN_CONFIG
        assert not repo.exists()

    def test_a_json_list_is_refused_too(self, broken):
        broken.write_text('["Kept"]')
        result = runner.invoke(app, ["config", "add-repo", "MyRepo"])
        assert result.exit_code == 1
        assert f"Error: {broken} does not hold a JSON object" in result.output
        assert broken.read_text() == '["Kept"]'


class Answer:
    def __init__(self, value):
        self.value = value

    def ask(self):
        return self.value


@pytest.fixture
def answers(monkeypatch):
    """Answers questionary's prompts in order from a script of (kind, answer)."""
    script = []

    def prompt(kind):
        def ask(message, *args, **kwargs):
            expected, answer = script.pop(0)
            assert expected == kind, f"{message!r} was a {kind}, the script expected a {expected}"
            return Answer(answer)
        return ask

    monkeypatch.setattr("broforce_tools.prompts.has_terminal", lambda: True)
    for kind in ("select", "text", "confirm", "checkbox"):
        monkeypatch.setattr(f"questionary.{kind}", prompt(kind))
    return script


class TestConfigInit:
    @pytest.fixture
    def repos(self, tmp_path, isolated_config):
        repos = tmp_path / "repos"
        (repos / "RepoA").mkdir(parents=True)
        return repos

    def test_answers_are_saved(self, repos, isolated_config, answers):
        answers[:] = [("text", str(repos)), ("checkbox", ["RepoA"]), ("text", "Me"), ("text", "https://x"),
                      ("text", "")]
        result = runner.invoke(app, ["config", "init"])
        assert result.exit_code == 0, result.output
        assert load_user_config() == {"repos": ["RepoA"], "repos_parent": str(repos),
                                      "defaults": {"namespace": "Me", "website_url": "https://x"}}

    @pytest.mark.parametrize("canceled", range(5))
    def test_a_canceled_prompt_saves_nothing(self, repos, isolated_config, answers, canceled):
        script = [("text", str(repos)), ("checkbox", ["RepoA"]), ("text", "Me"), ("text", "https://x"),
                  ("text", "/releases")]
        answers[:] = script[:canceled] + [(script[canceled][0], None)]
        result = runner.invoke(app, ["config", "init"])
        assert result.exit_code == 0, result.output
        assert not answers
        assert not (isolated_config / "config.json").exists()

    def test_canceled_overwrite_keeps_the_config(self, isolated_config, answers):
        (isolated_config / "config.json").write_text('{"repos": ["Kept"]}')
        answers[:] = [("confirm", None)]
        result = runner.invoke(app, ["config", "init"])
        assert result.exit_code == 0, result.output
        assert load_user_config() == {"repos": ["Kept"]}

    def test_relative_paths_are_saved_absolute(self, tmp_path, isolated_config, answers, monkeypatch):
        monkeypatch.chdir(tmp_path)
        answers[:] = [("text", "relrepos"), ("text", ""), ("text", ""), ("text", "out/releases")]
        result = runner.invoke(app, ["config", "init"])
        assert result.exit_code == 0, result.output
        config = load_user_config()
        assert config["repos_parent"] == str(tmp_path / "relrepos")
        assert config["release_dir"] == str(tmp_path / "out" / "releases")


class TestConfigSetPaths:
    @pytest.mark.parametrize("key", ["repos_parent", "release_dir", "templates_dir"])
    def test_relative_path_is_stored_absolute(self, key, isolated_config, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = runner.invoke(app, ["config", "set", key, "some/dir"])
        assert result.exit_code == 0, result.output
        assert load_user_config()[key] == str(tmp_path / "some" / "dir")
        assert f"Set '{key}' = {tmp_path / 'some' / 'dir'}" in result.output

    def test_home_is_expanded(self, isolated_config, isolated_home):
        result = runner.invoke(app, ["config", "set", "repos_parent", "~/repos"])
        assert result.exit_code == 0, result.output
        assert load_user_config()["repos_parent"] == str(isolated_home / "repos")

    def test_other_keys_are_stored_as_typed(self, isolated_config):
        result = runner.invoke(app, ["config", "set", "defaults.namespace", "some/dir"])
        assert result.exit_code == 0, result.output
        assert load_user_config()["defaults"]["namespace"] == "some/dir"


class TestConfigWebsiteUrl:
    @pytest.mark.parametrize("url", ["github.com/me/mods", "ftp://example.com"])
    def test_set_refuses_a_scheme_thunderstore_refuses(self, isolated_config, url):
        (isolated_config / "config.json").write_text('{"repos": ["Kept"]}')
        result = runner.invoke(app, ["config", "set", "defaults.website_url", url])
        assert result.exit_code == 1
        assert (f"Error: defaults.website_url '{url}': Thunderstore accepts only an empty URL or an http, https, "
                f"mailto or ipfs one") in result.output
        assert load_user_config() == {"repos": ["Kept"]}

    @pytest.mark.parametrize("url", ["https://github.com/me/mods", ""])
    def test_set_takes_a_valid_or_empty_url(self, isolated_config, url):
        result = runner.invoke(app, ["config", "set", "defaults.website_url", url])
        assert result.exit_code == 0, result.output

    def test_config_init_prompt_rejects_it(self, isolated_config, monkeypatch):
        validators = {}

        def text(message, **kwargs):
            if message.startswith("Default website"):
                validators["website"] = kwargs["validate"]
            return Answer("")

        monkeypatch.setattr("broforce_tools.prompts.has_terminal", lambda: True)
        monkeypatch.setattr("questionary.text", text)
        result = runner.invoke(app, ["config", "init"])
        assert result.exit_code == 0, result.output
        check = validators["website"]
        assert check("https://x") is True and check("") is True
        assert check("github.com/me") == "Thunderstore accepts only an empty URL or an http, https, mailto or ipfs one"
