"""File tools as plain functions: no Temporal, no model, easy to test."""

import errno
import hashlib
import os
import re
import sys
from bisect import bisect_left
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from difflib import SequenceMatcher, get_close_matches
from fnmatch import fnmatchcase
from itertools import islice
from pathlib import Path, PurePosixPath
from typing import Literal

MAX_CHARS = 4000
MAX_MATCHES = 5
MAX_LINE_NUMBERS = 10
# How alike two names must be, from 0 to 1. Lower values suggest unrelated files.
NAME_SIMILARITY = 0.75
# Files and folders the file tools may not open, in lower case. Matched on every part of a path.
BLOCKED_NAME_PATTERNS = (
    ".git",
    ".env*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "id_rsa",
    "id_dsa",
    "id_ecdsa",
    "id_ecdsa_sk",
    "id_ed25519",
    "id_ed25519_sk",
)
UNBLOCKED_NAME = ".env.example"
# States of a path besides the hash of a file. See path_state.
ABSENT = "absent"
FOLDER = "folder"
# Errors for a path no file can have, such as a name that is too long or holds a "?" on Windows.
# A retry would fail again. Windows says "not found" for some of them.
BAD_PATH_ERRORS = {
    errno.EINVAL,
    errno.ENAMETOOLONG,
    errno.ENOENT,
    errno.ENOTDIR,
    errno.EEXIST,
}
LINE_ENDING = re.compile(r"\r\n|\r|\n")


class MissingPathError(ValueError):
    """The model named a file or folder that does not exist."""

    def __init__(self, path: str, kind: Literal["file", "folder"]) -> None:
        super().__init__(f"no {kind} '{path}'. Call the list tool to see what exists")
        self.path = path
        self.kind = kind


def safe_path(root: Path, path: str) -> Path:
    root = root.resolve()
    target = (root / path).resolve()
    if not target.is_relative_to(root):
        raise ValueError(f"'{path}' is outside the workspace")
    return target


def _is_blocked_name(name: str) -> bool:
    """Whether one part of a path is off limits. Ignores case."""
    lower = name.lower()
    # Windows opens .env for ".env.", ".env " and ".env::$DATA" too.
    spellings = {lower, lower.partition(":")[0].rstrip(". ")}
    return any(
        spelling != UNBLOCKED_NAME and fnmatchcase(spelling, pattern)
        for spelling in spellings
        for pattern in BLOCKED_NAME_PATTERNS
    )


def _names_in_workspace(root: Path, path: Path) -> tuple[str, ...]:
    """The parts of the path below the workspace, whose own folders may have any name."""
    for base in (root, root.resolve()):
        if path.is_relative_to(base):
            return path.relative_to(base).parts
    # An absolute path that reaches the workspace by another name. Checking too much is safe.
    return path.parts


def openable_path(root: Path, path: str) -> Path:
    """safe_path for a file tool that opens the file: also refuses git data, .env and key files.

    Checks the path as given and the resolved one, so a symlink is refused at either end.
    """
    target = safe_path(root, path)
    names = _names_in_workspace(root, root / path) + _names_in_workspace(root, target)
    if any(_is_blocked_name(name) for name in names):
        raise ValueError(
            f"the file tools may not open '{path}'. "
            "Git data, .env files and private keys are off limits. Continue without it"
        )
    return target


def existing_folder(root: Path, path: str) -> Path:
    target = safe_path(root, path)
    if target.is_file():
        raise ValueError(f"'{path}' is a file. Use the read tool")
    if not target.is_dir():
        raise MissingPathError(path, "folder")
    return target


def _entries_on_disk(folder: Path) -> set[str]:
    """The names in the folder except .git. Folders end in /."""
    return {
        f"{item.name}/" if item.is_dir() else item.name
        for item in folder.iterdir()
        if item.name != ".git"
    }


def _entries_in_git(root: Path, prefix: str, git_files: list[str]) -> set[str]:
    """Like _entries_on_disk, for the files git shows. Git still lists files deleted from disk."""
    entries: set[str] = set()
    for file in git_files:
        # Git shows an untracked nested repo as one entry, "vendor/dep/", and not its files.
        if not file.startswith(prefix) or file == prefix:
            continue
        name, separator, _ = file.removeprefix(prefix).partition("/")
        if name + separator in entries or not (root / file).exists():
            continue
        # A submodule is one entry without a slash, but it is a folder.
        is_folder = separator or (root / file).is_dir()
        entries.add(f"{name}/" if is_folder else name)
    return entries


