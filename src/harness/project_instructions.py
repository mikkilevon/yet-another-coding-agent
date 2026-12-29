"""Read the workspace's AGENTS.md. A plain function: no Temporal, no model, easy to test."""

import stat
from pathlib import Path

from harness.tools import openable_path, safe_path, to_lf

FILE_NAME = "AGENTS.md"


class BadProjectInstructionsError(ValueError):
    """AGENTS.md is there, but the run cannot use it. The message is for the user."""

    def __init__(self, problem: str, fix: str) -> None:
        super().__init__(f"{FILE_NAME} cannot be used: {problem}. {fix}. Then start the run again.")


def _resolved(root: Path) -> Path:
    """The file AGENTS.md leads to. A symlink may not bring in a file the agent may not open."""
    fix = f"Replace {FILE_NAME} with a file that holds the text"
    try:
        safe_path(root, FILE_NAME)
    except ValueError as error:
        raise BadProjectInstructionsError("it leads outside the workspace", fix) from error
    try:
        return openable_path(root, FILE_NAME)
    except ValueError as error:
        problem = "it leads to git data, an .env file or a private key, which are off limits"
        raise BadProjectInstructionsError(problem, fix) from error


def _unreadable(error: OSError) -> BadProjectInstructionsError:
    return BadProjectInstructionsError(
        f"it cannot be read ({error.strerror})", "Check that it exists and that you may read it"
    )


def _is_present(root: Path) -> bool:
    """Whether the workspace has an AGENTS.md of any kind, even a symlink to nothing."""
    try:
        (root / FILE_NAME).lstat()
    except FileNotFoundError:
        return False
    return True


def _read_text(root: Path) -> str:
    target = _resolved(root)
    if not stat.S_ISREG(target.stat().st_mode):
        raise BadProjectInstructionsError(
            "it is not a file", f"Rename it, or replace it with a text file named {FILE_NAME}"
        )
    # Windows editors may start a UTF-8 file with a byte order mark, which utf-8-sig drops.
    return to_lf(target.read_bytes().decode("utf-8-sig"))


def read_project_instructions(root: Path) -> str:
    """The whole text of AGENTS.md in the workspace. Empty when it is missing or blank."""
    try:
        text = _read_text(root) if _is_present(root) else ""
    except UnicodeDecodeError as error:
        raise BadProjectInstructionsError("it is not UTF-8 text", "Save it as UTF-8") from error
    except OSError as error:
        raise _unreadable(error) from error
    return text if text.strip() else ""
