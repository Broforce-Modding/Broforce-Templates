"""Tests for bt compat-check: corpus reading, classification, report, errors and the C# runner."""
import os
import re
import shutil
import struct
import subprocess
import time
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from broforce_tools import compat
from broforce_tools.cli import app
from broforce_tools.assembly import assembly_references, has_cli_header
from broforce_tools.compat import (
    CompatError,
    CorpusPackage,
    MissingMember,
    PackagedDll,
    ScanResult,
    consumers,
    corpus_packages,
    do_compat_check,
    library_copy,
    run_scan,
    runner_command,
    unreadable_dlls,
)
from broforce_tools.project import Project
from broforce_tools.thunderstore import CommunityListingUnavailable

from conftest import FIXTURES_DIR, make_mod, run_bt

FIXTURE_BRO_DLL = FIXTURES_DIR / "assemblies" / "FixtureBro.dll"

R2MODMAN_LIBRARIES = {
    "BroMaker-BroMaker": ("2.6.2", "UMM/Mods/BroMakerLib/BroMakerLib.dll"),
    "RocketLib-RocketLib": ("2.4.3", "UMM/Mods/RocketLib/RocketLib.dll"),
    "UMM-UMM": ("1.1.0", "UMM/Core/dnlib.dll"),
}


def add_file(corpus, package, version, relative, content=b"") -> str:
    path = corpus / package / version / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return str(path)


def add_consumer(corpus, package, version, file_name) -> str:
    """A DLL in the corpus that references BroMakerLib."""
    return add_file(corpus, package, version, f"UMM/Mods/Mod/{file_name}", FIXTURE_BRO_DLL.read_bytes())


def package_at(corpus, name, version) -> CorpusPackage:
    return CorpusPackage(name, version, str(corpus / name / version))


def missing(member, library="BroMakerLib", sites=("Mod.Start",)) -> MissingMember:
    return MissingMember(library, member, sites)


class World:
    """A BroMakerLib project, a corpus holding the published libraries, and game assemblies."""

    def __init__(self, repo, root):
        self.repo = repo
        self.corpus = root / "corpus"
        self.libs = root / "libs"
        self.libs.mkdir()
        for name in compat.GAME_ASSEMBLIES:
            (self.libs / name).write_bytes(b"")
        for package, (version, relative) in R2MODMAN_LIBRARIES.items():
            add_file(self.corpus, package, version, relative)
        self.project = self.make_library("BroMakerLib")

    def make_library(self, name) -> Project:
        make_mod(self.repo, name, manifest=False)
        return Project(name, self.repo.name, name, str(self.repo.parent))

    def check(self, project=None, corpus=None, with_dlls=(), libs=None) -> int:
        """Run the check and return its exit code."""
        try:
            do_compat_check(project or self.project, [str(self.corpus)] if corpus is None else corpus,
                            list(with_dlls), str(self.libs) if libs is None else libs)
        except typer.Exit as e:
            return e.exit_code
        return 0


@pytest.fixture
def world(bt_env, tmp_path):
    return World(bt_env, tmp_path)


@pytest.fixture
def scans(monkeypatch):
    """Canned run_scan: scans[file name] = (this build's ScanResult, published's); records each call's inputs."""
    canned = {}
    canned_calls = []

    def fake_run_scan(command, scanner, dnlib, libraries, game_assemblies, mods):
        canned_calls.append({"scanner": scanner, "dnlib": dnlib, "libraries": libraries,
                             "game": game_assemblies, "mods": mods})
        pass_index = 0 if os.sep + "_ModContent" + os.sep in libraries[0] else 1
        return [canned.get(os.path.basename(mod), (ScanResult(), ScanResult()))[pass_index] for mod in mods]

    monkeypatch.setattr(compat, "run_scan", fake_run_scan)
    monkeypatch.setattr(compat, "runner_command", lambda: ["runner"])
    canned["__calls__"] = canned_calls
    return canned


def section(output, title, next_title):
    return output[output.index(title):output.index(next_title)]


class TestCorpusPackages:
    def test_takes_the_highest_version_across_dirs(self, tmp_path):
        first, second = tmp_path / "first", tmp_path / "second"
        (first / "A-Mod" / "1.2.0").mkdir(parents=True)
        (first / "A-Mod" / "1.10.0").mkdir()
        (second / "A-Mod" / "1.9.0").mkdir(parents=True)
        (second / "B-Mod" / "3.0.0").mkdir(parents=True)
        assert corpus_packages([str(first), str(second)]) == [
            package_at(first, "A-Mod", "1.10.0"), package_at(second, "B-Mod", "3.0.0"),
        ]

    def test_a_later_dir_can_win(self, tmp_path):
        first, second = tmp_path / "first", tmp_path / "second"
        (first / "A-Mod" / "1.0.0").mkdir(parents=True)
        (second / "A-Mod" / "2.0.0").mkdir(parents=True)
        assert corpus_packages([str(first), str(second)]) == [package_at(second, "A-Mod", "2.0.0")]

    def test_skips_everything_outside_the_layout(self, tmp_path):
        (tmp_path / "_state" / "1.0.0").mkdir(parents=True)
        (tmp_path / "A-Mod" / "_state").mkdir(parents=True)
        (tmp_path / "A-Mod" / "1.0.0.123.partial").mkdir()
        (tmp_path / "A-Mod" / "2.0.0").write_text("a file")
        (tmp_path / "notes.txt").write_text("a file")
        assert corpus_packages([str(tmp_path)]) == []

    def test_a_missing_dir_holds_nothing(self, tmp_path):
        assert corpus_packages([str(tmp_path / "absent")]) == []


