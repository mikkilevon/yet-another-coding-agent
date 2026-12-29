import sys

import pytest

from harness.project_instructions import BadProjectInstructionsError, read_project_instructions


def _error(root) -> str:
    with pytest.raises(BadProjectInstructionsError) as caught:
        read_project_instructions(root)
    message = str(caught.value)
    assert message.startswith("AGENTS.md cannot be used: ")
    assert message.endswith("Then start the run again.")
    return message


@pytest.mark.parametrize("content", ["", " \n\t\n", "\ufeff"])
def test_a_blank_file_gives_no_project_instructions(tmp_path, content):
    (tmp_path / "AGENTS.md").write_text(content, encoding="utf-8")

    assert read_project_instructions(tmp_path) == ""


def test_a_workspace_without_agents_md_has_no_project_instructions(tmp_path):
    assert read_project_instructions(tmp_path) == ""


@pytest.mark.parametrize("length", [1, 8001, 50_000])
def test_the_whole_file_is_read_whatever_its_length(tmp_path, length):
    text = "x" * (length - 1) + "\u00e4"
    (tmp_path / "AGENTS.md").write_text(text, encoding="utf-8")

    assert read_project_instructions(tmp_path) == text


def test_line_endings_and_a_byte_order_mark_are_normalised(tmp_path):
    (tmp_path / "AGENTS.md").write_bytes(b"\xef\xbb\xbfone\r\ntwo\r\n")

    assert read_project_instructions(tmp_path) == "one\ntwo\n"


def test_a_file_that_is_not_utf_8_is_refused_without_quoting_it(tmp_path):
    (tmp_path / "AGENTS.md").write_bytes(b"caf\xe9 private")

    message = _error(tmp_path)

    assert "not UTF-8 text" in message
    assert "private" not in message


def test_a_folder_named_agents_md_is_refused(tmp_path):
    (tmp_path / "AGENTS.md").mkdir()

    assert "not a file" in _error(tmp_path)


def test_a_file_that_may_not_be_read_is_refused(tmp_path, monkeypatch):
    path = tmp_path / "AGENTS.md"
    path.write_text("rules", encoding="utf-8")

    def refuse(self):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(type(path), "read_bytes", refuse)

    assert "it cannot be read (Permission denied)" in _error(tmp_path)


def test_a_symlink_to_a_file_in_the_workspace_is_followed(tmp_path, make_symlink):
    (tmp_path / "docs.md").write_text("rules", encoding="utf-8")
    make_symlink(tmp_path / "AGENTS.md", tmp_path / "docs.md")

    assert read_project_instructions(tmp_path) == "rules"


def test_a_symlink_that_leads_outside_the_workspace_is_refused(tmp_path, make_symlink):
    root = tmp_path / "workspace"
    root.mkdir()
    (tmp_path / "secret.txt").write_text("private", encoding="utf-8")
    make_symlink(root / "AGENTS.md", tmp_path / "secret.txt")

    message = _error(root)

    assert "outside the workspace" in message
    assert "private" not in message


@pytest.mark.skipif(sys.platform != "win32", reason="junctions exist only on Windows")
def test_a_junction_that_leads_outside_the_workspace_is_refused(tmp_path):
    """A junction needs no privilege, so this runs where Windows refuses symlinks."""
    import _winapi

    root, outside = tmp_path / "workspace", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    _winapi.CreateJunction(str(outside), str(root / "AGENTS.md"))

    assert "outside the workspace" in _error(root)


def test_a_symlink_to_a_blocked_file_is_refused(tmp_path, make_symlink):
    (tmp_path / ".env").write_text("SECRET=1", encoding="utf-8")
    make_symlink(tmp_path / "AGENTS.md", tmp_path / ".env")

    message = _error(tmp_path)

    assert "off limits" in message
    assert "SECRET" not in message


def test_a_symlink_to_nothing_is_refused_and_not_ignored(tmp_path, make_symlink):
    make_symlink(tmp_path / "AGENTS.md", tmp_path / "gone.md")

    assert "cannot be read" in _error(tmp_path)
