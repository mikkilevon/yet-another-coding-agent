"""Run git in a workspace without running programs the project supplies.

Git commands here need no approval, so nothing in the project may decide what they start.
See docs/adr/0001-commands-need-approval.md.
"""

import os
import shutil
import subprocess
from pathlib import Path


def find_git(workspace: Path) -> str:
    """The git on PATH that is not inside the workspace.

    Windows would also look in the current folder, before PATH.
    """
    root = workspace.resolve()
    for name in os.environ.get("PATH", "").split(os.pathsep):
        folder = Path(name)
        if not folder.is_absolute() or folder.resolve().is_relative_to(root):
            continue
        if program := shutil.which(str(folder / "git")):
            return program
    raise FileNotFoundError("git is not on PATH. Install it or add its folder to PATH")


def run_git(workspace: Path, *args: str, timeout: float | None = None) -> bytes:
    """The output of a git command. Raises CalledProcessError when git fails."""
    return subprocess.run(
        # The project's git config can name a program in core.fsmonitor.
        [find_git(workspace), "-c", "core.fsmonitor=false", *args],
        cwd=workspace,
        check=True,
        capture_output=True,
        timeout=timeout,
    ).stdout