def _not_shown(count: int) -> str:
    return f"[{count} more entries not shown]"


def format_listing(entries: list[str], limit: int = MAX_CHARS) -> str:
    """One entry per line. Whole entries are cut to fit the limit, and the last line counts them."""
    text = "\n".join(entries)
    if len(text) <= limit:
        return text or "(empty folder)"
    room = limit - len(_not_shown(len(entries)))
    shown: list[str] = []
    for entry in entries:
        room -= len(entry) + 1
        if room < 0:
            break
        shown.append(entry)
    return "\n".join([*shown, _not_shown(len(entries) - len(shown))])


def list_folder(root: Path, path: str, git_files: list[str]) -> str:
    """One level of a folder: folders first, each entry as a path from the workspace.

    Shows what git shows. A folder git has nothing for, such as an ignored one, is read from disk.
    """
    folder = existing_folder(root, path)
    relative = folder.relative_to(root.resolve())
    prefix = "" if relative == Path() else f"{relative.as_posix()}/"
    try:
        entries = _entries_in_git(root, prefix, git_files) or _entries_on_disk(folder)
    except PermissionError as error:
        raise ValueError(f"may not read folder '{path}'") from error
    in_order = sorted(entries, key=lambda entry: (not entry.endswith("/"), entry))
    return format_listing([prefix + entry for entry in in_order])


def _folders_of(files: list[str]) -> set[str]:
    """Every folder the files are in. A nested repo, "vendor/dep/", is a folder itself."""
    folders = {folder.as_posix() for file in files for folder in PurePosixPath(file).parents}
    nested_repos = {file.rstrip("/") for file in files if file.endswith("/")}
    return (folders | nested_repos) - {"."}


def close_matches(
    path: str, candidates: Iterable[str], is_match: Callable[[str], bool]
) -> list[str]:
    """Up to MAX_MATCHES candidates with the same last name, or else a similar one.

    The most similar whole path comes first. is_match says whether a candidate may be suggested.
    """
    wanted = path.replace("\\", "/").rstrip("/").lower()
    by_name: dict[str, list[str]] = {}
    for candidate in candidates:
        by_name.setdefault(PurePosixPath(candidate).name.lower(), []).append(candidate)

    def best(names: list[str]) -> list[str]:
        found = sorted(match for name in names for match in by_name.get(name, []))
        found.sort(key=lambda match: SequenceMatcher(None, wanted, match.lower()).ratio())
        return list(islice(filter(is_match, reversed(found)), MAX_MATCHES))

    name = PurePosixPath(wanted).name
    return best([name]) or best(
        get_close_matches(name, by_name, n=MAX_MATCHES, cutoff=NAME_SIMILARITY)
    )


def missing_path_text(root: Path, error: MissingPathError, git_files: list[str]) -> str:
    """The error with a few close matches, or as it is when nothing is close."""
    if error.kind == "folder":
        folders = close_matches(error.path, _folders_of(git_files), lambda m: (root / m).is_dir())
        matches = [f"{folder}/" for folder in folders]
    else:
        matches = close_matches(error.path, git_files, lambda m: (root / m).is_file())
    if not matches:
        return str(error)
    return "\n".join([f"no {error.kind} '{error.path}'. Close matches:", *matches])


def existing_file(root: Path, path: str) -> Path:
    target = openable_path(root, path)
    if not target.is_file():
        raise MissingPathError(path, "file")
    return target


def to_lf(text: str) -> str:
    """The text as read_file shows it: every line ending is LF, also a lone CR."""
    return LINE_ENDING.sub("\n", text)


def _lines_that_fit(lines: list[str]) -> int:
    """How many whole lines from the start fit in MAX_CHARS, joined by LF. At least one."""
    size = -1  # The first line has no LF before it.
    for count, line in enumerate(lines):
        size += 1 + len(line)
        if size > MAX_CHARS:
            return max(count, 1)
    return len(lines)


