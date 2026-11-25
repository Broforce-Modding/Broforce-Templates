"""Thunderstore's rules, checked before bt writes anything: init-thunderstore's names and package's inputs."""
import json
import zipfile

import pytest
from typer.testing import CliRunner

from broforce_tools.cli import app
from conftest import make_mod, make_release, png_bytes, run_bt

runner = CliRunner()


class TestInitNames:
    @pytest.mark.parametrize("flags", [
        ["-y", "-n", "Bad-Name"],
        ["-y", "-p", "has space"],
        ["-n", "Bad-Name", "-p", "Fine", "-d", "d", "-w", ""],
        ["-n", "Fine", "-p", "bad.name", "-d", "d", "-w", ""],
    ])
    def test_invalid_namespace_or_package_name_is_refused_in_every_mode(self, bt_env, flags):
        make_mod(bt_env, "Fresh", manifest=False)
        result = runner.invoke(app, ["init-thunderstore", "Fresh", "-d", "desc", *flags])
        assert result.exit_code == 1
        assert "must contain only alphanumeric characters and underscores" in result.output
        assert not (bt_env / "Releases" / "Fresh").exists()


@pytest.fixture
def ready(bt_env):
    """A packageable mod beside a bare one, and a helper that runs bt package on it and checks nothing was written."""
    make_mod(bt_env, "Neighbor", manifest=False)
    releases = make_mod(bt_env, "Ready")

    def package_refused(expected: str):
        before = {p.name: p.read_bytes() for p in releases.iterdir()}
        result = runner.invoke(app, ["package", "Ready", "-y"])
        assert result.exit_code == 1, result.output
        assert expected in result.output
        assert {p.name: p.read_bytes() for p in releases.iterdir()} == before
        return result
    return releases, package_refused


def _edit_manifest(releases, **fields):
    path = releases / "manifest.json"
    path.write_text(json.dumps(dict(json.loads(path.read_text()), **fields)))


class TestPackageRules:
    def test_icon_that_is_not_a_png_is_refused(self, ready):
        releases, package_refused = ready
        (releases / "icon.png").write_bytes(b"GIF89a not a png at all")
        package_refused("is not a PNG file")

    def test_icon_of_the_wrong_size_is_refused(self, ready):
        releases, package_refused = ready
        (releases / "icon.png").write_bytes(png_bytes(128, 128))
        package_refused("is 128x128; Thunderstore needs a 256x256 PNG icon")

    def test_invalid_manifest_name_is_refused(self, ready):
        releases, package_refused = ready
        _edit_manifest(releases, name="Has-Dash")
        package_refused("manifest.json name 'Has-Dash'")

    def test_long_description_is_refused(self, ready):
        releases, package_refused = ready
        _edit_manifest(releases, description="x" * 251)
        package_refused("description is 251 characters")

    def test_malformed_dependency_is_refused(self, ready):
        releases, package_refused = ready
        _edit_manifest(releases, dependencies=["UMM-UMM-1.0.0", "SomeLib-2.0"])
        package_refused("dependency 'SomeLib-2.0' is not Namespace-Name-Major.Minor.Patch")

    def test_valid_package_is_written(self, ready):
        releases, _ = ready
        result = runner.invoke(app, ["package", "Ready", "-y"])
        assert result.exit_code == 0, result.output
        assert (releases / "Tester-Ready-1.0.0.zip").exists()


def _bro(repo, name, declared, deps):
    make_mod(repo, "Neighbor", manifest=False)
    content = repo / name / "_ModContent"
    content.mkdir(parents=True)
    (content / f"{name}.mod.json").write_text(json.dumps({"Name": name, "Version": "1.0.0",
                                                          "BroMakerVersion": declared}))
    (content / f"{name}.dll").write_bytes(b"")
    (repo / name / f"{name}.csproj").write_text("<Project/>")
    return make_release(repo / "Releases" / name, name, deps=deps)


class TestDeclaredBroMakerVersion:
    def test_declared_version_above_the_dependency_neither_floors_nor_refuses(self, bt_env):
        releases = _bro(bt_env, "HighBro", "9.0.0", ["UMM-UMM-1.0.0", "BroMaker-BroMaker-2.0.0"])
        result = runner.invoke(app, ["package", "HighBro", "-y", "--no-update-deps"])
        assert result.exit_code == 0, result.output
        assert (releases / "Tester-HighBro-1.0.0.zip").is_file()
        assert json.loads((releases / "manifest.json").read_text())["dependencies"] == [
            "UMM-UMM-1.0.0", "BroMaker-BroMaker-2.0.0"]
        assert "BroMakerVersion" not in result.output
        assert "the mod needs" not in result.output


