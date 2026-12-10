"""Tests for templates module - file operations and build props resolution."""
import os
import stat

import pytest

from broforce_tools.templates import (
    TemplateAnchorError,
    copy_file,
    copy_template,
    copyanything,
    regenerate_guids,
    find_replace,
    resolve_build_props,
)
from conftest import NO_FOLDER_PERMISSIONS, game_libs


class TestFindReplace:
    def test_replaces_in_matching_files(self, tmp_path):
        (tmp_path / "test.txt").write_text("Hello World")
        find_replace(str(tmp_path), "World", "Python", "*.txt")
        assert (tmp_path / "test.txt").read_text() == "Hello Python"

    def test_skips_non_matching_patterns(self, tmp_path):
        (tmp_path / "test.cs").write_text("Hello World")
        find_replace(str(tmp_path), "World", "Python", "*.txt")
        assert (tmp_path / "test.cs").read_text() == "Hello World"

    def test_recurses_into_subdirs(self, tmp_path):
        sub = tmp_path / "subdir"
        sub.mkdir()
        (sub / "test.txt").write_text("Hello World")
        find_replace(str(tmp_path), "World", "Python", "*.txt")
        assert (sub / "test.txt").read_text() == "Hello Python"

    def test_no_double_processing(self, tmp_path):
        """Verify files aren't processed multiple times (regression test for removed recursive call)."""
        sub = tmp_path / "sub1" / "sub2"
        sub.mkdir(parents=True)
        (sub / "test.txt").write_text("AAA")
        find_replace(str(tmp_path), "A", "AB", "*.txt")
        content = (sub / "test.txt").read_text()
        assert content == "ABABAB"

    def test_multiple_files(self, tmp_path):
        (tmp_path / "a.txt").write_text("old")
        (tmp_path / "b.txt").write_text("old value")
        find_replace(str(tmp_path), "old", "new", "*.txt")
        assert (tmp_path / "a.txt").read_text() == "new"
        assert (tmp_path / "b.txt").read_text() == "new value"


