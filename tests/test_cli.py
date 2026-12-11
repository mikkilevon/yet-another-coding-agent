import asyncio
import subprocess
import sys

import pytest

import cli


def _init_repo(path):
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True)


def test_git_returns_command_output(tmp_path):
    _init_repo(tmp_path)
    (tmp_path / "new.txt").write_text("x", encoding="utf-8")

    assert cli.git(tmp_path, "status", "--porcelain").strip() == "?? new.txt"


def test_git_raises_outside_a_repository(tmp_path):
    with pytest.raises(subprocess.CalledProcessError):
        cli.git(tmp_path, "status", "--porcelain")


def test_main_refuses_folder_that_is_not_a_git_repository(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["cli.py", "fix it", "--dir", str(tmp_path)])

    with pytest.raises(SystemExit, match="Not a git repository"):
        asyncio.run(cli.main())


def test_main_refuses_repository_with_uncommitted_changes(tmp_path, monkeypatch):
    _init_repo(tmp_path)
    (tmp_path / "dirty.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["cli.py", "fix it", "--dir", str(tmp_path)])

    with pytest.raises(SystemExit, match="Commit or stash your changes first"):
        asyncio.run(cli.main())
