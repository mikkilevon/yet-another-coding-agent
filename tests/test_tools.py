import pytest

import tools


def test_safe_path_returns_file_inside_root(tmp_path):
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")

    assert tools.safe_path(tmp_path, "a.txt") == (tmp_path / "a.txt").resolve()


def test_safe_path_rejects_parent_escape(tmp_path):
    with pytest.raises(ValueError, match="outside the workspace"):
        tools.safe_path(tmp_path, "../secret.txt")


def test_safe_path_rejects_absolute_path_outside_root(tmp_path, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside") / "secret.txt"

    with pytest.raises(ValueError, match="outside the workspace"):
        tools.safe_path(tmp_path, str(outside))


def test_list_files_returns_sorted_relative_posix_paths(tmp_path):
    (tmp_path / "b.py").write_text("", encoding="utf-8")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "a.py").write_text("", encoding="utf-8")

    assert tools.list_files(tmp_path) == "b.py\npkg/a.py"


def test_list_files_skips_pycache(tmp_path):
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "m.pyc").write_bytes(b"")
    (tmp_path / "m.py").write_text("", encoding="utf-8")

    assert tools.list_files(tmp_path) == "m.py"


def test_list_files_reports_empty_folder(tmp_path):
    assert tools.list_files(tmp_path) == "(no files)"


def test_existing_file_lists_available_files_when_missing(tmp_path):
    (tmp_path / "real.txt").write_text("x", encoding="utf-8")

    with pytest.raises(ValueError, match="no file 'missing.txt'. Available files:\nreal.txt"):
        tools.existing_file(tmp_path, "missing.txt")


def test_read_file_returns_content(tmp_path):
    (tmp_path / "a.txt").write_text("hello", encoding="utf-8")

    assert tools.read_file(tmp_path, "a.txt") == "hello"


def test_read_file_keeps_text_of_exactly_max_chars(tmp_path):
    (tmp_path / "a.txt").write_text("x" * tools.MAX_CHARS, encoding="utf-8")

    assert tools.read_file(tmp_path, "a.txt") == "x" * tools.MAX_CHARS


def test_read_file_truncates_longer_text(tmp_path):
    (tmp_path / "a.txt").write_text("x" * (tools.MAX_CHARS + 1), encoding="utf-8")

    assert tools.read_file(tmp_path, "a.txt") == "x" * tools.MAX_CHARS + "\n[truncated]"


def test_read_file_rejects_missing_file(tmp_path):
    with pytest.raises(ValueError, match="no file"):
        tools.read_file(tmp_path, "missing.txt")


def test_prepare_edit_returns_new_content_without_writing(tmp_path):
    (tmp_path / "a.txt").write_text("one two three", encoding="utf-8")

    result = tools.prepare_edit(tmp_path, "a.txt", "two", "2")

    assert result == "one 2 three"
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "one two three"


def test_prepare_edit_rejects_zero_matches(tmp_path):
    (tmp_path / "a.txt").write_text("one", encoding="utf-8")

    with pytest.raises(ValueError, match="matched 0 times"):
        tools.prepare_edit(tmp_path, "a.txt", "two", "2")


def test_prepare_edit_rejects_two_matches(tmp_path):
    (tmp_path / "a.txt").write_text("x x", encoding="utf-8")

    with pytest.raises(ValueError, match="matched 2 times"):
        tools.prepare_edit(tmp_path, "a.txt", "x", "y")


def test_prepare_edit_rejects_empty_old_text(tmp_path):
    (tmp_path / "a.txt").write_text("abc", encoding="utf-8")

    with pytest.raises(ValueError, match="matched 0 times"):
        tools.prepare_edit(tmp_path, "a.txt", "", "y")


def test_prepare_edit_rejects_missing_file(tmp_path):
    with pytest.raises(ValueError, match="no file"):
        tools.prepare_edit(tmp_path, "missing.txt", "a", "b")


def test_write_file_creates_file_and_leaves_no_temp_file(tmp_path):
    tools.write_file(tmp_path, "new.txt", "content")

    assert (tmp_path / "new.txt").read_text(encoding="utf-8") == "content"
    assert not (tmp_path / "new.txt.tmp").exists()


def test_write_file_replaces_existing_content(tmp_path):
    (tmp_path / "a.txt").write_text("old", encoding="utf-8")

    tools.write_file(tmp_path, "a.txt", "new")

    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "new"


def test_write_file_is_safe_to_repeat(tmp_path):
    tools.write_file(tmp_path, "a.txt", "same")
    tools.write_file(tmp_path, "a.txt", "same")

    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "same"


def test_write_file_rejects_path_outside_workspace(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()

    with pytest.raises(ValueError, match="outside the workspace"):
        tools.write_file(root, "../escaped.txt", "bad")

    assert not (tmp_path / "escaped.txt").exists()


def test_write_file_keeps_newlines_as_given(tmp_path):
    tools.write_file(tmp_path, "a.txt", "one\ntwo\n")

    assert (tmp_path / "a.txt").read_bytes() == b"one\ntwo\n"