class TestCopyTemplate:
    RENAMES = [("Mod Template", "My Mod"), ("ModTemplate", "MyMod")]

    def test_file_names_are_replaced(self, tmp_path):
        src = tmp_path / "src"
        src.mkdir()
        (src / "Mod Template.sln").write_text("solution")
        (src / "ModTemplate.cs").write_text("code")
        (src / "Bro Template.mod.json").write_text("{}")
        dst = tmp_path / "dst"
        copy_template(str(src), str(dst), self.RENAMES + [("Bro Template", "My Bro")])
        assert sorted(p.name for p in dst.iterdir()) == ["My Bro.mod.json", "My Mod.sln", "MyMod.cs"]
        assert (dst / "My Mod.sln").read_text() == "solution"

    def test_folder_names_are_replaced_at_any_depth(self, tmp_path):
        src = tmp_path / "src"
        inner = src / "Mod Template" / "Mod Template"
        inner.mkdir(parents=True)
        (inner / "Mod Template.csproj").write_text("project")
        (src / "ModTemplate").mkdir()
        dst = tmp_path / "dst"
        copy_template(str(src), str(dst), self.RENAMES)
        assert (dst / "My Mod" / "My Mod" / "My Mod.csproj").read_text() == "project"
        assert (dst / "MyMod").is_dir()
        assert sorted(p.name for p in dst.iterdir()) == ["My Mod", "MyMod"]

    def test_names_without_the_placeholder_are_left(self, tmp_path):
        src = tmp_path / "src"
        (src / "Properties").mkdir(parents=True)
        (src / "Properties" / "AssemblyInfo.cs").write_text("info")
        (src / "Mod Templates").mkdir()
        (src / "Mod Template").write_text("no extension")
        (src / "Main.cs").write_text("main")
        dst = tmp_path / "dst"
        copy_template(str(src), str(dst), self.RENAMES)
        assert sorted(p.name for p in dst.iterdir()) == ["Main.cs", "Mod Template", "Mod Templates", "Properties"]
        assert (dst / "Properties" / "AssemblyInfo.cs").read_text() == "info"

    def test_renames_apply_in_order(self, tmp_path):
        src = tmp_path / "src"
        (src / "A").mkdir(parents=True)
        (src / "A.cs").write_text("code")
        dst = tmp_path / "dst"
        copy_template(str(src), str(dst), [("A", "B"), ("B", "C")])
        assert sorted(p.name for p in dst.iterdir()) == ["C", "C.cs"]

    def test_build_output_ide_files_and_assemblies_are_left_out(self, tmp_path):
        src = tmp_path / "src"
        for name in ("bin", "obj", ".idea", ".vs"):
            (src / name).mkdir(parents=True)
            (src / name / "artifact.txt").write_text("ignore")
        (src / "Sub" / "obj").mkdir(parents=True)
        (src / "Sub" / "code.cs").write_text("keep")
        for name in ("Mod.dll", "Mod.pdb", "Mod.suo", "Mod.csproj.user"):
            (src / name).write_bytes(b"x")
        (src / "Info.json").write_text("{}")
        dst = tmp_path / "dst"
        copy_template(str(src), str(dst), self.RENAMES)
        assert sorted(p.name for p in dst.iterdir()) == ["Info.json", "Sub"]
        assert sorted(p.name for p in (dst / "Sub").iterdir()) == ["code.cs"]

    def test_copies_of_read_only_files_are_writable(self, tmp_path):
        src = tmp_path / "src"
        src.mkdir()
        f = src / "Mod Template.csproj"
        f.write_text("data")
        f.chmod(stat.S_IRUSR)
        dst = tmp_path / "dst"
        copy_template(str(src), str(dst), self.RENAMES)
        assert (dst / "My Mod.csproj").stat().st_mode & stat.S_IWUSR

    @NO_FOLDER_PERMISSIONS
    def test_copies_of_read_only_folders_are_writable(self, tmp_path):
        src = tmp_path / "src"
        sub = src / "Mod Template"
        sub.mkdir(parents=True)
        (sub / "Main.cs").write_text("code")
        sub.chmod(stat.S_IRUSR | stat.S_IXUSR)
        try:
            dst = tmp_path / "dst"
            copy_template(str(src), str(dst), self.RENAMES)
        finally:
            sub.chmod(stat.S_IRWXU)
        assert (dst / "My Mod").stat().st_mode & stat.S_IWUSR


class TestCopyanything:
    def test_copies_directory(self, tmp_path):
        src = tmp_path / "src"
        src.mkdir()
        (src / "file.txt").write_text("hello")
        dst = tmp_path / "dst"
        copyanything(str(src), str(dst))
        assert (dst / "file.txt").read_text() == "hello"

    def test_ignores_vs_files(self, tmp_path):
        src = tmp_path / "src"
        src.mkdir()
        (src / "file.txt").write_text("keep")
        (src / "file.suo").write_text("ignore")
        (src / "file.user").write_text("ignore")
        vs_dir = src / ".vs"
        vs_dir.mkdir()
        (vs_dir / "settings.json").write_text("ignore")
        dst = tmp_path / "dst"
        copyanything(str(src), str(dst))
        assert (dst / "file.txt").exists()
        assert not (dst / "file.suo").exists()
        assert not (dst / "file.user").exists()
        assert not (dst / ".vs").exists()

    def test_ignores_build_and_ide_dirs(self, tmp_path):
        src = tmp_path / "src"
        src.mkdir()
        (src / "Project.csproj").write_text("keep")
        for name in ("bin", "obj", ".idea"):
            d = src / name
            d.mkdir()
            (d / "artifact.txt").write_text("ignore")
        nested = src / "Sub"
        nested.mkdir()
        (nested / "code.cs").write_text("keep")
        (nested / "obj").mkdir()
        (nested / "obj" / "artifact.txt").write_text("ignore")
        dst = tmp_path / "dst"
        copyanything(str(src), str(dst))
        assert (dst / "Project.csproj").exists()
        assert (dst / "Sub" / "code.cs").exists()
        assert not (dst / "bin").exists()
        assert not (dst / "obj").exists()
        assert not (dst / ".idea").exists()
        assert not (dst / "Sub" / "obj").exists()

    def test_makes_writable(self, tmp_path):
        src = tmp_path / "src"
        src.mkdir()
        f = src / "readonly.txt"
        f.write_text("data")
        f.chmod(stat.S_IRUSR)
        dst = tmp_path / "dst"
        copyanything(str(src), str(dst))
        dst_file = dst / "readonly.txt"
        assert dst_file.stat().st_mode & stat.S_IWUSR

    def test_keeps_assemblies(self, tmp_path):
        src = tmp_path / "src"
        src.mkdir()
        (src / "Mod.dll").write_bytes(b"x")
        copyanything(str(src), str(tmp_path / "dst"))
        assert (tmp_path / "dst" / "Mod.dll").exists()


