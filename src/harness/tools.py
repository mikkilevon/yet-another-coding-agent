"""File tools as plain functions: no Temporal, no model, easy to test."""

import os
from pathlib import Path

MAX_CHARS = 4000


def safe_path(root: Path, path: str) -> Path:
    root = root.resolve()
    target = (root / path).resolve()
    if not target.is_relative_to(root):
        raise ValueError(f"'{path}' is outside the workspace")
    return target


def list_files(root: Path) -> str:
    names = sorted(
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    )
    return "\n".join(names) or "(no files)"


def existing_file(root: Path, path: str) -> Path:
    target = safe_path(root, path)
    if not target.is_file():
        raise ValueError(f"no file '{path}'. Available files:\n{list_files(root)}")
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
    os.replace(temp, target)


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
