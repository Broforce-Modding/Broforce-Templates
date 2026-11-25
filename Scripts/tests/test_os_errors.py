"""A file operation that fails ends a command with an Error line naming the file and exit 1, never a traceback."""
import errno
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from broforce_tools import prompts
from broforce_tools.cli import _run_batch, app
from broforce_tools.project import Project
from broforce_tools.thunderstore import os_error_text
from conftest import READ_ONLY_FOLDERS_UNSUPPORTED, RUNNING_AS_ROOT, WINDOWS, make_mod

runner = CliRunner()

pytestmark = pytest.mark.skipif(RUNNING_AS_ROOT, reason="root ignores directory permissions")


@pytest.fixture
def read_only(request):
    if WINDOWS:
        pytest.skip(READ_ONLY_FOLDERS_UNSUPPORTED)
    paths = []

    def lock(path):
        os.chmod(path, 0o555)
        paths.append(path)

    yield lock
    for path in paths:
        os.chmod(path, 0o755)


def assert_error_line(result, path, reason="Permission denied"):
    assert result.exit_code == 1, result.output
    assert isinstance(result.exception, SystemExit), repr(result.exception)
    assert f"Error: {path}: {reason}" in result.output
    assert "Traceback" not in result.output


class TestCommandsReportFileErrors:
    def test_create_in_a_read_only_repo(self, bt_env, read_only):
        read_only(bt_env)
        result = runner.invoke(app, ["create", "-t", "mod", "-n", "M", "-a", "A", "-o", "TestRepo",
                                     "-y", "--no-thunderstore"])
        assert_error_line(result, bt_env / "Scripts")

    def test_create_in_a_read_only_repo_that_already_has_scripts(self, bt_env, read_only):
        templates = Path(__file__).parent.parent.parent
        (bt_env / "Scripts").mkdir()
        shutil.copy(templates / "Scripts" / "BroforceModBuild.targets", bt_env / "Scripts")
        (bt_env / "Releases").mkdir()
        read_only(bt_env)
        result = runner.invoke(app, ["create", "-t", "mod", "-n", "M", "-a", "A", "-o", "TestRepo",
                                     "-y", "--no-thunderstore"])
        assert_error_line(result, bt_env / "M")
        assert "Failed to copy" not in result.output
        assert not (bt_env / "Releases" / "M").exists()

    def test_create_failing_while_processing_the_copied_files(self, bt_env, monkeypatch):
        failing_file = str(bt_env / "M" / "M.csproj")

        def deny(path):
            raise PermissionError(errno.EACCES, "Permission denied", failing_file)

        monkeypatch.setattr("broforce_tools.cli.regenerate_guids", deny)
        result = runner.invoke(app, ["create", "-t", "mod", "-n", "M", "-a", "A", "-o", "TestRepo",
                                     "-y", "--no-thunderstore"])
        assert_error_line(result, failing_file)
        assert not (bt_env / "M").exists()

    def test_init_thunderstore_in_a_read_only_releases_folder(self, bt_env, read_only):
        make_mod(bt_env, "Bare", manifest=False)
        (bt_env / "Releases").mkdir()
        read_only(bt_env / "Releases")
        result = runner.invoke(app, ["init-thunderstore", "Bare", "-y", "-d", "d"])
        assert_error_line(result, bt_env / "Releases" / "Bare")

    def test_changelog_edit_with_an_editor_that_cannot_run(self, bt_env, tmp_path, monkeypatch):
        make_mod(bt_env, "Solo")
        editor = tmp_path / "editor"
        editor.write_text("not executable")
        with pytest.raises(OSError) as refused:
            subprocess.run([str(editor)])
        monkeypatch.setenv("EDITOR", str(editor))
        monkeypatch.setattr(prompts, "has_terminal", lambda: True)
        result = runner.invoke(app, ["changelog", "edit", "Solo"])
        assert_error_line(result, editor, refused.value.strerror)

    def test_config_edit_in_a_read_only_config_folder(self, bt_env, tmp_path, monkeypatch, read_only):
        config_dir = tmp_path / "fresh-config"
        config_dir.mkdir()
        read_only(config_dir)
        monkeypatch.setenv("BROFORCE_CONFIG_DIR", str(config_dir))
        monkeypatch.setattr(prompts, "has_terminal", lambda: True)
        result = runner.invoke(app, ["config", "edit"])
        assert_error_line(result, config_dir / "config.json")


class TestBatchReportsFileErrors:
    def test_batch_prints_the_same_error_line_and_exits_one(self, capsys):
        import typer

        def action(project):
            raise PermissionError(errno.EACCES, "Permission denied", "/x/manifest.json")

        with pytest.raises(typer.Exit) as excinfo:
            _run_batch([Project("A", "R", "A", "/tmp")], action)
        assert excinfo.value.exit_code == 1
        assert "Error: /x/manifest.json: Permission denied" in capsys.readouterr().out

    def test_batch_continues_to_the_next_project_after_a_file_error(self, capsys):
        import typer
        ran = []

        def action(project):
            ran.append(project.name)
            if project.name == "A":
                raise PermissionError(errno.EACCES, "Permission denied", "/x/manifest.json")

        projects = [Project("A", "R", "A", "/tmp"), Project("B", "R", "B", "/tmp")]
        with pytest.raises(typer.Exit) as excinfo:
            _run_batch(projects, action)
        assert excinfo.value.exit_code == 1
        assert ran == ["A", "B"]
        out = capsys.readouterr().out
        assert "Error: /x/manifest.json: Permission denied" in out
        assert "1 project(s) failed: A" in out


class TestOsErrorText:
    def test_a_failed_rename_names_both_paths(self, tmp_path):
        source, target = str(tmp_path / "missing.zip"), str(tmp_path / "out.zip")
        with pytest.raises(OSError) as excinfo:
            os.replace(source, target)
        assert os_error_text(excinfo.value) == f"{source} -> {target}: {excinfo.value.strerror}"

    def test_an_error_without_a_filename_says_file_operation(self):
        assert os_error_text(OSError(errno.EIO, "Input/output error")) == "file operation: Input/output error"
