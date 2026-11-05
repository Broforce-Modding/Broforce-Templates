"""Tests for templates module - file operations and props parsing."""
import stat

import pytest

from broforce_tools.templates import (
    copy_file,
    copyanything,
    regenerate_guids,
    find_props_file,
    find_replace,
    parse_props_file,
    rename_files,
)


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


class TestRenameFiles:
    def test_renames_files(self, tmp_path):
        (tmp_path / "OldName.cs").write_text("code")
        (tmp_path / "OldName.csproj").write_text("project")
        rename_files(str(tmp_path), "OldName", "NewName")
        assert (tmp_path / "NewName.cs").exists()
        assert (tmp_path / "NewName.csproj").exists()
        assert not (tmp_path / "OldName.cs").exists()

    def test_renames_directories(self, tmp_path):
        sub = tmp_path / "OldName"
        sub.mkdir()
        (sub / "file.txt").write_text("content")
        rename_files(str(tmp_path), "OldName", "NewName")
        assert (tmp_path / "NewName").is_dir()
        assert (tmp_path / "NewName" / "file.txt").exists()

    def test_recursive_rename(self, tmp_path):
        outer = tmp_path / "OldName"
        inner = outer / "OldName"
        inner.mkdir(parents=True)
        (inner / "OldName.txt").write_text("data")
        rename_files(str(tmp_path), "OldName", "NewName")
        assert (tmp_path / "NewName" / "NewName" / "NewName.txt").exists()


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


    def test_exclude_built_skips_assemblies(self, tmp_path):
        src = tmp_path / "src"
        src.mkdir()
        (src / "Mod.dll").write_bytes(b"x")
        (src / "Mod.pdb").write_bytes(b"x")
        (src / "Info.json").write_text("{}")
        copyanything(str(src), str(tmp_path / "plain"))
        copyanything(str(src), str(tmp_path / "clean"), exclude_built=True)
        assert (tmp_path / "plain" / "Mod.dll").exists()
        assert sorted(p.name for p in (tmp_path / "clean").iterdir()) == ["Info.json"]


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

    def test_no_guids_leaves_files_alone(self, tmp_path):
        (tmp_path / "a.cs").write_text("class A {}")
        regenerate_guids(str(tmp_path))
        assert (tmp_path / "a.cs").read_text() == "class A {}"


class TestFindPropsFile:
    def test_finds_in_current_dir(self, tmp_path):
        (tmp_path / "Test.props").write_text("<Project/>")
        assert find_props_file(str(tmp_path), "Test.props") is not None

    def test_finds_in_parent(self, tmp_path):
        (tmp_path / "Test.props").write_text("<Project/>")
        child = tmp_path / "child"
        child.mkdir()
        result = find_props_file(str(child), "Test.props")
        assert result is not None
        assert "Test.props" in result

    def test_returns_none_when_not_found(self, tmp_path):
        assert find_props_file(str(tmp_path), "NonExistent.props") is None


class TestParsePropsFile:
    def test_extracts_namespaced_property(self, tmp_path):
        props = tmp_path / "test.props"
        props.write_text(
            '<?xml version="1.0"?>\n'
            '<Project xmlns="http://schemas.microsoft.com/developer/msbuild/2003">\n'
            '  <PropertyGroup><BroforcePath>C:\\Games\\Broforce</BroforcePath></PropertyGroup>\n'
            '</Project>'
        )
        assert parse_props_file(str(props), "BroforcePath") == "C:\\Games\\Broforce"

    def test_extracts_non_namespaced_property(self, tmp_path):
        props = tmp_path / "test.props"
        props.write_text(
            '<Project>\n'
            '  <PropertyGroup><MyProp>value</MyProp></PropertyGroup>\n'
            '</Project>'
        )
        assert parse_props_file(str(props), "MyProp") == "value"

    def test_returns_none_for_missing_property(self, tmp_path):
        props = tmp_path / "test.props"
        props.write_text('<Project><PropertyGroup></PropertyGroup></Project>')
        assert parse_props_file(str(props), "Missing") is None

    def test_handles_malformed_xml(self, tmp_path):
        props = tmp_path / "bad.props"
        props.write_text("not xml at all")
        assert parse_props_file(str(props), "Anything") is None
