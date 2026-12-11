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
