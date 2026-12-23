import os
import subprocess
from pathlib import Path

import pytest

from harness import git


@pytest.fixture
def make_git():
    """Create an empty program named git in a folder."""

    def make(folder: Path) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        program = folder / ("git.exe" if os.name == "nt" else "git")
        program.write_bytes(b"")
        program.chmod(0o755)
        return program

    return make


def test_find_git_skips_the_workspace_and_relative_folders(tmp_path, make_git, monkeypatch):
    workspace = tmp_path / "workspace"
    inside = make_git(workspace / "bin")
    outside = make_git(tmp_path / "programs")
    folders = ["", ".", "bin", str(inside.parent), str(outside.parent)]
    monkeypatch.setenv("PATH", os.pathsep.join(folders))
    monkeypatch.chdir(workspace)

    assert Path(git.find_git(workspace)).samefile(outside)


def test_find_git_says_how_to_recover_when_git_is_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "")

    with pytest.raises(FileNotFoundError, match="not on PATH"):
        git.find_git(tmp_path)


def test_run_git_raises_when_git_fails(tmp_path):
    with pytest.raises(subprocess.CalledProcessError):
        git.run_git(tmp_path, "no-such-command")


def test_run_git_does_not_run_a_program_named_in_the_project_config(tmp_path):
    git.run_git(tmp_path, "init", "-q")
    (tmp_path / "a.py").write_text("x", encoding="utf-8")
    git.run_git(tmp_path, "add", "-A")
    git.run_git(tmp_path, "config", "core.fsmonitor", "echo ran > hook-ran.txt; false")

    git.run_git(tmp_path, "status", "--porcelain")

    assert not (tmp_path / "hook-ran.txt").exists()