class TestConsumers:
    def test_only_dlls_referencing_the_library_are_kept(self, tmp_path):
        path = add_consumer(tmp_path, "A-Bro", "1.0.0", "FixtureBro.dll")
        add_file(tmp_path, "A-Bro", "1.0.0", "Native.dll", b"MZ not an assembly")
        add_file(tmp_path, "A-Bro", "1.0.0", "readme.txt", FIXTURE_BRO_DLL.read_bytes())
        package = package_at(tmp_path, "A-Bro", "1.0.0")
        assert consumers([package], "BroMakerLib") == [PackagedDll(package, path)]
        assert consumers([package], "RocketLib") == []

    @pytest.mark.parametrize("file_name", ["BroMakerLib.dll", "RocketLib.dll", "rocketlib.DLL"])
    def test_copies_of_a_library_in_other_packages_are_skipped(self, tmp_path, file_name):
        add_consumer(tmp_path, "A-Bundler", "1.0.0", file_name)
        assert consumers([package_at(tmp_path, "A-Bundler", "1.0.0")], "BroMakerLib") == []

    def test_a_library_in_its_own_package_is_a_consumer(self, tmp_path):
        path = add_consumer(tmp_path, "RocketLib-RocketLib", "2.4.3", "RocketLib.dll")
        package = package_at(tmp_path, "RocketLib-RocketLib", "2.4.3")
        assert consumers([package], "BroMakerLib") == [PackagedDll(package, path)]

    def test_a_dll_with_a_non_library_name_stays_in_any_package(self, tmp_path):
        add_consumer(tmp_path, "A-Bro", "1.0.0", "NotRocketLib.dll")
        assert len(consumers([package_at(tmp_path, "A-Bro", "1.0.0")], "BroMakerLib")) == 1


def native_pe() -> bytes:
    """A PE32 with all sixteen data directories and no CLI header."""
    lfanew = 0x40
    optional_size = 96 + 16 * 8
    coff = struct.pack("<HHIIIHH", 0x14C, 0, 0, 0, 0, optional_size, 0x2102)
    optional = struct.pack("<H", 0x10B) + bytes(optional_size - 2)
    return b"MZ" + bytes(0x3A) + struct.pack("<I", lfanew) + b"PE\0\0" + coff + optional


