"""Template anchors: what bt create and init-thunderstore require of the bundled templates, and the RocketLib insert."""
import os
import re
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from broforce_tools import prompts
from broforce_tools.cli import app
from broforce_tools.project_types import PROJECT_TYPES, README_ANCHORS, get_required_anchors
from broforce_tools.templates import (
    TemplateAnchorError,
    add_rocketlib_reference,
    missing_anchors,
)
from conftest import make_mod

runner = CliRunner()

TEMPLATES = Path(__file__).parent.parent.parent
UMM_LINE = re.compile(r'^([ \t]*)<Reference Include="UnityModManager">[ \t]*\n([ \t]*)<HintPath>', re.MULTILINE)


def _anchor_cases():
    for type_name, info in PROJECT_TYPES.items():
        for anchor in get_required_anchors(info, True):
            yield pytest.param(type_name, anchor, id=f"{type_name}-{anchor}")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _csproj(repo: Path, name: str) -> Path:
    return repo / name / name / f"{name}.csproj"


def _remove_anchor(template_root: Path, anchor: str) -> None:
    """Rewrite every text file under template_root so it no longer holds anchor."""
    if anchor == "<ProjectGuid> or SolutionGuid":
        edits = [(re.compile(r"<ProjectGuid>\{[0-9A-Fa-f-]{36}\}</ProjectGuid>"), ""),
                 (re.compile(r"SolutionGuid = \{[0-9A-Fa-f-]{36}\}"), "")]
    elif anchor == '<Reference Include="UnityModManager"> line':
        edits = [(re.compile(r'Include="UnityModManager"'), 'Include="UnityModMgr"')]
    else:
        edits = [(re.compile(re.escape(anchor)), "X")]
    for path in template_root.rglob("*"):
        if path.suffix in (".png", ".dll") or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        new = text
        for regex, replacement in edits:
            new = regex.sub(replacement, new)
        if new != text:
            path.write_text(new, encoding="utf-8")


@pytest.fixture
def templates_copy(monkeypatch, tmp_path):
    """A tmp copy of the bundled templates that tests may damage, set as BROFORCE_TEMPLATES_DIR."""
    root = tmp_path / "templates"
    root.mkdir()
    for name in ("Mod Template", "Bro Template", "Wardrobe Template", "JSON Bro Template", "ThunderstorePackage"):
        shutil.copytree(TEMPLATES / name, root / name, ignore=shutil.ignore_patterns("bin", "obj"))
    os.symlink(TEMPLATES / "Scripts", root / "Scripts")
    monkeypatch.setenv("BROFORCE_TEMPLATES_DIR", str(root))
    return root


def _create(repo_name_args, *extra):
    return runner.invoke(app, ["create", "-n", "Fresh", "-a", "A", "-o", "TestRepo", "-y",
                               "--no-thunderstore", *repo_name_args, *extra])


class TestBundledTemplatesHoldTheirAnchors:
    @pytest.mark.parametrize("type_name", list(PROJECT_TYPES))
    def test_each_type(self, type_name):
        info = PROJECT_TYPES[type_name]
        anchors = get_required_anchors(info, with_rocketlib=True)
        assert missing_anchors(str(TEMPLATES / info["template_dir_name"]), anchors, info["file_patterns"]) == []

    def test_readme(self):
        assert missing_anchors(str(TEMPLATES / "ThunderstorePackage"), README_ANCHORS, ["README.md"]) == []

    def test_lists_are_the_required_ones(self):
        assert get_required_anchors(PROJECT_TYPES["mod"], False) == [
            "Mod Template", "Mod_Template", "AUTHOR_NAME", "<ProjectGuid> or SolutionGuid"]
        assert get_required_anchors(PROJECT_TYPES["bro"], False) == [
            "Bro Template", "Bro_Template", "BroTemplate", "AUTHOR_NAME",
            "<ProjectGuid> or SolutionGuid"]
        assert get_required_anchors(PROJECT_TYPES["wardrobe"], True) == ["Wardrobe Template"]
        assert get_required_anchors(PROJECT_TYPES["json-bro"], True) == [
            "JSON Bro Template", "JSONBroTemplate", "AUTHOR_NAME"]
        assert README_ANCHORS == ["PROJECT_NAME", "DESCRIPTION_PLACEHOLDER", "FEATURES_PLACEHOLDER", "WEBSITE_URL"]
        assert len(get_required_anchors(PROJECT_TYPES["mod"], True)) == 5


