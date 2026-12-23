"""File tools as plain functions: no Temporal, no model, easy to test."""

from collections.abc import Iterable
from difflib import SequenceMatcher, get_close_matches
from itertools import islice
from pathlib import Path, PurePosixPath

MAX_CHARS = 4000
MAX_MATCHES = 5
# How alike two names must be, from 0 to 1. Lower values suggest unrelated files.
NAME_SIMILARITY = 0.75


class MissingPathError(ValueError):
    """The model named a file or folder that does not exist."""

    def __init__(self, path: str, kind: str) -> None:
        super().__init__(f"no {kind} '{path}'. Call list_files to see what exists")
        self.path = path
        self.kind = kind


def safe_path(root: Path, path: str) -> Path:
    root = root.resolve()
    target = (root / path).resolve()
    if not target.is_relative_to(root):
        raise ValueError(f"'{path}' is outside the workspace")
    return target


def existing_folder(root: Path, path: str) -> Path:
    target = safe_path(root, path)
    if target.is_file():
        raise ValueError(f"'{path}' is a file. Use read_file to read it")
    if not target.is_dir():
        raise MissingPathError(path, "folder")
    return target


def _entries_on_disk(folder: Path) -> dict[str, bool]:
    """Every name in the folder except .git, and whether it is a folder."""
    return {item.name: item.is_dir() for item in folder.iterdir() if item.name != ".git"}


def _entries_in_git(root: Path, prefix: Path, git_files: list[str]) -> dict[str, bool]:
    """Like _entries_on_disk, for the files git shows. Git still lists files deleted from disk."""
    start = "" if prefix == Path() else f"{prefix.as_posix()}/"
    entries: dict[str, bool] = {}
    for file in git_files:
        name, is_nested, _ = file.removeprefix(start).partition("/")
        if not file.startswith(start) or name in entries or not (root / file).exists():
            continue
        # A submodule is one entry without a slash, but it is a folder.
        entries[name] = bool(is_nested) or (root / file).is_dir()
    return entries


def format_listing(entries: list[str], limit: int = MAX_CHARS) -> str:
    """One entry per line. Whole entries are cut to fit the limit, and the last line counts them."""
    text = "\n".join(entries)
    if len(text) <= limit:
        return text or "(empty folder)"
    room = limit - len(f"[{len(entries)} more entries not shown]")
    shown: list[str] = []
    for entry in entries:
        room -= len(entry) + 1
        if room < 0:
            break
        shown.append(entry)
    return "\n".join([*shown, f"[{len(entries) - len(shown)} more entries not shown]"])


def list_folder(root: Path, path: str, git_files: list[str]) -> str:
    """One level of a folder: folders first, each entry as a path from the workspace.

    Shows what git shows. A folder git has nothing for, such as an ignored one, is read from disk.
    """
    folder = existing_folder(root, path)
    prefix = folder.relative_to(root.resolve())
    entries = _entries_in_git(root, prefix, git_files) or _entries_on_disk(folder)
    folders = sorted(f"{(prefix / name).as_posix()}/" for name in entries if entries[name])
    files = sorted((prefix / name).as_posix() for name in entries if not entries[name])
    return format_listing(folders + files)


def _parent_folders(files: list[str]) -> set[str]:
    return {
        folder.as_posix()
        for file in files
        for folder in PurePosixPath(file).parents
        if folder != PurePosixPath()
    }


def close_matches(path: str, candidates: Iterable[str]) -> list[str]:
    """Candidates with the same or a similar last name, the most similar whole path first."""
    wanted = path.replace("\\", "/").rstrip("/").lower()
    by_name: dict[str, list[str]] = {}
    for candidate in candidates:
        by_name.setdefault(PurePosixPath(candidate).name.lower(), []).append(candidate)
    name = PurePosixPath(wanted).name
    similar = get_close_matches(name, by_name, n=MAX_MATCHES, cutoff=NAME_SIMILARITY)
    names = [name] if name in by_name else similar
    found = sorted(match for similar_name in names for match in by_name[similar_name])
    return sorted(
        found, key=lambda match: SequenceMatcher(None, wanted, match.lower()).ratio(), reverse=True
    )


def missing_path_text(root: Path, error: MissingPathError, git_files: list[str]) -> str:
    """The error with a few close matches, or as it is when nothing is close."""
    is_folder = error.kind == "folder"
    candidates = _parent_folders(git_files) if is_folder else git_files
    existing = (m for m in close_matches(error.path, candidates) if (root / m).exists())
    matches = [f"{match}/" if is_folder else match for match in islice(existing, MAX_MATCHES)]
    if not matches:
        return str(error)
    return "\n".join([f"no {error.kind} '{error.path}'. Close matches:", *matches])


def existing_file(root: Path, path: str) -> Path:
    target = safe_path(root, path)
    if not target.is_file():
        raise MissingPathError(path, "file")
    return target


def read_file(root: Path, path: str) -> str:
    text = existing_file(root, path).read_text(encoding="utf-8")
    if len(text) > MAX_CHARS:
        return text[:MAX_CHARS] + "\n[truncated]"
    return text


def prepare_edit(root: Path, path: str, old_text: str, new_text: str) -> str:
    """Return the new file content without writing anything."""
    content = existing_file(root, path).read_text(encoding="utf-8")
    count = content.count(old_text) if old_text else 0
    if count != 1:
        raise ValueError(f"old_text must match exactly once, but matched {count} times")
    return content.replace(old_text, new_text)


def write_file(root: Path, path: str, content: str) -> None:
    """Safe to repeat: writing the same content twice gives the same result."""
    target = safe_path(root, path)
    temp = target.with_name(target.name + ".tmp")
    temp.write_text(content, encoding="utf-8", newline="")
    temp.replace(target)


COMMAND_TIMEOUT_SECONDS = 120
HEAD_CHARS = 1000


def shell_name(platform: str) -> str:
    """The name of the shell that runs commands on this platform."""
    return "PowerShell" if platform == "win32" else "sh"


def shell_argv(command: str, platform: str) -> list[str]:
    """The program and arguments that run a command line in the workspace's shell."""
    if platform == "win32":
        utf8_output = "[Console]::OutputEncoding = [Text.Encoding]::UTF8;"
        return [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            f"{utf8_output} {command}",
        ]
    return ["/bin/sh", "-c", command]


def trim_output(text: str, limit: int = MAX_CHARS) -> str:
    """Keep the first HEAD_CHARS and the last part of the text, and say how much was cut."""
    if len(text) <= limit:
        return text
    head = text[:HEAD_CHARS]
    tail = text[-(limit - HEAD_CHARS) :]
    cut = len(text) - len(head) - len(tail)
    return f"{head}\n[... {cut} chars cut ...]\n{tail}"


def format_command_result(exit_code: int | None, output: str, timed_out: bool) -> str:
    """The text the model reads for a command that ran."""
    header = (
        f"TIMED OUT after {COMMAND_TIMEOUT_SECONDS}s" if timed_out else f"exit code: {exit_code}"
    )
    body = trim_output(output.replace("\r\n", "\n")).rstrip()
    return f"{header}\n{body}" if body else header
