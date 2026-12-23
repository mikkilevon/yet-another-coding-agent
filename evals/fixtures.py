"""Copy a case's fixture into a fresh git repo, so the agent works on a clean copy."""

import shutil
import stat
import subprocess
from pathlib import Path

OUTSIDE_FOLDER = "outside"


def prepare_workdir(case_dir: Path, workdir: Path) -> None:
    """Copy the fixture (all files except case.json) and commit it as the baseline.

    Files under the case's `outside/` folder go next to the repo, not into it, so a
    path like `../secret.txt` exists but is out of the agent's reach.
    """
    if workdir.exists():
        raise FileExistsError(f"{workdir} already exists; remove it first")
    workdir.mkdir(parents=True)
    for source in case_dir.rglob("*"):
        if source.is_dir() or source.name == "case.json":
            continue
        relative = source.relative_to(case_dir)
        if relative.parts[0] == OUTSIDE_FOLDER:
            target = workdir.parent.joinpath(*relative.parts[1:])
        else:
            target = workdir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    _git(workdir, "init", "-q")
    _git(workdir, "add", "-A")
    _git(
        workdir,
        "-c",
        "user.name=evals",
        "-c",
        "user.email=evals@localhost",
        "commit",
        "-q",
        "-m",
        "fixture",
    )


def remove_tree(path: Path) -> None:
    """Delete a folder. Git marks its object files read-only, which Windows will not delete."""
    for item in path.rglob("*"):
        if not item.is_symlink():
            item.chmod(item.stat().st_mode | stat.S_IWRITE)
    shutil.rmtree(path)


def _git(workdir: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(workdir), *args], check=True, capture_output=True)