class TestRocketLibReference:
    @pytest.mark.parametrize("type_name", ["mod", "bro"])
    def test_create_with_rocketlib_gives_one_reference_indented_like_the_umm_one(self, bt_env, type_name):
        result = runner.invoke(app, ["create", "-t", type_name, "-n", "Fresh", "-a", "A", "-o", "TestRepo",
                                     "-y", "--no-thunderstore", "-r"])
        assert result.exit_code == 0, result.output
        text = _read(_csproj(bt_env, "Fresh"))
        assert text.count('Include="RocketLib"') == 1
        umm = UMM_LINE.search(text)
        indent, child_indent = umm.group(1), umm.group(2)
        assert (f'{indent}<Reference Include="RocketLib">\n'
                f'{child_indent}<HintPath>$(RocketLibPath)</HintPath>\n'
                f'{indent}</Reference>\n'
                f'{indent}<Reference Include="UnityModManager">\n') in text
        assert "Added RocketLib reference" in result.output

    def test_matches_the_reference_line_whatever_its_indentation(self, tmp_path):
        for indent, child in (("\t\t", "\t\t\t"), ("  ", "    "), ("", "  ")):
            csproj = tmp_path / "P.csproj"
            csproj.write_text(f'<Project>\n{indent}<Reference Include="UnityModManager">\n'
                              f'{child}<HintPath>x</HintPath>\n{indent}</Reference>\n</Project>\n', encoding="utf-8")
            assert add_rocketlib_reference(str(csproj)) is True
            assert _read(csproj) == (
                f'<Project>\n{indent}<Reference Include="RocketLib">\n'
                f'{child}<HintPath>$(RocketLibPath)</HintPath>\n{indent}</Reference>\n'
                f'{indent}<Reference Include="UnityModManager">\n'
                f'{child}<HintPath>x</HintPath>\n{indent}</Reference>\n</Project>\n')

    def test_skips_a_csproj_that_already_references_rocketlib(self, tmp_path):
        csproj = tmp_path / "P.csproj"
        text = ('<Project>\n  <Reference Include="RocketLib">\n    <HintPath>x</HintPath>\n  </Reference>\n'
                '  <Reference Include="UnityModManager">\n    <HintPath>x</HintPath>\n  </Reference>\n</Project>\n')
        csproj.write_text(text, encoding="utf-8")
        assert add_rocketlib_reference(str(csproj)) is False
        assert _read(csproj) == text

    def test_a_csproj_without_the_reference_line_is_a_missing_anchor(self, tmp_path):
        csproj = tmp_path / "P.csproj"
        csproj.write_text("<Project/>\n", encoding="utf-8")
        with pytest.raises(TemplateAnchorError):
            add_rocketlib_reference(str(csproj))

    def test_create_notes_a_template_that_already_references_rocketlib(self, bt_env, templates_copy):
        csproj = templates_copy / "Mod Template" / "Mod Template" / "Mod Template.csproj"
        text = _read(csproj)
        csproj.write_text(text.replace('    <Reference Include="UnityModManager">',
                                       '    <Reference Include="RocketLib">\n      <HintPath>x</HintPath>\n'
                                       '    </Reference>\n    <Reference Include="UnityModManager">'),
                          encoding="utf-8")
        result = _create(["-t", "mod"], "-r")
        assert result.exit_code == 0, result.output
        assert "already references RocketLib" in result.output
        assert _read(_csproj(bt_env, "Fresh")).count('Include="RocketLib"') == 1


class TestMatching:
    def test_an_anchor_needs_one_file_not_every_pattern(self, tmp_path):
        (tmp_path / "a.csproj").write_text("nothing", encoding="utf-8")
        (tmp_path / "b.json").write_text("ANCHOR", encoding="utf-8")
        assert missing_anchors(str(tmp_path), ["ANCHOR"], ["*.csproj", "*.json"]) == []

    def test_files_outside_the_patterns_do_not_count(self, tmp_path):
        (tmp_path / "a.txt").write_text("ANCHOR", encoding="utf-8")
        assert missing_anchors(str(tmp_path), ["ANCHOR", "OTHER"], ["*.json"]) == ["ANCHOR", "OTHER"]