def truncated_managed_dll() -> bytes:
    data = FIXTURE_BRO_DLL.read_bytes()
    return data[:len(data) // 2]


class TestUnreadableDlls:
    def test_a_truncated_managed_dll_is_unreadable(self, tmp_path):
        path = add_file(tmp_path, "A-Cut", "1.0.0", "Cut.dll", truncated_managed_dll())
        package = package_at(tmp_path, "A-Cut", "1.0.0")
        assert assembly_references(path) == {} and has_cli_header(path)
        assert consumers([package], "BroMakerLib") == []
        assert unreadable_dlls([package]) == [PackagedDll(package, path)]

    def test_a_native_dll_is_skipped_silently(self, tmp_path):
        path = add_file(tmp_path, "A-Native", "1.0.0", "winhttp.dll", native_pe())
        assert not has_cli_header(path)
        assert unreadable_dlls([package_at(tmp_path, "A-Native", "1.0.0")]) == []

    def test_a_pe_too_short_for_the_cli_directory_is_native(self, tmp_path):
        data = bytearray(native_pe())
        data[0x40 + 20:0x40 + 22] = struct.pack("<H", 96 + 8 * 8)
        path = add_file(tmp_path, "A-Native", "1.0.0", "short.dll", bytes(data) + b"\xff" * 64)
        assert not has_cli_header(path)

    def test_a_readable_managed_dll_is_not_unreadable(self, tmp_path):
        add_consumer(tmp_path, "A-Bro", "1.0.0", "Bro.dll")
        assert unreadable_dlls([package_at(tmp_path, "A-Bro", "1.0.0")]) == []

    @pytest.mark.parametrize("content", [b"", b"MZ not an assembly"])
    def test_a_file_that_is_no_pe_is_skipped_silently(self, tmp_path, content):
        add_file(tmp_path, "A-Odd", "1.0.0", "Odd.dll", content)
        assert unreadable_dlls([package_at(tmp_path, "A-Odd", "1.0.0")]) == []

    def test_a_truncated_copy_of_a_library_in_another_package_stays_skipped(self, tmp_path):
        add_file(tmp_path, "A-Bundler", "1.0.0", "RocketLib.dll", truncated_managed_dll())
        assert unreadable_dlls([package_at(tmp_path, "A-Bundler", "1.0.0")]) == []


class TestLibraryCopy:
    def test_finds_the_file_inside_the_named_package(self, tmp_path):
        path = add_file(tmp_path, "UMM-UMM", "1.1.0", "UMM/Core/dnlib.dll")
        add_file(tmp_path, "A-Mod", "1.0.0", "dnlib.dll")
        packages = corpus_packages([str(tmp_path)])
        assert library_copy(packages, "UMM-UMM", "dnlib.dll") == PackagedDll(package_at(tmp_path, "UMM-UMM", "1.1.0"), path)

    def test_none_without_the_package_or_the_file(self, tmp_path):
        add_file(tmp_path, "UMM-UMM", "1.1.0", "UMM/Core/other.dll")
        packages = corpus_packages([str(tmp_path)])
        assert library_copy(packages, "UMM-UMM", "dnlib.dll") is None
        assert library_copy(packages, "B-Absent", "dnlib.dll") is None


class TestRunnerCompile:
    def fake_compiler(self, monkeypatch, returncode=0):
        """A compiler that writes the -out: file and records each run."""
        runs = []

        def fake_run(args, **kwargs):
            runs.append(args)
            out = next(a[len("-out:"):] for a in args if a.startswith("-out:"))
            with open(out, "wb") as f:
                f.write(b"half-written" if returncode else b"exe")
            return subprocess.CompletedProcess(args, returncode, "compile output", "")

        monkeypatch.setattr(compat.subprocess, "run", fake_run)
        monkeypatch.setattr(compat, "is_windows", lambda: False)
        monkeypatch.setattr(compat.shutil, "which", lambda name: f"/bin/{name}")
        return runs

    def test_compiles_once_into_a_folder_named_by_the_source_hash(self, monkeypatch, isolated_cache):
        runs = self.fake_compiler(monkeypatch)
        command = runner_command()
        assert runner_command() == command
        assert len(runs) == 1
        assert command[0] == "/bin/mono"
        exe = command[1]
        assert exe.endswith(os.path.join("compat-runner", compat.hashlib.sha256(
            compat.RUNNER_SOURCE.read_bytes()).hexdigest(), "CompatRunner.exe"))
        assert os.listdir(os.path.dirname(exe)) == ["CompatRunner.exe"]

    def test_a_failed_compile_leaves_nothing_in_the_cache(self, monkeypatch, isolated_cache):
        self.fake_compiler(monkeypatch, returncode=1)
        with pytest.raises(CompatError, match="compile output"):
            runner_command()
        folder = isolated_cache / "compat-runner"
        assert [files for _, _, files in os.walk(folder) if files] == []

    def test_no_mono_names_mono(self, monkeypatch):
        self.fake_compiler(monkeypatch)
        monkeypatch.setattr(compat.shutil, "which", lambda name: None)
        with pytest.raises(CompatError, match="mono is not on PATH"):
            runner_command()

    def test_no_compiler_names_the_compilers(self, monkeypatch):
        self.fake_compiler(monkeypatch)
        monkeypatch.setattr(compat.shutil, "which", lambda name: "/bin/mono" if name == "mono" else None)
        with pytest.raises(CompatError, match="mcs or csc"):
            runner_command()

    def test_csc_serves_when_mcs_is_absent(self, monkeypatch):
        runs = self.fake_compiler(monkeypatch)
        monkeypatch.setattr(compat.shutil, "which", lambda name: None if name == "mcs" else f"/bin/{name}")
        runner_command()
        assert runs[0][0] == "/bin/csc"

    def test_windows_runs_the_exe_directly_with_the_framework_compiler(self, monkeypatch, tmp_path):
        runs = self.fake_compiler(monkeypatch)
        monkeypatch.setattr(compat, "is_windows", lambda: True)
        monkeypatch.setenv("WINDIR", str(tmp_path))
        csc = tmp_path / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
        csc.parent.mkdir(parents=True)
        csc.write_bytes(b"")
        command = runner_command()
        assert runs[0][0] == str(csc)
        assert len(command) == 1 and command[0].endswith("CompatRunner.exe")

    def test_windows_without_a_compiler_names_the_framework_folder(self, monkeypatch, tmp_path):
        self.fake_compiler(monkeypatch)
        monkeypatch.setattr(compat, "is_windows", lambda: True)
        monkeypatch.setattr(compat.shutil, "which", lambda name: None)
        monkeypatch.setenv("WINDIR", str(tmp_path))
        with pytest.raises(CompatError, match="csc.exe"):
            runner_command()


class TestReport:
    def test_sections_come_in_order_with_nothing_found(self, world, scans, capsys):
        assert world.check() == 0
        out = capsys.readouterr().out
        titles = ["Compatibility check: BroMakerLib", "This build breaks 0 mods",
                  "Already broken on published BroMaker 2.6.2", "Still working", "Warnings"]
        positions = [out.index(title) for title in titles]
        assert positions == sorted(positions)

    def test_header_names_the_library_the_published_versions_and_the_corpus(self, world, scans, capsys):
        world.check()
        header = capsys.readouterr().out.split("This build breaks")[0]
        assert os.path.join(world.project.project_dir, "_ModContent", "BroMakerLib.dll") in header
        assert "BroMaker 2.6.2" in header and "RocketLib 2.4.3" in header and "UMM 1.1.0" in header
        assert str(world.corpus) in header

    def test_a_new_miss_is_named_with_its_sites_and_exits_1(self, world, scans, capsys):
        add_consumer(world.corpus, "A-Bro", "1.0.0", "Bro.dll")
        scans["Bro.dll"] = (ScanResult(missing=[missing("CustomHero::Gone()", sites=("Bro.Start", "Bro.Update"))]),
                            ScanResult())
        assert world.check() == 1
        out = capsys.readouterr().out
        found = section(out, "This build breaks 1 mod", "Already broken")
        assert "A-Bro 1.0.0  Bro.dll" in found
        assert "CustomHero::Gone()" in found
        assert "Bro.Start; Bro.Update" in found

    def test_only_the_members_new_to_this_build_are_named(self, world, scans, capsys):
        add_consumer(world.corpus, "A-Bro", "1.0.0", "Bro.dll")
        scans["Bro.dll"] = (ScanResult(missing=[missing("Old()"), missing("New()")]), ScanResult(missing=[missing("Old()")]))
        assert world.check() == 1
        found = section(capsys.readouterr().out, "This build breaks", "Already broken")
        assert "New()" in found and "Old()" not in found

    def test_a_miss_also_on_published_is_already_broken_and_exits_0(self, world, scans, capsys):
        add_consumer(world.corpus, "A-Bro", "1.0.0", "Bro.dll")
        scans["Bro.dll"] = (ScanResult(missing=[missing("Old()")]), ScanResult(missing=[missing("Old()")]))
        assert world.check() == 0
        out = capsys.readouterr().out
        assert "This build breaks 0 mods" in out
        assert "A-Bro 1.0.0  Bro.dll" in section(out, "Already broken on published BroMaker 2.6.2", "Still working")

    def test_a_mod_this_build_fixes_is_still_working(self, world, scans, capsys):
        add_consumer(world.corpus, "A-Bro", "1.0.0", "Bro.dll")
        scans["Bro.dll"] = (ScanResult(), ScanResult(missing=[missing("Old()")]))
        assert world.check() == 0
        assert "A-Bro 1.0.0  Bro.dll" in section(capsys.readouterr().out, "Still working", "Warnings")

    def test_references_into_the_other_library_do_not_count(self, world, scans, capsys):
        add_consumer(world.corpus, "A-Bro", "1.0.0", "Bro.dll")
        scans["Bro.dll"] = (ScanResult(missing=[missing("Menu()", library="RocketLib")]), ScanResult())
        assert world.check() == 0
        assert "A-Bro 1.0.0  Bro.dll" in section(capsys.readouterr().out, "Still working", "Warnings")

    def test_the_count_is_of_mods_not_dlls(self, world, scans, capsys):
        add_consumer(world.corpus, "A-Bro", "1.0.0", "One.dll")
        add_consumer(world.corpus, "A-Bro", "1.0.0", "Two.dll")
        add_consumer(world.corpus, "B-Bro", "1.0.0", "Three.dll")
        gone = (ScanResult(missing=[missing("Gone()")]), ScanResult())
        scans.update({"One.dll": gone, "Two.dll": gone, "Three.dll": gone})
        world.check()
        assert "This build breaks 2 mods" in capsys.readouterr().out

    def test_unresolved_and_unreadable_are_warnings_and_never_counted(self, world, scans, capsys):
        add_consumer(world.corpus, "A-Bro", "1.0.0", "Bro.dll")
        add_consumer(world.corpus, "B-Bad", "1.0.0", "Bad.dll")
        add_consumer(world.corpus, "C-Odd", "1.0.0", "Odd.dll")
        scans["Bro.dll"] = (ScanResult(unresolved=["Base::Call() (via Base)"]), ScanResult())
        scans["Bad.dll"] = (ScanResult(error="BadImageFormatException: truncated"), ScanResult())
        scans["Odd.dll"] = (ScanResult(), ScanResult(error="Published pass failed"))
        assert world.check() == 0
        out = capsys.readouterr().out
        warnings = out[out.index("Warnings"):]
        assert "A-Bro 1.0.0  Bro.dll: unresolved Base::Call() (via Base)" in warnings
        assert "B-Bad 1.0.0  Bad.dll: not checked: BadImageFormatException: truncated" in warnings
        assert "C-Odd 1.0.0  Odd.dll: not checked: Published pass failed" in warnings
        assert "This build breaks 0 mods" in out
        working = section(out, "Still working", "Warnings")
        assert "Bad.dll" not in working and "Odd.dll" not in working and "Bro.dll" in working

    def test_a_truncated_dll_warns_and_a_native_one_does_not(self, world, scans, capsys):
        add_file(world.corpus, "A-Cut", "1.0.0", "Cut.dll", truncated_managed_dll())
        add_file(world.corpus, "B-Native", "1.0.0", "winhttp.dll", native_pe())
        assert world.check() == 0
        out = capsys.readouterr().out
        warnings = out[out.index("Warnings"):]
        assert "A-Cut 1.0.0  Cut.dll: not checked: unreadable assembly" in warnings
        assert "winhttp.dll" not in out
        assert "Cut.dll" not in section(out, "Still working", "Warnings")

    def test_every_dll_failing_to_scan_is_an_error_not_a_pass(self, world, scans, capsys):
        add_consumer(world.corpus, "A-Bro", "1.0.0", "Bro.dll")
        scans["Bro.dll"] = (ScanResult(error="FileLoadException: dnlib"), ScanResult(error="FileLoadException: dnlib"))
        assert world.check() == 1
        out = capsys.readouterr().out
        assert "Error: No DLL could be scanned" in out and "FileLoadException: dnlib" in out
        assert "Still working" not in out


class TestScanInputs:
    def test_a_bromaker_check_runs_twice_with_the_published_rocketlib_as_scanner(self, world, scans):
        path = add_consumer(world.corpus, "A-Bro", "1.0.0", "Bro.dll")
        fresh = os.path.join(world.project.project_dir, "_ModContent", "BroMakerLib.dll")
        rocketlib = str(world.corpus / "RocketLib-RocketLib" / "2.4.3" / "UMM" / "Mods" / "RocketLib" / "RocketLib.dll")
        published = str(world.corpus / "BroMaker-BroMaker" / "2.6.2" / "UMM" / "Mods" / "BroMakerLib" / "BroMakerLib.dll")
        world.check()
        this_build, baseline = scans["__calls__"]
        assert this_build["libraries"] == [fresh, rocketlib]
        assert baseline["libraries"] == [published, rocketlib]
        assert this_build["scanner"] == baseline["scanner"] == rocketlib
        assert this_build["dnlib"] == str(world.corpus / "UMM-UMM" / "1.1.0" / "UMM" / "Core" / "dnlib.dll")
        assert this_build["mods"] == [path]
        assert this_build["game"] == [str(world.libs / name) for name in compat.GAME_ASSEMBLIES]

    def test_a_rocketlib_check_scans_with_the_fresh_build(self, world, scans):
        project = world.make_library("RocketLib")
        world.check(project)
        fresh = os.path.join(project.project_dir, "_ModContent", "RocketLib.dll")
        this_build, baseline = scans["__calls__"]
        assert this_build["scanner"] == baseline["scanner"] == fresh
        assert baseline["libraries"][0].endswith(os.path.join("2.4.3", "UMM", "Mods", "RocketLib", "RocketLib.dll"))

    def test_with_replaces_a_published_dll_by_file_name(self, world, scans, tmp_path, capsys):
        dev = tmp_path / "dev" / "RocketLib.dll"
        dev.parent.mkdir()
        dev.write_bytes(b"")
        world.check(with_dlls=[str(dev)])
        this_build, baseline = scans["__calls__"]
        assert this_build["scanner"] == str(dev)
        assert this_build["libraries"][1] == baseline["libraries"][1] == str(dev)
        assert f"RocketLib (--with {dev})" in capsys.readouterr().out

    def test_with_replaces_the_baseline_of_the_library_under_test(self, world, scans, tmp_path, capsys):
        dev = tmp_path / "dev" / "BroMakerLib.dll"
        dev.parent.mkdir()
        dev.write_bytes(b"")
        world.check(with_dlls=[str(dev)])
        assert scans["__calls__"][1]["libraries"][0] == str(dev)
        assert f"Already broken on published BroMaker (--with {dev})" in capsys.readouterr().out

    def test_with_replaces_dnlib(self, world, scans, tmp_path):
        dev = tmp_path / "dev" / "dnlib.dll"
        dev.parent.mkdir()
        dev.write_bytes(b"")
        world.check(with_dlls=[str(dev)])
        assert scans["__calls__"][0]["dnlib"] == str(dev)

    def test_corpus_is_repeatable_and_takes_the_highest_version(self, world, scans, tmp_path, capsys):
        second = tmp_path / "second"
        add_file(second, "BroMaker-BroMaker", "2.7.0", "UMM/Mods/BroMakerLib/BroMakerLib.dll")
        world.check(corpus=[str(world.corpus), str(second)])
        out = capsys.readouterr().out
        assert "Already broken on published BroMaker 2.7.0" in out
        assert str(second) in out


class TestErrors:
    def expect_error(self, world, capsys, message, **kwargs):
        assert world.check(**kwargs) == 1
        out = capsys.readouterr().out
        assert "Error: " in out and message in out
        assert "This build breaks" not in out

    @pytest.mark.parametrize("present", [[], ["Assembly-CSharp.dll", "UnityEngine.dll"]])
    def test_missing_or_partial_libs_names_what_it_lacks(self, world, scans, capsys, tmp_path, present):
        libs = tmp_path / "partial"
        libs.mkdir()
        for name in present:
            (libs / name).write_bytes(b"")
        assert world.check(libs=str(libs)) == 1
        out = capsys.readouterr().out
        assert "Error: " in out and "--libs" in out
        for name in compat.GAME_ASSEMBLIES:
            assert (name in out) == (name not in present)

    def test_libs_defaults_to_broforcemods_libs_in_repos_parent(self, world, scans, capsys):
        libs = world.repo.parent / "BroforceMods" / "libs"
        libs.mkdir(parents=True)
        for name in compat.GAME_ASSEMBLIES:
            (libs / name).write_bytes(b"")
        try:
            do_compat_check(world.project, [str(world.corpus)], [], None)
        except typer.Exit as e:
            pytest.fail(f"exited {e.exit_code}: {capsys.readouterr().out}")
        assert scans["__calls__"][0]["game"][0] == str(libs / compat.GAME_ASSEMBLIES[0])

    def test_a_project_that_builds_neither_library_is_refused(self, world, scans, capsys):
        self.expect_error(world, capsys, "'TestMod' builds TestMod.dll", project=world.make_library("TestMod"))

    def test_a_library_not_built_says_so(self, world, scans, capsys):
        os.remove(os.path.join(world.project.project_dir, "_ModContent", "BroMakerLib.dll"))
        self.expect_error(world, capsys, "Build the project first")

    @pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
    def test_an_unwritable_cache_directory_ends_in_an_error_line(self, world, monkeypatch, tmp_path):
        cache = tmp_path / "locked-cache"
        cache.mkdir()
        cache.chmod(0o555)
        monkeypatch.setenv("BROFORCE_CACHE_DIR", str(cache))
        monkeypatch.setattr(compat.shutil, "which", lambda name: f"/bin/{name}")
        try:
            result = CliRunner().invoke(app, ["compat-check", "BroMakerLib", "--corpus", str(world.corpus),
                                              "--libs", str(world.libs)])
        finally:
            cache.chmod(0o755)
        assert result.exit_code == 1, result.output
        assert isinstance(result.exception, SystemExit), repr(result.exception)
        assert f"Error: {cache / 'compat-runner'}" in result.output and "Permission denied" in result.output
        assert "Traceback" not in result.output

    def test_with_a_missing_file(self, world, scans, capsys):
        self.expect_error(world, capsys, "no such file", with_dlls=["/absent/RocketLib.dll"])

    def test_with_an_unknown_file_name(self, world, scans, capsys, tmp_path):
        other = tmp_path / "Other.dll"
        other.write_bytes(b"")
        self.expect_error(world, capsys, "expected RocketLib.dll, BroMakerLib.dll, dnlib.dll", with_dlls=[str(other)])

    def test_a_corpus_that_is_not_a_directory(self, world, scans, capsys):
        self.expect_error(world, capsys, "--corpus", corpus=["/absent/corpus"])

    @pytest.mark.parametrize("package", ["BroMaker-BroMaker", "RocketLib-RocketLib", "UMM-UMM"])
    def test_a_corpus_lacking_a_needed_package_names_it(self, world, scans, capsys, package):
        shutil.rmtree(world.corpus / package)
        self.expect_error(world, capsys, package)

    def test_a_scanner_failure_is_an_error_line(self, world, monkeypatch, capsys):
        def no_scanner(*args):
            raise CompatError("/x/RocketLib.dll has no ReferenceScanner")

        monkeypatch.setattr(compat, "run_scan", no_scanner)
        monkeypatch.setattr(compat, "runner_command", lambda: ["runner"])
        self.expect_error(world, capsys, "/x/RocketLib.dll has no ReferenceScanner")

    def test_a_malformed_manifest_is_an_error_line(self, world, scans, capsys):
        info = os.path.join(world.project.project_dir, "_ModContent", "Info.json")
        with open(info, "w", encoding="utf-8") as f:
            f.write("{broken")
        self.expect_error(world, capsys, "is not valid JSON")


class TestStaleLibrary:
    def age_dll(self, world):
        dll = os.path.join(world.project.project_dir, "_ModContent", "BroMakerLib.dll")
        then = time.time() - 3600
        os.utime(dll, (then, then))

    def test_warns_when_source_is_newer_than_the_dll(self, world, scans, capsys):
        self.age_dll(world)
        with open(os.path.join(world.project.project_dir, "Main.cs"), "w", encoding="utf-8") as f:
            f.write("class Main {}")
        world.check()
        assert "source files changed after BroMakerLib.dll was built" in capsys.readouterr().out

    def test_silent_for_a_dll_newer_than_its_source(self, world, scans, capsys):
        world.check()
        assert "Warning" not in capsys.readouterr().out.split("Warnings")[0]


class TestThunderstoreCorpus:
    """The default corpus: compat.py's handling of what thunderstore.py returns."""

    def thunderstore_world(self, world, monkeypatch, failures=None, age=None):
        corpus = str(world.corpus)
        monkeypatch.setattr(compat, "get_corpus_dir", lambda: corpus)
        monkeypatch.setattr(compat, "load_community_listing", lambda: ([], age))
        monkeypatch.setattr(compat, "download_corpus", lambda listing: failures or {})
        return world

    def test_the_header_names_thunderstore(self, world, scans, monkeypatch, capsys):
        assert self.thunderstore_world(world, monkeypatch).check(corpus=[]) == 0
        assert re.search(r"Corpus:\W*(\[\d+m)?\s*Thunderstore", capsys.readouterr().out)

    def test_an_offline_listing_warns_its_age(self, world, scans, monkeypatch, capsys):
        self.thunderstore_world(world, monkeypatch, age=2 * 3600).check(corpus=[])
        assert "cached 2.0h ago" in capsys.readouterr().out

    def test_no_listing_at_all_names_corpus(self, world, scans, monkeypatch, capsys):
        def unavailable():
            raise CommunityListingUnavailable("Could not fetch the Thunderstore package list: offline")

        monkeypatch.setattr(compat, "load_community_listing", unavailable)
        assert world.check(corpus=[]) == 1
        out = capsys.readouterr().out
        assert "Error: Could not fetch the Thunderstore package list: offline" in out and "--corpus DIR" in out

    def test_a_failed_mod_is_a_warning_and_never_counted(self, world, scans, monkeypatch, capsys):
        thunderstore_world = self.thunderstore_world(world, monkeypatch, failures={"A-Mod": "https://example.test: boom"})
        assert thunderstore_world.check(corpus=[]) == 0
        out = capsys.readouterr().out
        assert "Could not download A-Mod: https://example.test: boom" in out[out.index("Warnings"):]

    @pytest.mark.parametrize("package", ["BroMaker-BroMaker", "RocketLib-RocketLib", "UMM-UMM"])
    def test_a_failed_required_package_is_an_error(self, world, scans, monkeypatch, capsys, package):
        thunderstore_world = self.thunderstore_world(world, monkeypatch, failures={package: "boom"})
        assert thunderstore_world.check(corpus=[]) == 1
        assert f"Error: Could not download {package}: boom" in capsys.readouterr().out


def compile_library(compiler, source, out, references=()) -> None:
    source_file = out.with_suffix(".cs")
    source_file.write_text(source, encoding="utf-8")
    args = [compiler, "-target:library", f"-out:{out}", str(source_file)]
    args += [f"-r:{reference}" for reference in references]
    result = subprocess.run(args, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    source_file.unlink()


STUB_DNLIB = """
namespace dnlib { public static class Marker { public static string Name() { return "from dnlib"; } } }
"""

ABSENT_ASSEMBLY = """
namespace Absent { public class Base { } }
"""

STUB_SCANNER = """
using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Runtime.CompilerServices;

namespace RocketLib.Utils
{
    public class NeedsAnAbsentAssembly : Absent.Base { }

    public sealed class MissingReference
    {
        public string Library { get; set; }
        public string Target { get; set; }
        public string Display { get; set; }
        public bool IsType { get; set; }
        public IList<string> UsedIn { get; set; }
    }

    public sealed class ReferenceScanResult
    {
        public bool Checked { get; set; }
        public bool Unreadable { get; set; }
        public string UncheckedReason { get; set; }
        public IList<MissingReference> Missing { get; set; }
        public IList<string> Unresolved { get; set; }
    }

    public sealed class ReferenceScanner : IDisposable
    {
        private readonly string[] libraries;
        private readonly string[] game;

        public ReferenceScanner(string[] libraryPaths, string[] gameAssemblyPaths)
        {
            libraries = libraryPaths;
            game = gameAssemblyPaths;
        }

        [MethodImpl(MethodImplOptions.NoInlining)]
        private static string FromDnlib() { return dnlib.Marker.Name(); }

        // Mono binds dnlib by name without the handler; the .NET Framework does not, so ask the handler directly.
        private static string AskTheHandler()
        {
            FieldInfo field = typeof(AppDomain).GetField("AssemblyResolve", BindingFlags.Instance | BindingFlags.NonPublic);
            if (field == null) { return "no AssemblyResolve field on AppDomain"; }
            ResolveEventHandler handler = field.GetValue(AppDomain.CurrentDomain) as ResolveEventHandler;
            if (handler == null) { return "no AssemblyResolve handler registered"; }
            Assembly found = handler(AppDomain.CurrentDomain, new ResolveEventArgs("dnlib, Version=1.0.0.0, Culture=neutral, PublicKeyToken=null"));
            return found == null ? "handler returned null" : "handler returned " + found.GetName().Name;
        }

        public ReferenceScanResult Scan(string dllPath)
        {
            var result = new ReferenceScanResult { Checked = true, Missing = new List<MissingReference>(), Unresolved = new List<string>() };
            string name = Path.GetFileNameWithoutExtension(dllPath);
            if (name == "Throws") { throw new InvalidOperationException("scan blew up"); }
            if (name == "Unreadable") { result.Checked = false; result.Unreadable = true; result.UncheckedReason = "BadImageFormatException: line one\\nline two"; return result; }
            if (name == "Unchecked") { result.Checked = false; result.UncheckedReason = "FileLoadException: dnlib"; return result; }
            if (name == "Unresolved") { result.Unresolved.Add("Base::Call() (via Base)"); return result; }
            if (name == "Inputs")
            {
                result.Unresolved.Add(FromDnlib());
                result.Unresolved.Add("libraries=" + string.Join(",", libraries));
                result.Unresolved.Add("game=" + string.Join(",", game));
                return result;
            }
            if (name == "Handler") { result.Unresolved.Add(AskTheHandler()); return result; }
            bool fresh = libraries[0].Contains("_ModContent");
            if (name == "Broken" || (name == "Regressed" && fresh))
            {
                result.Missing.Add(new MissingReference { Library = "BroMakerLib", Target = "Hero::Gone(System.Int32)", Display = "Hero.Gone", UsedIn = new List<string> { "Bro.Start", "Bro.Update" } });
                result.Missing.Add(new MissingReference { Library = "RocketLib", Target = "Menu::Open()", Display = "Menu.Open", UsedIn = new List<string>() });
            }
            return result;
        }

        public void Dispose() { }
    }
}
"""

SCANNER_WITHOUT_SCAN = """
namespace RocketLib.Utils
{
    public sealed class ReferenceScanner : System.IDisposable
    {
        public ReferenceScanner(string[] libraryPaths, string[] gameAssemblyPaths) { }
        public void Dispose() { }
    }
}
"""

LIBRARY_WITHOUT_SCANNER = """
namespace RocketLib { public static class Other { } }
"""


@pytest.fixture(scope="session")
def stub_assemblies(tmp_path_factory):
    """A stub dnlib.dll and RocketLib.dlls, in separate folders so dnlib is not next to the scanner."""
    mono = shutil.which("mono")
    compiler = shutil.which("mcs") or shutil.which("csc")
    if not mono or not compiler:
        pytest.skip("needs Mono and a C# compiler")
    root = tmp_path_factory.mktemp("stubs")
    folders = {name: root / name for name in ("dnlib", "absent", "scanner", "no_scan", "no_scanner")}
    for folder in folders.values():
        folder.mkdir()
    dnlib = folders["dnlib"] / "dnlib.dll"
    compile_library(compiler, STUB_DNLIB, dnlib)
    absent = folders["absent"] / "AbsentAssembly.dll"
    compile_library(compiler, ABSENT_ASSEMBLY, absent)
    scanner = folders["scanner"] / "RocketLib.dll"
    compile_library(compiler, STUB_SCANNER, scanner, [dnlib, absent])
    no_scan = folders["no_scan"] / "RocketLib.dll"
    compile_library(compiler, SCANNER_WITHOUT_SCAN, no_scan)
    no_scanner = folders["no_scanner"] / "RocketLib.dll"
    compile_library(compiler, LIBRARY_WITHOUT_SCANNER, no_scanner)
    absent.unlink()
    return {"dnlib": str(dnlib), "scanner": str(scanner), "no_scan": str(no_scan), "no_scanner": str(no_scanner)}


class TestRunnerProtocol:
    def run_raw(self, stubs, *lines):
        return subprocess.run(runner_command(), input="\n".join([
            f"scanner\t{stubs['scanner']}", f"dnlib\t{stubs['dnlib']}", "lib\t/libs/one.dll", "lib\t/libs/two.dll",
            "game\t/game/a.dll", "game\t/game/b.dll", *lines]) + "\n", capture_output=True, encoding="utf-8")

    def test_missing_lines(self, stub_assemblies):
        result = self.run_raw(stub_assemblies, "mod\tfirst\t/mods/Broken.dll")
        assert result.returncode == 0, result.stderr
        assert result.stdout.split("\n") == [
            "missing\tfirst\tBroMakerLib\tHero::Gone(System.Int32)\tBro.Start;Bro.Update",
            "missing\tfirst\tRocketLib\tMenu::Open()\t",
            "",
        ]

    def test_unresolved_line(self, stub_assemblies):
        result = self.run_raw(stub_assemblies, "mod\tlabel\t/mods/Unresolved.dll")
        assert result.stdout == "unresolved\tlabel\tBase::Call() (via Base)\n"

    @pytest.mark.parametrize("name,message", [
        ("Unreadable", "BadImageFormatException: line one line two"),
        ("Unchecked", "FileLoadException: dnlib"),
        ("Throws", "InvalidOperationException: scan blew up"),
    ])
    def test_error_lines_stay_on_one_line(self, stub_assemblies, name, message):
        result = self.run_raw(stub_assemblies, f"mod\tlabel\t/mods/{name}.dll", "mod\tnext\t/mods/Unresolved.dll")
        assert result.returncode == 0
        assert result.stdout.split("\n")[:2] == [f"error\tlabel\t{message}", "unresolved\tnext\tBase::Call() (via Base)"]

    def test_passes_the_paths_and_the_scanner_reaches_dnlib(self, stub_assemblies):
        result = self.run_raw(stub_assemblies, "mod\tlabel\t/mods/Inputs.dll")
        assert result.stdout.split("\n")[:3] == [
            "unresolved\tlabel\tfrom dnlib",
            "unresolved\tlabel\tlibraries=/libs/one.dll,/libs/two.dll",
            "unresolved\tlabel\tgame=/game/a.dll,/game/b.dll",
        ]

    def test_the_assembly_resolve_handler_returns_dnlib(self, stub_assemblies):
        result = self.run_raw(stub_assemblies, "mod\tlabel\t/mods/Handler.dll")
        assert result.stdout == "unresolved\tlabel\thandler returned dnlib\n"

    def test_no_mods_prints_nothing(self, stub_assemblies):
        result = self.run_raw(stub_assemblies)
        assert (result.returncode, result.stdout) == (0, "")

    def test_a_clean_dll_prints_nothing(self, stub_assemblies):
        assert self.run_raw(stub_assemblies, "mod\tlabel\t/mods/Clean.dll").stdout == ""


class TestRunScan:
    def scan(self, stubs, mods, scanner=None):
        return run_scan(runner_command(), scanner or stubs["scanner"], stubs["dnlib"], ["/libs/one.dll"], [], mods)

    def test_parses_results_in_the_order_of_mods(self, stub_assemblies):
        broken, clean, unresolved, unreadable = self.scan(
            stub_assemblies, ["/mods/Broken.dll", "/mods/Clean.dll", "/mods/Unresolved.dll", "/mods/Unreadable.dll"])
        assert broken.missing[0] == MissingMember("BroMakerLib", "Hero::Gone(System.Int32)", ("Bro.Start", "Bro.Update"))
        assert broken.missing[1] == MissingMember("RocketLib", "Menu::Open()", ())
        assert clean == ScanResult()
        assert unresolved.unresolved == ["Base::Call() (via Base)"]
        assert unreadable.error == "BadImageFormatException: line one line two"

    def test_a_library_without_the_scanner_says_so(self, stub_assemblies):
        scanner = stub_assemblies["no_scanner"]
        with pytest.raises(CompatError, match=f"{scanner} has no ReferenceScanner"):
            self.scan(stub_assemblies, ["/mods/Clean.dll"], scanner=scanner)

    def test_a_scanner_lacking_the_routine_exits_nonzero(self, stub_assemblies):
        with pytest.raises(CompatError, match="without the expected constructor or Scan method"):
            self.scan(stub_assemblies, ["/mods/Clean.dll"], scanner=stub_assemblies["no_scan"])

    def test_a_scanner_that_will_not_load_exits_nonzero(self, stub_assemblies, tmp_path):
        garbage = tmp_path / "RocketLib.dll"
        garbage.write_bytes(b"not an assembly")
        with pytest.raises(CompatError, match="Could not load"):
            self.scan(stub_assemblies, [], scanner=str(garbage))


class TestCommandEndToEnd:
    """bt compat-check as a process, against the stub scanner: nothing reaches the network."""

    def run(self, world, env_paths, *extra):
        add_file(world.corpus, "UMM-UMM", "1.1.0", "UMM/Core/dnlib.dll", Path(env_paths["dnlib"]).read_bytes())
        return run_bt(["compat-check", "BroMakerLib", "--corpus", str(world.corpus), "--libs", str(world.libs), *extra],
                      world.repo, timeout=60)

    def test_a_regression_exits_1_and_is_named(self, world, stub_assemblies):
        add_consumer(world.corpus, "A-Regressed", "1.0.0", "Regressed.dll")
        add_consumer(world.corpus, "B-Broken", "1.0.0", "Broken.dll")
        add_consumer(world.corpus, "C-Fine", "1.0.0", "Clean.dll")
        add_consumer(world.corpus, "D-Bad", "1.0.0", "Unreadable.dll")
        result = self.run(world, stub_assemblies, "--with", stub_assemblies["scanner"])
        assert result.returncode == 1, result.stdout
        out = result.stdout
        breaks = section(out, "This build breaks 1 mod", "Already broken on published BroMaker 2.6.2")
        assert "A-Regressed 1.0.0  Regressed.dll" in breaks
        assert "Hero::Gone(System.Int32)" in breaks and "used in Bro.Start; Bro.Update" in breaks
        assert "Menu::Open" not in breaks
        assert "B-Broken 1.0.0  Broken.dll" in section(out, "Already broken", "Still working")
        assert "C-Fine 1.0.0  Clean.dll" in section(out, "Still working", "Warnings")
        assert "D-Bad 1.0.0  Unreadable.dll: not checked: BadImageFormatException" in out[out.index("Warnings"):]

    def test_nothing_new_exits_0(self, world, stub_assemblies):
        add_consumer(world.corpus, "C-Fine", "1.0.0", "Clean.dll")
        result = self.run(world, stub_assemblies, "--with", stub_assemblies["scanner"])
        assert result.returncode == 0, result.stdout
        assert "This build breaks 0 mods" in result.stdout

    def test_a_rocketlib_without_the_scanner_ends_in_an_error_line(self, world, stub_assemblies):
        result = self.run(world, stub_assemblies, "--with", stub_assemblies["no_scanner"])
        assert result.returncode == 1
        assert f"Error: {stub_assemblies['no_scanner']} has no ReferenceScanner" in result.stdout
        assert "Traceback" not in result.stdout

    def test_the_runner_source_has_no_syntax_past_csharp_5(self, stub_assemblies, tmp_path):
        compiler = shutil.which("mcs")
        if not compiler:
            pytest.skip("needs mcs")
        result = subprocess.run([compiler, "-langversion:5", f"-out:{tmp_path / 'r.exe'}", str(compat.RUNNER_SOURCE)],
                                capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr


class TestPackaging:
    def test_pyproject_ships_the_runner_source(self):
        pyproject = (FIXTURES_DIR.parent / "pyproject.toml").read_text(encoding="utf-8")
        assert '"compat_runner.cs"' in pyproject
        assert compat.RUNNER_SOURCE.is_file()

    def test_compat_check_is_in_both_completions(self):
        completions = FIXTURES_DIR.parent / "completions"
        for script in ("broforce-tools", "broforce-tools-completion.ps1"):
            text = (completions / script).read_text(encoding="utf-8")
            assert "compat-check" in text and "--corpus" in text and "--libs" in text and "--with" in text