class TestWardrobeRule:
    def _wardrobe(self, repo, wearer):
        make_mod(repo, "Neighbor", manifest=False)
        (repo / "Outfit").mkdir()
        (repo / "Outfit" / "Outfit.fa.json").write_text(json.dumps({"Name": "Outfit", "Wearer": wearer}))
        return make_release(repo / "Releases" / "Outfit", "Outfit",
                            deps=["UMM-UMM-1.0.0", "Gorzontrok-DresserMod-4.0.0"])

    def test_empty_wearer_is_refused(self, bt_env):
        releases = self._wardrobe(bt_env, "")
        result = runner.invoke(app, ["package", "Outfit", "-y"])
        assert result.exit_code == 1
        assert "Outfit.fa.json has an empty Wearer" in result.output
        assert not list(releases.glob("*.zip"))

    def test_set_wearer_packages(self, bt_env):
        releases = self._wardrobe(bt_env, "Brommando")
        result = runner.invoke(app, ["package", "Outfit", "-y"])
        assert result.exit_code == 0, result.output
        assert list(releases.glob("*.zip"))


class TestWebsiteUrl:
    @pytest.mark.parametrize("url", ["github.com/me/mod", "ftp://example.com/mod", "javascript:alert(1)"])
    def test_other_schemes_are_refused(self, ready, url):
        releases, package_refused = ready
        _edit_manifest(releases, website_url=url)
        package_refused(f"Error: manifest.json website_url '{url}': Thunderstore accepts only an empty URL or an "
                        f"http, https, mailto or ipfs one")

    @pytest.mark.parametrize("url", ["", "https://github.com/me/mod", "http://example.com", "mailto:me@example.com",
                                     "ipfs://bafy", "HTTPS://EXAMPLE.COM"])
    def test_empty_and_thunderstores_schemes_package(self, ready, url):
        releases, _ = ready
        _edit_manifest(releases, website_url=url)
        result = runner.invoke(app, ["package", "Ready", "-y"])
        assert result.exit_code == 0, result.output
        assert "website_url '" not in result.output

    def test_check_lists_it_as_a_failure(self, ready):
        releases, _ = ready
        _edit_manifest(releases, website_url="github.com/me/mod")
        result = run_bt(["package", "Ready", "--check", "--json"], releases.parent.parent, separate_stderr=True)
        assert result.returncode == 1
        failures = json.loads(result.stdout)["projects"][0]["failures"]
        assert failures == ["manifest.json website_url 'github.com/me/mod': Thunderstore accepts only an empty URL "
                            "or an http, https, mailto or ipfs one"]

    def test_init_thunderstore_refuses_it_from_the_flag(self, bt_env):
        make_mod(bt_env, "Fresh", manifest=False)
        result = runner.invoke(app, ["init-thunderstore", "Fresh", "-y", "-d", "d", "-w", "github.com/me/mod"])
        assert result.exit_code == 1
        assert ("Error: Website URL 'github.com/me/mod' (-w/--website-url): Thunderstore accepts only an empty URL "
                "or an http, https, mailto or ipfs one") in result.output
        assert not (bt_env / "Releases" / "Fresh").exists()

    @pytest.mark.parametrize("config_name", ["config.json", "config.nix.json"])
    def test_init_thunderstore_names_the_configured_default(self, bt_env, tmp_path, config_name):
        make_mod(bt_env, "Fresh", manifest=False)
        config = tmp_path / "config" / config_name
        config.write_text(json.dumps({"repos": ["TestRepo"],
                                      "defaults": {"namespace": "Tester", "website_url": "github.com/me/mod"}}))
        result = runner.invoke(app, ["init-thunderstore", "Fresh", "-y", "-d", "d"])
        assert result.exit_code == 1
        assert (f"Error: Website URL 'github.com/me/mod' (defaults.website_url in {config}): Thunderstore accepts "
                f"only an empty URL or an http, https, mailto or ipfs one") in " ".join(result.output.split())
        assert not (bt_env / "Releases" / "Fresh").exists()

    def test_init_thunderstore_prompt_rejects_it(self, bt_env, monkeypatch):
        make_mod(bt_env, "Fresh", manifest=False)
        validators = {}

        class Answer:
            def __init__(self, value):
                self.value = value

            def ask(self):
                return self.value

        def text(message, **kwargs):
            if message.startswith("Website"):
                validators["website"] = kwargs["validate"]
                return Answer("https://github.com/me/mod")
            return Answer("Fine" if "Namespace" in message else kwargs.get("default", "d"))

        monkeypatch.setattr("broforce_tools.prompts.has_terminal", lambda: True)
        monkeypatch.setattr("questionary.text", text)
        result = runner.invoke(app, ["init-thunderstore", "Fresh", "-p", "Fresh", "-d", "d"])
        assert result.exit_code == 0, result.output
        check = validators["website"]
        assert check("https://github.com/me/mod") is True and check("") is True
        assert check("github.com/me/mod") == ("Thunderstore accepts only an empty URL or an http, https, mailto "
                                              "or ipfs one")