def format_page(lines: list[str], offset: int, limit: int | None) -> str:
    """Part of a file from line offset, after a header that says which part it is.

    MAX_CHARS caps the lines, not the header. A line over the cap is a page of its own, cut short.
    """
    wanted = lines[offset - 1 :][:limit]
    shown = wanted[: _lines_that_fit(wanted)]
    last = offset + len(shown) - 1
    header = [f"lines {offset}-{last} of {len(lines)}"]
    text = "\n".join(shown)
    if len(text) > MAX_CHARS:
        header.append(f"line {offset} cut to {MAX_CHARS} of its {len(text)} characters")
    if last < len(lines):
        header.append(f"next offset {last + 1}")
    return f"[{', '.join(header)}]\n{text[:MAX_CHARS]}"


def read_file(root: Path, path: str, offset: int = 1, limit: int | None = None) -> str:
    """The whole file, or the page of it that starts at line offset. Both numbers are 1 or more."""
    try:
        text = to_lf(existing_file(root, path).read_bytes().decode("utf-8"))
    except UnicodeDecodeError as error:
        raise ValueError(
            f"'{path}' is not UTF-8 text, so the read tool cannot show it. Continue without it"
        ) from error
    # Not splitlines(), which also splits on characters that the edit errors do not count as lines.
    lines = text.removesuffix("\n").split("\n") if text else []
    if offset > max(len(lines), 1):
        count = f"{len(lines)} {'line' if len(lines) == 1 else 'lines'}"
        raise ValueError(f"offset {offset} is past the end of '{path}', which has {count}")
    is_whole = offset == 1 and (limit is None or limit >= len(lines))
    if is_whole and len(text.removesuffix("\n")) <= MAX_CHARS:
        return text
    return format_page(lines, offset, limit)


def main_line_ending(content: str) -> str:
    """The most common line ending, the first one used on a tie, or LF when there is none."""
    endings = Counter(LINE_ENDING.findall(content))
    return endings.most_common(1)[0][0] if endings else "\n"


def _index_in_original(content: str, lf_index: int) -> int:
    """Where a position in to_lf(content) is in content. Only CRLF changes the length."""
    index = lf_index
    for crlf in re.finditer("\r\n", content):
        if crlf.start() >= index:
            break
        index += 1
    return index


def _match_starts(text: str, wanted: str) -> list[int]:
    """Where each match starts. Overlapping matches all count: each is another place to edit."""
    starts: list[int] = []
    start = text.find(wanted)
    while start != -1:
        starts.append(start)
        start = text.find(wanted, start + 1)
    return starts


def _lines_text(text: str, starts: list[int]) -> str:
    """The lines the positions are on, such as "lines 2, 5". Only the first few are named."""
    line_ends = [end.start() for end in re.finditer("\n", text)]
    lines = sorted({bisect_left(line_ends, start) + 1 for start in starts})
    named = ", ".join(str(line) for line in lines[:MAX_LINE_NUMBERS])
    more = f" and {len(lines) - MAX_LINE_NUMBERS} more" if len(lines) > MAX_LINE_NUMBERS else ""
    return f"{'line' if len(lines) == 1 else 'lines'} {named}{more}"


def _only_match(text: str, wanted: str) -> int:
    """Where the only match starts. The error for any other count says how to get to one."""
    if not wanted:
        raise ValueError("old_text must not be empty. Give the text to replace")
    starts = _match_starts(text, wanted)
    if not starts:
        raise ValueError(
            "old_text must match exactly once, but matched 0 times. "
            "Read the file again and copy the text exactly"
        )
    if len(starts) > 1:
        raise ValueError(
            f"old_text must match exactly once, but matched {len(starts)} times, "
            f"on {_lines_text(text, starts)}. "
            "Add more of the surrounding text, so it matches only the place to change"
        )
    return starts[0]


def replace_once(content: str, old_text: str, new_text: str) -> str:
    """Replace the only match of old_text, and leave the rest of the content as it is.

    Matches on LF. The new lines get the content's main line ending.
    """
    lf_content, lf_old = to_lf(content), to_lf(old_text)
    lf_start = _only_match(lf_content, lf_old)
    start = _index_in_original(content, lf_start)
    end = _index_in_original(content, lf_start + len(lf_old))
    replacement = to_lf(new_text).replace("\n", main_line_ending(content))
    return content[:start] + replacement + content[end:]