class TestCopyFile:
    def test_copy_of_a_read_only_file_is_writable(self, tmp_path):
        src = tmp_path / "src.targets"
        src.write_text("data")
        src.chmod(stat.S_IRUSR)
        dst = tmp_path / "dst.targets"
        copy_file(str(src), str(dst))
        assert dst.read_text() == "data"
        assert dst.stat().st_mode & stat.S_IWUSR


class TestRegenerateGuids:
    OLD_PROJECT = "52724136-162B-41E7-94F7-EA1E65B59A0C"
    OLD_SOLUTION = "082FDE00-FA5B-42E7-823D-6F1FA64169EF"
    CSHARP_TYPE = "FAE04EC0-301F-11D3-BF4B-00C04F79EFBC"

    def test_replaces_project_and_solution_guids_everywhere(self, tmp_path):
        (tmp_path / "P.csproj").write_text(f"<ProjectGuid>{{{self.OLD_PROJECT}}}</ProjectGuid>")
        (tmp_path / "P.sln").write_text(
            f'Project("{{{self.CSHARP_TYPE}}}") = "P", "P.csproj", "{{{self.OLD_PROJECT}}}"\r\n'
            f"{{{self.OLD_PROJECT}}}.Debug|Any CPU.ActiveCfg = Debug|Any CPU\r\n"
            f"SolutionGuid = {{{self.OLD_SOLUTION}}}\r\n"
        )
        (tmp_path / "AssemblyInfo.cs").write_text(f'[assembly: Guid( "{self.OLD_PROJECT.lower()}" )]')
        regenerate_guids(str(tmp_path))

        csproj = (tmp_path / "P.csproj").read_text()
        sln = (tmp_path / "P.sln").read_bytes().decode()
        info = (tmp_path / "AssemblyInfo.cs").read_text()
        new_project = csproj.split("{")[1].split("}")[0]
        assert new_project != self.OLD_PROJECT and new_project == new_project.upper()
        assert self.OLD_PROJECT not in sln and self.OLD_SOLUTION not in sln
        assert sln.count(new_project) == 2
        assert self.CSHARP_TYPE in sln
        assert "\r\n" in sln
        assert f'"{new_project.lower()}"' in info

    def test_no_guids_is_a_missing_anchor_and_leaves_files_alone(self, tmp_path):
        (tmp_path / "a.cs").write_text("class A {}")
        with pytest.raises(TemplateAnchorError):
            regenerate_guids(str(tmp_path))
        assert (tmp_path / "a.cs").read_text() == "class A {}"


MSBUILD_NS = "http://schemas.microsoft.com/developer/msbuild/2003"


def write_props(path, body, namespace=True):
    """A props file holding body inside its Project element."""
    path.parent.mkdir(parents=True, exist_ok=True)
    xmlns = f' xmlns="{MSBUILD_NS}"' if namespace else ""
    path.write_text(f'<?xml version="1.0" encoding="utf-8"?>\n<Project{xmlns}>\n{body}\n</Project>\n')
    return path


