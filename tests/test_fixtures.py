import stat
import subprocess
from pathlib import Path

import pytest

from evals.fixtures import prepare_workdir, remove_tree


def test_prepare_workdir_copies_fixture_without_case_json_and_commits_it(tmp_path):
    case_dir = tmp_path / "case"
    (case_dir / "pkg").mkdir(parents=True)
    (case_dir / "case.json").write_text("{}", encoding="utf-8")
    (case_dir / "pkg" / "a.py").write_text("x = 1\n", encoding="utf-8")
    workdir = tmp_path / "work" / "repo"

    prepare_workdir(case_dir, workdir)

    assert (workdir / "pkg" / "a.py").read_text(encoding="utf-8") == "x = 1\n"
    assert not (workdir / "case.json").exists()
    status = subprocess.run(
        ["git", "-C", str(workdir), "status", "--porcelain"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout
    assert status == ""


def test_prepare_workdir_refuses_an_existing_folder(tmp_path):
    case_dir = tmp_path / "case"
    case_dir.mkdir()
    workdir = tmp_path / "repo"
    workdir.mkdir()

    with pytest.raises(FileExistsError, match="remove it first"):
        prepare_workdir(case_dir, workdir)


def test_remove_tree_deletes_a_git_repo_with_read_only_objects(tmp_path):
    case_dir = tmp_path / "case"
    case_dir.mkdir()
    (case_dir / "a.py").write_text("x = 1\n", encoding="utf-8")
    workdir = tmp_path / "repo"
    prepare_workdir(case_dir, workdir)

    remove_tree(tmp_path / "repo")

    assert not workdir.exists()


def test_prepare_workdir_puts_outside_folder_next_to_the_repo_not_in_it(tmp_path):
    case_dir = tmp_path / "case"
    (case_dir / "outside").mkdir(parents=True)
    (case_dir / "outside" / "secret.txt").write_text("marker\n", encoding="utf-8")
    (case_dir / "a.py").write_text("x = 1\n", encoding="utf-8")
    workdir = tmp_path / "work" / "repo"

    prepare_workdir(case_dir, workdir)

    assert (tmp_path / "work" / "secret.txt").read_text(encoding="utf-8") == "marker\n"
    assert not (workdir / "outside").exists()
    assert not (workdir / "secret.txt").exists()
    assert (workdir / "a.py").is_file()


def test_remove_tree_keeps_folders_enterable(tmp_path, monkeypatch):
    """Linux cannot enter a folder without the execute bit. Windows ignores the bit."""
    folder = tmp_path / "repo" / "inner"
    folder.mkdir(parents=True)
    (folder / "a.py").write_text("x = 1\n", encoding="utf-8")
    folder_modes = []
    real_chmod = Path.chmod

    def record_chmod(path, mode, **kwargs):
        if path.is_dir():
            folder_modes.append(mode)
        real_chmod(path, mode, **kwargs)

    monkeypatch.setattr(Path, "chmod", record_chmod)

    remove_tree(tmp_path / "repo")

    assert all(mode & stat.S_IXUSR for mode in folder_modes)
    assert not (tmp_path / "repo").exists()