class TestReadmeEncoding:
    def test_bom_is_stripped_in_the_zip_and_line_endings_kept(self, ready):
        releases, _ = ready
        (releases / "README.md").write_bytes(b"\xef\xbb\xbf# Ready\r\n\r\nDoes a thing.\r\n")
        result = runner.invoke(app, ["package", "Ready", "-y"])
        assert result.exit_code == 0, result.output
        with zipfile.ZipFile(releases / "Tester-Ready-1.0.0.zip") as z:
            assert z.read("README.md") == b"# Ready\r\n\r\nDoes a thing.\r\n"
        assert (releases / "README.md").read_bytes().startswith(b"\xef\xbb\xbf")

    def test_readme_that_is_not_utf8_is_refused(self, ready):
        releases, package_refused = ready
        (releases / "README.md").write_bytes(b"# Caf\xe9\n")
        package_refused(f"Error: {releases / 'README.md'} is not UTF-8 (byte 5: invalid continuation byte); "
                        f"re-save it as UTF-8")

    def test_check_lists_it_with_the_other_failures(self, ready):
        releases, _ = ready
        (releases / "README.md").write_bytes(b"# Caf\xe9\n")
        _edit_manifest(releases, description="x" * 251)
        result = run_bt(["package", "Ready", "--check", "--json"], releases.parent.parent, separate_stderr=True)
        assert result.returncode == 1
        failures = json.loads(result.stdout)["projects"][0]["failures"]
        assert failures == [f"{releases / 'README.md'} is not UTF-8 (byte 5: invalid continuation byte); "
                            f"re-save it as UTF-8", "manifest.json description is 251 characters; Thunderstore allows 250"]


class TestUnpublishedDependencyPin:
    WARNING = ("Warning: manifest.json's dependency RocketLib-RocketLib-2.4.4 pins RocketLib 2.4.4, above the latest "
               "published 2.0.0: Thunderstore refuses the upload until RocketLib 2.4.4 is published. Run "
               "'bt deps --refresh' if it has been published since the cache was fetched.")

    @pytest.fixture
    def pinned(self, bt_env):
        make_mod(bt_env, "Neighbor", manifest=False)
        return make_mod(bt_env, "Pinned", deps=["UMM-UMM-1.0.0", "RocketLib-RocketLib-2.4.4"])

    def test_package_warns_and_packages(self, pinned):
        result = runner.invoke(app, ["package", "Pinned", "-y"])
        assert result.exit_code == 0, result.output
        assert self.WARNING in " ".join(result.output.split())
        assert json.loads((pinned / "manifest.json").read_text())["dependencies"] == [
            "UMM-UMM-1.0.0", "RocketLib-RocketLib-2.4.4"]

    def test_check_warns_and_passes(self, pinned):
        result = run_bt(["package", "Pinned", "--check", "--json"], pinned.parent.parent, separate_stderr=True)
        assert result.returncode == 0, result.stderr
        project = json.loads(result.stdout)["projects"][0]
        assert project["failures"] == []
        assert self.WARNING.removeprefix("Warning: ") in project["warnings"]

    def test_published_pin_does_not_warn(self, bt_env):
        make_mod(bt_env, "Neighbor", manifest=False)
        make_mod(bt_env, "Pinned", deps=["UMM-UMM-1.0.0", "RocketLib-RocketLib-2.0.0"])
        result = runner.invoke(app, ["package", "Pinned", "--check"])
        assert result.exit_code == 0, result.output
        assert "pins" not in result.output