@pytest.fixture
def layout(tmp_path, monkeypatch):
    """repos/Repo with its Scripts/BroforceModBuild.targets, HOME under tmp_path, and Linux defaults."""
    monkeypatch.setattr("broforce_tools.templates.is_windows", lambda: False)
    monkeypatch.delenv("OS", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    repo = tmp_path / "repos" / "Repo"
    (repo / "Scripts").mkdir(parents=True)
    (repo / "Scripts" / "BroforceModBuild.targets").write_text("<Project/>")
    return repo


class TestResolveBuildProps:
    def test_reads_property_groups_and_skips_a_target(self, layout):
        global_props = write_props(layout.parent / "BroforceGlobal.props", """
  <PropertyGroup>
    <BroforcePath>/game/UMM/</BroforcePath>
  </PropertyGroup>
  <Target Name="Guard" BeforeTargets="Build" Condition="'$(CLAUDECODE)' != ''">
    <PropertyGroup><LibPath>/from/target</LibPath></PropertyGroup>
    <Error Code="BRO0015" Text="no" />
  </Target>""")
        props = resolve_build_props(str(layout / "Scripts"))
        assert props.get("BroforcePath") == "/game/UMM/"
        assert props.get("LibPath") == str(layout.parent / "BroforceMods" / "libs")
        assert props.set_by_props == {"BroforcePath"}
        assert props.props_files == [str(global_props)]
        assert props.parse_errors == () and props.skipped == ()

    def test_reads_a_props_file_without_the_msbuild_namespace(self, layout):
        write_props(layout / "LocalBroforcePath.props",
                    "<PropertyGroup><BroforcePath>/plain</BroforcePath></PropertyGroup>", namespace=False)
        assert resolve_build_props(str(layout / "Scripts")).get("BroforcePath") == "/plain"

    def test_expands_an_earlier_property_and_the_environment(self, layout, monkeypatch):
        monkeypatch.setenv("BT_TEST_GAMES", "/games")
        write_props(layout / "LocalBroforcePath.props", """
  <PropertyGroup>
    <BroforcePath>$(BT_TEST_GAMES)/Broforce</BroforcePath>
    <RocketLibPath>$(BroforcePath)/custom/RocketLib.dll</RocketLibPath>
    <LibPath>$(BT_TEST_UNSET_VARIABLE)/libs</LibPath>
  </PropertyGroup>""")
        props = resolve_build_props(str(layout / "Scripts"))
        assert props.get("BroforcePath") == "/games/Broforce"
        assert props.get("RocketLibPath") == "/games/Broforce/custom/RocketLib.dll"
        assert props.get("LibPath") == "/libs"

    def test_msbuildthisfiledirectory_is_the_props_files_own_folder(self, layout):
        write_props(layout.parent / "BroforceGlobal.props",
                    "<PropertyGroup><LibPath>$(MSBuildThisFileDirectory)BroforceMods/libs</LibPath></PropertyGroup>")
        write_props(layout / "LocalBroforcePath.props",
                    "<PropertyGroup><BroMakerLibPath>$(MSBuildThisFileDirectory)../Bro-Maker/B.dll"
                    "</BroMakerLibPath></PropertyGroup>")
        props = resolve_build_props(str(layout / "Scripts"))
        assert props.get("LibPath") == f"{layout.parent}{os.sep}BroforceMods/libs"
        assert props.get("BroMakerLibPath") == f"{layout}{os.sep}../Bro-Maker/B.dll"

    def test_local_props_override_global_props(self, layout):
        write_props(layout.parent / "BroforceGlobal.props",
                    "<PropertyGroup><BroforcePath>/global</BroforcePath><LibPath>/global/libs</LibPath>"
                    "<RocketLibPath>/global/R.dll</RocketLibPath></PropertyGroup>")
        write_props(layout / "LocalBroforcePath.props",
                    "<PropertyGroup><BroforcePath>/local</BroforcePath>"
                    "<BroMakerLibPath>$(LibPath)/B.dll</BroMakerLibPath></PropertyGroup>")
        props = resolve_build_props(str(layout / "Scripts"))
        assert props.get("BroforcePath") == "/local"
        assert props.get("LibPath") == "/global/libs"
        assert props.get("RocketLibPath") == "/global/R.dll"
        assert props.get("BroMakerLibPath") == "/global/libs/B.dll"
        assert props.global_props == str(layout.parent / "BroforceGlobal.props")
        assert props.local_props == str(layout / "LocalBroforcePath.props")

    def test_conditions_on_an_earlier_property(self, layout):
        write_props(layout.parent / "BroforceGlobal.props",
                    "<PropertyGroup><BroforcePath>/global</BroforcePath></PropertyGroup>")
        write_props(layout / "LocalBroforcePath.props", """
  <PropertyGroup>
    <BroforcePath Condition="'$(BroforcePath)' == ''">/local</BroforcePath>
    <LibPath Condition=" '$(BroforcePath)' != '' AND '$(OS)' != 'Windows_NT' ">/set/libs</LibPath>
  </PropertyGroup>
  <PropertyGroup Condition="'$(broforcepath)' == '/GLOBAL'">
    <RocketLibPath>/r.dll</RocketLibPath>
  </PropertyGroup>""")
        props = resolve_build_props(str(layout / "Scripts"))
        assert props.get("BroforcePath") == "/global"
        assert props.get("LibPath") == "/set/libs"
        assert props.get("RocketLibPath") == "/r.dll"
        assert props.parse_errors == () and props.skipped == ()

    def test_condition_it_cannot_evaluate_skips_the_property_with_a_warning(self, layout):
        write_props(layout / "LocalBroforcePath.props", """
  <PropertyGroup>
    <BroforcePath Condition="$([MSBuild]::IsOSPlatform('Linux'))">/linux</BroforcePath>
  </PropertyGroup>""")
        props = resolve_build_props(str(layout / "Scripts"))
        assert not props.is_set_by_props("BroforcePath")
        assert props.parse_errors == ()
        assert len(props.skipped) == 1 and "BroforcePath skipped" in props.skipped[0]

    def test_unparseable_props_file_is_found_with_a_warning(self, layout):
        (layout / "LocalBroforcePath.props").write_text("not xml")
        props = resolve_build_props(str(layout / "Scripts"))
        assert props.props_files == [str(layout / "LocalBroforcePath.props")]
        assert [path for path, _ in props.parse_errors] == [str(layout / "LocalBroforcePath.props")]
        assert props.skipped == ()


class TestResolveBuildPropsDefaults:
    def test_broforcepath_defaults_to_the_linux_steam_folder_and_is_not_set_by_props(self, layout, tmp_path):
        write_props(layout / "LocalBroforcePath.props", "<PropertyGroup><LibPath>/l</LibPath></PropertyGroup>")
        props = resolve_build_props(str(layout / "Scripts"))
        assert props.get("BroforcePath") == f"{tmp_path / 'home'}/.steam/steam/steamapps/common/Broforce"
        assert not props.is_set_by_props("BroforcePath")
        assert props.is_set_by_props("LibPath")

    def test_broforcepath_defaults_to_the_windows_steam_folder(self, layout, monkeypatch):
        monkeypatch.setattr("broforce_tools.templates.is_windows", lambda: True)
        props = resolve_build_props(str(layout / "Scripts"))
        assert props.get("BroforcePath") == r"C:\Program Files (x86)\Steam\steamapps\common\Broforce"
        assert props.set_by_props == frozenset()

    def test_empty_broforcepath_in_props_takes_the_default(self, layout, tmp_path):
        write_props(layout / "LocalBroforcePath.props", "<PropertyGroup><BroforcePath></BroforcePath></PropertyGroup>")
        props = resolve_build_props(str(layout / "Scripts"))
        assert props.get("BroforcePath") == f"{tmp_path / 'home'}/.steam/steam/steamapps/common/Broforce"
        assert not props.is_set_by_props("BroforcePath")

    def test_libpath_under_the_folder_holding_global_props(self, layout, tmp_path):
        write_props(tmp_path / "BroforceGlobal.props", "")
        write_props(layout / "LocalBroforcePath.props", "")
        props = resolve_build_props(str(layout / "Scripts"))
        assert props.get("BroforceReposRoot") == str(tmp_path)
        assert props.get("LibPath") == str(tmp_path / "BroforceMods" / "libs")

    def test_libpath_under_the_folder_above_local_props(self, layout):
        write_props(layout / "LocalBroforcePath.props", "")
        props = resolve_build_props(str(layout / "Scripts"))
        assert props.get("LibPath") == str(layout.parent / "BroforceMods" / "libs")

    def test_the_environments_libpath_takes_the_default(self, layout, monkeypatch):
        monkeypatch.setenv("LIBPATH", r"C:\Windows\Microsoft.NET\Framework\v4.0.30319")
        write_props(layout / "LocalBroforcePath.props", "")
        props = resolve_build_props(str(layout / "Scripts"))
        assert props.get("LibPath") == str(layout.parent / "BroforceMods" / "libs")
        assert not props.is_set_by_props("LibPath")
        assert props.get("_LibPathUserSet") is None

    def test_a_props_libpath_wins_over_the_environments_libpath(self, layout, monkeypatch):
        monkeypatch.setenv("LIBPATH", r"C:\Windows\Microsoft.NET\Framework\v4.0.30319")
        write_props(layout / "LocalBroforcePath.props", "<PropertyGroup><LibPath>/l</LibPath></PropertyGroup>")
        props = resolve_build_props(str(layout / "Scripts"))
        assert props.get("LibPath") == "/l"
        assert props.is_set_by_props("LibPath")
        assert props.get("_LibPathUserSet") == "true"

    def test_a_props_libpath_equal_to_the_environments_libpath_takes_the_default(self, layout, monkeypatch):
        monkeypatch.setenv("LIBPATH", "/Framework")
        write_props(layout / "LocalBroforcePath.props",
                    "<PropertyGroup><LibPath>/framework</LibPath></PropertyGroup>")
        props = resolve_build_props(str(layout / "Scripts"))
        assert props.get("LibPath") == str(layout.parent / "BroforceMods" / "libs")
        assert not props.is_set_by_props("LibPath")

    def test_libpath_under_the_repos_parent_without_props(self, layout):
        project = layout / "Proj" / "Proj"
        project.mkdir(parents=True)
        props = resolve_build_props(str(project))
        assert props.props_files == []
        assert props.get("LibPath") == str(layout.parent / "BroforceMods" / "libs")

    @pytest.mark.parametrize("source", ["global props", "local props", "environment"])
    def test_the_repos_own_libs_win_over_a_set_libpath(self, layout, monkeypatch, source):
        game_libs(layout)
        if source == "global props":
            write_props(layout.parent / "BroforceGlobal.props", "<PropertyGroup><LibPath>/g</LibPath></PropertyGroup>")
        elif source == "local props":
            write_props(layout / "LocalBroforcePath.props", "<PropertyGroup><LibPath>/l</LibPath></PropertyGroup>")
        else:
            monkeypatch.setenv("LibPath", "/e")
        props = resolve_build_props(str(layout / "Scripts"))
        assert props.get("LibPath") == str(layout / "libs")

    def test_the_repos_own_libs_are_found_from_a_project_folder(self, layout):
        game_libs(layout)
        project = layout / "Proj" / "Proj"
        project.mkdir(parents=True)
        assert resolve_build_props(str(project)).get("LibPath") == str(layout / "libs")

    def test_a_worktree_takes_its_own_libs_over_the_main_checkouts(self, layout):
        game_libs(layout)
        write_props(layout.parent / "BroforceGlobal.props",
                    f"<PropertyGroup><LibPath>{layout / 'libs'}</LibPath></PropertyGroup>")
        worktree = layout / ".worktrees" / "wt"
        (worktree / "Scripts").mkdir(parents=True)
        (worktree / "Scripts" / "BroforceModBuild.targets").write_text("<Project/>")
        game_libs(worktree)
        assert resolve_build_props(str(worktree / "Scripts")).get("LibPath") == str(worktree / "libs")

    def test_a_worktree_without_libs_keeps_the_props_libpath(self, layout):
        game_libs(layout)
        write_props(layout / "LocalBroforcePath.props", "<PropertyGroup><LibPath>/l</LibPath></PropertyGroup>")
        worktree = layout / ".worktrees" / "wt"
        (worktree / "Scripts").mkdir(parents=True)
        (worktree / "Scripts" / "BroforceModBuild.targets").write_text("<Project/>")
        props = resolve_build_props(str(worktree / "Scripts"))
        assert props.get("LibPath") == "/l"
        assert props.get("_LibPathUserSet") == "true"

    def test_own_libs_without_the_game_dll_keep_the_props_libpath(self, layout):
        (layout / "libs").mkdir()
        (layout / "libs" / "Other.dll").write_bytes(b"")
        write_props(layout / "LocalBroforcePath.props", "<PropertyGroup><LibPath>/l</LibPath></PropertyGroup>")
        props = resolve_build_props(str(layout / "Scripts"))
        assert props.get("LibPath") == "/l"
        assert props.get("_LibPathUserSet") == "true"

    def test_own_libs_without_the_game_dll_keep_the_default(self, layout):
        (layout / "libs").mkdir()
        props = resolve_build_props(str(layout / "Scripts"))
        assert props.get("LibPath") == str(layout.parent / "BroforceMods" / "libs")
        assert props.get("_LibPathUserSet") is None

    def library_at(self, layout, tmp_path, *installed):
        """The resolved BroMakerLibPath and RocketLibPath with empty DLLs at the given paths under Mods."""
        game = tmp_path / "game"
        write_props(layout / "LocalBroforcePath.props",
                    f"<PropertyGroup><BroforcePath>{game}{os.sep}</BroforcePath></PropertyGroup>")
        mods = game / "Mods"
        for rel in installed:
            dll = mods.joinpath(*rel.split("/"))
            dll.parent.mkdir(parents=True, exist_ok=True)
            dll.write_bytes(b"")
        props = resolve_build_props(str(layout / "Scripts"))
        assert not props.is_set_by_props("BroMakerLibPath") and not props.is_set_by_props("RocketLibPath")
        return mods, props.get("BroMakerLibPath"), props.get("RocketLibPath")

    def test_with_nothing_installed_library_paths_fall_back_to_the_source_build(self, layout, tmp_path):
        mods, bromaker, rocketlib = self.library_at(layout, tmp_path)
        assert bromaker == str(mods / "BroMaker" / "BroMakerLib.dll")
        assert rocketlib == str(mods / "RocketLib" / "RocketLib.dll")

    def test_source_builds_are_found(self, layout, tmp_path):
        mods, bromaker, rocketlib = self.library_at(
            layout, tmp_path, "BroMaker/BroMakerLib.dll", "RocketLib/RocketLib.dll")
        assert bromaker == str(mods / "BroMaker" / "BroMakerLib.dll")
        assert rocketlib == str(mods / "RocketLib" / "RocketLib.dll")

    @pytest.mark.parametrize("bromaker_folder, rocketlib_folder", [
        ("BroMakerLib", "RocketLib"),
        ("BroMaker", "SomethingElse"),
    ])
    def test_a_thunderstore_install_is_found_in_whatever_folder_it_holds(self, layout, tmp_path, bromaker_folder,
                                                                         rocketlib_folder):
        mods, bromaker, rocketlib = self.library_at(
            layout, tmp_path, f"BroMaker-BroMaker/{bromaker_folder}/BroMakerLib.dll",
            f"RocketLib-RocketLib/{rocketlib_folder}/RocketLib.dll")
        assert bromaker == str(mods / "BroMaker-BroMaker" / bromaker_folder / "BroMakerLib.dll")
        assert rocketlib == str(mods / "RocketLib-RocketLib" / rocketlib_folder / "RocketLib.dll")

    def test_a_source_build_wins_over_a_thunderstore_install(self, layout, tmp_path):
        mods, bromaker, rocketlib = self.library_at(
            layout, tmp_path, "BroMaker/BroMakerLib.dll", "BroMaker-BroMaker/BroMakerLib/BroMakerLib.dll",
            "RocketLib/RocketLib.dll", "RocketLib-RocketLib/RocketLib/RocketLib.dll")
        assert bromaker == str(mods / "BroMaker" / "BroMakerLib.dll")
        assert rocketlib == str(mods / "RocketLib" / "RocketLib.dll")

    def test_a_thunderstore_dll_not_one_folder_down_is_not_found(self, layout, tmp_path):
        mods, bromaker, rocketlib = self.library_at(
            layout, tmp_path, "BroMaker-BroMaker/BroMakerLib.dll", "RocketLib-RocketLib/a/b/RocketLib.dll")
        assert bromaker == str(mods / "BroMaker" / "BroMakerLib.dll")
        assert rocketlib == str(mods / "RocketLib" / "RocketLib.dll")

    def test_the_dropped_bromakerlib_folder_is_not_probed(self, layout, tmp_path):
        mods, bromaker, _ = self.library_at(layout, tmp_path, "BroMakerLib/BroMakerLib.dll")
        assert bromaker == str(mods / "BroMaker" / "BroMakerLib.dll")
