"""Thunderstore's rules, checked before bt writes anything: init-thunderstore's names and package's inputs."""
import json

import pytest
from typer.testing import CliRunner

from broforce_tools.cli import app
from conftest import make_mod, make_release, png_bytes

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
    make_mod(bt_env, "Neighbour", manifest=False)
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
    make_mod(repo, "Neighbour", manifest=False)
    content = repo / name / "_ModContent"
    content.mkdir(parents=True)
    (content / f"{name}.mod.json").write_text(json.dumps({"Name": name, "Version": "1.0.0",
                                                          "BroMakerVersion": declared}))
    (content / f"{name}.dll").write_bytes(b"")
    (repo / name / f"{name}.csproj").write_text("<Project/>")
    return make_release(repo / "Releases" / name, name, deps=deps)


class TestBroMakerVersionRule:
    def test_declared_version_above_the_named_dependency_is_refused(self, bt_env):
        releases = _bro(bt_env, "HighBro", "9.0.0", ["UMM-UMM-1.0.0", "BroMaker-BroMaker-3.0.0"])
        result = runner.invoke(app, ["package", "HighBro", "-y"])
        assert result.exit_code == 1
        assert "declares BroMakerVersion 9.0.0, above the BroMaker 3.0.0 manifest.json depends on" in result.output
        assert not list(releases.glob("*.zip"))

    def test_declared_version_within_the_dependency_packages(self, bt_env):
        releases = _bro(bt_env, "FineBro", "2.5.0", ["UMM-UMM-1.0.0", "BroMaker-BroMaker-3.0.0"])
        result = runner.invoke(app, ["package", "FineBro", "-y"])
        assert result.exit_code == 0, result.output
        assert list(releases.glob("*.zip"))


class TestWardrobeRule:
    def _wardrobe(self, repo, wearer):
        make_mod(repo, "Neighbour", manifest=False)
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
