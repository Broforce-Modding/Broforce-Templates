"""Tests for bt search: the community listing filtered by text, deprecated packages left out."""
import errno
import json
import sys

import pytest
from typer.testing import CliRunner

from broforce_tools import cli, thunderstore
from broforce_tools.cli import app

runner = CliRunner()


def version_entry(number, description="", dependencies=(), active=True):
    return {"version_number": number, "is_active": active, "description": description,
            "dependencies": list(dependencies), "download_url": f"https://example.test/{number}"}


def package(full_name, *versions, deprecated=False):
    return {"full_name": full_name, "is_deprecated": deprecated, "versions": list(versions)}


LISTING = [
    package("Gorzontrok-RocketLib",
            version_entry("2.0.0", "Library for building mods", ["UMM-UMM-1.0.0"]),
            version_entry("2.1.0", "Shared modding library\twith\nawkward spacing", ["UMM-UMM-1.1.0", "Other-Dep-3.0.0"]),
            version_entry("3.0.0", "Newest but inactive", active=False)),
    package("Alex-Furibrosa", version_entry("1.4.0", "A bro with a ROCKETLIB-powered special", ["Gorzontrok-RocketLib-2.1.0"])),
    package("Alex-Captain", version_entry("0.9.0", "Flag waving", [])),
    package("Gone-RocketLibOld", version_entry("1.0.0", "Retired rocketlib fork"), deprecated=True),
]


@pytest.fixture
def listing(monkeypatch):
    monkeypatch.setattr(cli, "fetch_community_listing", lambda: LISTING)


def run_json(monkeypatch, capsys, *args):
    monkeypatch.setattr(sys, "argv", ["bt", "search", *args, "--json"])
    with pytest.raises(SystemExit) as exit_info:
        cli.run()
    captured = capsys.readouterr()
    return exit_info.value.code, captured.out, captured.err


def lines(result):
    return [line.split("\t") for line in result.output.splitlines()]


class TestPlain:
    def test_no_text_lists_every_package_but_the_deprecated_one(self, listing):
        result = runner.invoke(app, ["search"])
        assert result.exit_code == 0
        assert lines(result) == [
            ["Gorzontrok-RocketLib", "2.1.0", "Shared modding library with awkward spacing",
             "deps=UMM-UMM-1.1.0,Other-Dep-3.0.0"],
            ["Alex-Furibrosa", "1.4.0", "A bro with a ROCKETLIB-powered special", "deps=Gorzontrok-RocketLib-2.1.0"],
            ["Alex-Captain", "0.9.0", "Flag waving", "deps="],
        ]

    def test_text_matches_a_name_ignoring_case(self, listing):
        result = runner.invoke(app, ["search", "captain"])
        assert [line[0] for line in lines(result)] == ["Alex-Captain"]

    def test_text_matches_a_description_ignoring_case(self, listing):
        result = runner.invoke(app, ["search", "flag WAVING"])
        assert [line[0] for line in lines(result)] == ["Alex-Captain"]

    def test_text_matches_names_and_descriptions_together(self, listing):
        result = runner.invoke(app, ["search", "rocketlib"])
        assert [line[0] for line in lines(result)] == ["Gorzontrok-RocketLib", "Alex-Furibrosa"]

    def test_a_deprecated_package_stays_out_even_when_it_matches(self, listing):
        assert runner.invoke(app, ["search", "RocketLibOld"]).output == ""

    def test_the_description_is_the_latest_active_versions_not_an_older_one(self, listing):
        assert runner.invoke(app, ["search", "Library for building"]).output == ""

    def test_nothing_matching_prints_nothing_and_exits_zero(self, listing):
        result = runner.invoke(app, ["search", "no such package"])
        assert (result.exit_code, result.output) == (0, "")

    def test_a_package_with_no_active_version_lists_without_a_version(self, monkeypatch):
        monkeypatch.setattr(cli, "fetch_community_listing",
                            lambda: [package("A-Mod", version_entry("1.0.0", "d", active=False))])
        result = runner.invoke(app, ["search"])
        assert lines(result) == [["A-Mod", "", "", "deps="]]


class TestJson:
    def test_no_text_prints_one_document_and_nothing_on_stderr(self, listing, monkeypatch, capsys):
        code, out, err = run_json(monkeypatch, capsys)
        assert code == 0
        assert json.loads(out) == {"packages": [
            {"name": "Gorzontrok-RocketLib", "version": "2.1.0",
             "description": "Shared modding library\twith\nawkward spacing",
             "dependencies": ["UMM-UMM-1.1.0", "Other-Dep-3.0.0"]},
            {"name": "Alex-Furibrosa", "version": "1.4.0", "description": "A bro with a ROCKETLIB-powered special",
             "dependencies": ["Gorzontrok-RocketLib-2.1.0"]},
            {"name": "Alex-Captain", "version": "0.9.0", "description": "Flag waving", "dependencies": []},
        ]}
        assert err == ""

    def test_text_filters_by_name_and_description(self, listing, monkeypatch, capsys):
        code, out, err = run_json(monkeypatch, capsys, "rocketlib")
        assert code == 0
        assert [p["name"] for p in json.loads(out)["packages"]] == ["Gorzontrok-RocketLib", "Alex-Furibrosa"]

    def test_nothing_matching_is_an_empty_list(self, listing, monkeypatch, capsys):
        code, out, err = run_json(monkeypatch, capsys, "no such package")
        assert (code, json.loads(out)) == (0, {"packages": []})

    def test_the_text_may_follow_the_flag(self, listing, monkeypatch, capsys):
        monkeypatch.setattr(sys, "argv", ["bt", "search", "--json", "captain"])
        with pytest.raises(SystemExit) as exit_info:
            cli.run()
        assert exit_info.value.code == 0
        assert [p["name"] for p in json.loads(capsys.readouterr().out)["packages"]] == ["Alex-Captain"]


class TestUnreachable:
    def test_plain_prints_an_error_line_and_exits_one(self):
        result = runner.invoke(app, ["search"])
        assert result.exit_code == 1
        assert result.output.startswith("Error: Could not fetch the Thunderstore package list")

    def test_json_prints_an_error_document_on_stdout_and_the_line_on_stderr(self, monkeypatch, capsys):
        code, out, err = run_json(monkeypatch, capsys, "rocketlib")
        assert code == 1
        message = json.loads(out)["error"]
        assert message.startswith("Could not fetch the Thunderstore package list")
        assert f"Error: {message}" in err

    def test_a_cached_listing_is_not_used(self, isolated_cache, monkeypatch, capsys):
        thunderstore._write_cached_listing(str(isolated_cache / thunderstore.COMMUNITY_LISTING_FILE), LISTING)
        code, out, err = run_json(monkeypatch, capsys)
        assert code == 1
        assert "error" in json.loads(out)

    def test_a_listing_that_is_not_a_list_is_an_error(self, monkeypatch):
        monkeypatch.setattr(thunderstore, "_get", lambda url, timeout=0: b'{"not": "a list"}')
        result = runner.invoke(app, ["search"])
        assert result.exit_code == 1
        assert "Error: The Thunderstore package list is not a list" in result.output

    def test_a_file_error_is_an_error_line_with_exit_one(self, monkeypatch):
        def deny():
            raise PermissionError(errno.EACCES, "Permission denied", "/tmp/x")

        monkeypatch.setattr(cli, "fetch_community_listing", deny)
        result = runner.invoke(app, ["search"])
        assert result.exit_code == 1
        assert "Error: /tmp/x: Permission denied" in result.output