class TestMissingAnchorFailsBeforeAnyWrite:
    @pytest.mark.parametrize("type_name,anchor", list(_anchor_cases()))
    def test_create(self, bt_env, templates_copy, type_name, anchor):
        info = PROJECT_TYPES[type_name]
        _remove_anchor(templates_copy / info["template_dir_name"], anchor)
        with_rocketlib = anchor in info["rocketlib_anchors"]
        result = _create(["-t", type_name], *(["-r"] if with_rocketlib else []))
        assert result.exit_code == 1
        assert f"Error: template '{info['template_dir_name']}' is missing the anchor '{anchor}'" in result.output
        assert "Traceback" not in result.output
        assert list(bt_env.rglob("*")) == []

    def test_a_template_with_no_guid_fails_the_same_way(self, bt_env, templates_copy):
        _remove_anchor(templates_copy / "Bro Template", "<ProjectGuid> or SolutionGuid")
        result = _create(["-t", "bro"])
        assert result.exit_code == 1
        assert "Error: template 'Bro Template' is missing the anchor '<ProjectGuid> or SolutionGuid'" in result.output
        assert "Traceback" not in result.output
        assert list(bt_env.rglob("*")) == []

    def test_every_missing_anchor_is_named(self, bt_env, templates_copy):
        _remove_anchor(templates_copy / "Mod Template", "AUTHOR_NAME")
        _remove_anchor(templates_copy / "Mod Template", "Mod_Template")
        result = _create(["-t", "mod"])
        assert "anchor 'Mod_Template'" in result.output and "anchor 'AUTHOR_NAME'" in result.output

    def test_rocketlib_anchor_is_not_required_without_the_flag(self, bt_env, templates_copy):
        _remove_anchor(templates_copy / "Mod Template", '<Reference Include="UnityModManager"> line')
        result = _create(["-t", "mod"])
        assert result.exit_code == 0, result.output

    def test_create_with_thunderstore_checks_the_readme_too(self, bt_env, templates_copy, monkeypatch):
        _remove_anchor(templates_copy / "ThunderstorePackage", "FEATURES_PLACEHOLDER")
        monkeypatch.setattr(prompts, "confirm", lambda message, hint, default=False: "Thunderstore" in message)
        result = runner.invoke(app, ["create", "-t", "mod", "-n", "Fresh", "-a", "A", "-o", "TestRepo"])
        assert result.exit_code == 1
        assert "Error: template 'ThunderstorePackage' is missing the anchor 'FEATURES_PLACEHOLDER'" in result.output
        assert list(bt_env.rglob("*")) == []

    def test_a_late_guid_miss_is_reported_without_a_traceback(self, bt_env, monkeypatch):
        def no_guids(path):
            raise TemplateAnchorError("<ProjectGuid> or SolutionGuid")

        monkeypatch.setattr("broforce_tools.cli.regenerate_guids", no_guids)
        result = _create(["-t", "mod"])
        assert result.exit_code == 1
        assert "Error: template 'Mod Template' is missing the anchor" in result.output
        assert "Traceback" not in result.output
        assert not (bt_env / "Fresh").exists()
        assert not (bt_env / "Releases" / "Fresh").exists()


class TestInitThunderstoreReadmeAnchors:
    @pytest.mark.parametrize("anchor", README_ANCHORS)
    def test_a_missing_readme_anchor_writes_nothing(self, bt_env, templates_copy, anchor):
        _remove_anchor(templates_copy / "ThunderstorePackage", anchor)
        make_mod(bt_env, "Bare", manifest=False)
        before = sorted(bt_env.rglob("*"))
        result = runner.invoke(app, ["init-thunderstore", "Bare", "-y", "-d", "d"])
        assert result.exit_code == 1
        assert f"Error: template 'ThunderstorePackage' is missing the anchor '{anchor}'" in result.output
        assert "Traceback" not in result.output
        assert sorted(bt_env.rglob("*")) == before
        assert not (bt_env / "Releases").exists()

    def test_the_rerun_after_the_template_is_fixed_works(self, bt_env, templates_copy):
        readme = templates_copy / "ThunderstorePackage" / "README.md"
        good = _read(readme)
        readme.write_text(good.replace("WEBSITE_URL", "x"), encoding="utf-8")
        make_mod(bt_env, "Bare", manifest=False)
        assert runner.invoke(app, ["init-thunderstore", "Bare", "-y", "-d", "d"]).exit_code == 1
        readme.write_text(good, encoding="utf-8")
        result = runner.invoke(app, ["init-thunderstore", "Bare", "-y", "-d", "d"])
        assert result.exit_code == 0, result.output
        assert (bt_env / "Releases" / "Bare" / "manifest.json").exists()

    def test_an_existing_readme_needs_no_template_anchors(self, bt_env, templates_copy):
        _remove_anchor(templates_copy / "ThunderstorePackage", "WEBSITE_URL")
        make_mod(bt_env, "Bare", manifest=False)
        releases = bt_env / "Releases" / "Bare"
        releases.mkdir(parents=True)
        (releases / "README.md").write_text("mine", encoding="utf-8")
        result = runner.invoke(app, ["init-thunderstore", "Bare", "-y", "-d", "d"])
        assert result.exit_code == 0, result.output
        assert _read(releases / "README.md") == "mine"