def _content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def path_state(target: Path) -> str:
    """What is at the path: the hash of a file's bytes, ABSENT or FOLDER."""
    if target.is_dir():
        return FOLDER
    try:
        return _content_hash(target.read_bytes())
    except FileNotFoundError, NotADirectoryError:
        return ABSENT


@dataclass(frozen=True)
class PreparedChange:
    """The new content, and the state of the path it was computed from."""

    content: str
    original_state: str
    action: Literal["edited", "created", "replaced"]


@contextmanager
def _bad_path_as_value_error(path: str) -> Iterator[None]:
    """Turn the errors for a path no file can have into one the model can act on."""
    try:
        yield
    except OSError as error:
        if error.errno not in BAD_PATH_ERRORS:
            raise
        raise ValueError(
            f"cannot write a file at '{path}': {error.strerror}. Use another path"
        ) from error


def prepare_edit(root: Path, path: str, old_text: str, new_text: str) -> PreparedChange:
    """Compute an edit without writing anything."""
    # One read, so the state always belongs to the content that was edited.
    data = existing_file(root, path).read_bytes()
    content = replace_once(data.decode("utf-8"), old_text, new_text)
    return PreparedChange(content, _content_hash(data), "edited")


def _check_can_create(path: str, target: Path) -> None:
    """Refuse a path below a file, where no folder can be made."""
    nearest = next(parent for parent in target.parents if parent.exists())
    if not nearest.is_dir():
        raise ValueError(
            f"cannot create '{path}', because '{nearest.name}' is a file and not a folder. "
            "Use another path"
        )


def _prepare_overwrite(path: str, content: str, data: bytes) -> PreparedChange:
    """Keep CRLF only if every line of the old file had it."""
    try:
        old_content = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(
            f"'{path}' is not UTF-8 text, so the write tool may not replace it. Continue without it"
        ) from error
    is_crlf = set(LINE_ENDING.findall(old_content)) == {"\r\n"}
    new_content = to_lf(content).replace("\n", "\r\n") if is_crlf else to_lf(content)
    return PreparedChange(new_content, _content_hash(data), "replaced")


def prepare_write(
    root: Path, path: str, content: str, *, may_overwrite: bool = False
) -> PreparedChange:
    """Decide whether the write creates or replaces the file, without writing anything."""
    target = openable_path(root, path)
    if target.is_dir() or path.endswith(("/", "\\")):
        raise ValueError(f"'{path}' is a folder. Give the path of a file")
    if sys.platform == "win32" and ":" in target.name:
        # Windows would write a hidden stream of the file before the colon.
        raise ValueError(f"the file name in '{path}' may not contain a colon. Use another name")
    with _bad_path_as_value_error(path):
        # One read, so the state always belongs to the content that was checked.
        try:
            data = target.read_bytes()
        except FileNotFoundError, NotADirectoryError:
            data = None
    if data is None:
        _check_can_create(path, target)
        if may_overwrite:
            raise ValueError(f"no file '{path}' to overwrite. Leave out overwrite to create it")
        return PreparedChange(to_lf(content), ABSENT, "created")
    if not may_overwrite:
        raise ValueError(
            f"'{path}' already exists. Use the edit tool to change part of it. "
            "To replace all of it, read the whole file and then set overwrite to true"
        )
    if not os.access(target, os.W_OK):
        raise ValueError(f"'{path}' is read-only. Leave it as it is and tell the user")
    return _prepare_overwrite(path, content, data)


def write_file(root: Path, path: str, content: str, original_state: str) -> None:
    """Write the content only if the path is still in its original state.

    Creates missing parent folders. Safe to repeat: when the file already has the content, an
    earlier try worked.
    """
    target = openable_path(root, path)
    new_bytes = content.encode("utf-8")
    state = path_state(target)
    if state == _content_hash(new_bytes):
        return
    if state != original_state:
        raise ValueError(
            f"'{path}' was created, changed or deleted after this call was prepared, "
            "so it was left as it is. Read the file again before you change it"
        )
    temp = target.with_name(target.name + ".tmp")
    with _bad_path_as_value_error(path):
        target.parent.mkdir(parents=True, exist_ok=True)
        # A leftover or planted temp file may be a link, and writing through it would change its
        # target.
        temp.unlink(missing_ok=True)
        with temp.open("xb") as file:
            file.write(new_bytes)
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
