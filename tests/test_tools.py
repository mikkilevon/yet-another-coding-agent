import re
import sys

import pytest

from harness import tools


def _edit(root, path, old_text, new_text):
    """Prepare an edit and write it."""
    edit = tools.prepare_edit(root, path, old_text, new_text)
    tools.write_file(root, path, edit.content, edit.original_state)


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


@pytest.mark.parametrize("extra", [0, 1])
def test_format_listing_cuts_only_when_the_limit_is_passed(extra):
    entries = ["a" * 50, "b" * (49 + extra)]

    listing = tools.format_listing(entries, limit=100)

    expected = [entries[0], "[1 more entries not shown]"] if extra else entries
    assert listing == "\n".join(expected)


def test_format_listing_counts_what_it_leaves_out_of_a_huge_folder():
    lines = tools.format_listing([f"image-{number:05}.txt" for number in range(20_000)]).split("\n")

    assert len("\n".join(lines)) <= tools.MAX_CHARS
    assert lines[-1] == f"[{20_000 - len(lines[:-1])} more entries not shown]"


def test_list_folder_reads_the_disk_without_git_files(tmp_path):
    (tmp_path / "src" / "deep").mkdir(parents=True)
    (tmp_path / "src" / "b.py").write_text("", encoding="utf-8")

    assert tools.list_folder(tmp_path, "src", []) == "src/deep/\nsrc/b.py"


def test_list_folder_shows_only_the_files_git_shows(tmp_path):
    (tmp_path / "a.py").write_text("", encoding="utf-8")
    (tmp_path / "debug.log").write_text("", encoding="utf-8")

    assert tools.list_folder(tmp_path, "", ["a.py", "deleted.py"]) == "a.py"


def test_list_folder_reports_an_empty_folder(tmp_path):
    assert tools.list_folder(tmp_path, "", []) == "(empty folder)"


def test_existing_folder_rejects_a_file(tmp_path):
    (tmp_path / "a.py").write_text("", encoding="utf-8")

    with pytest.raises(ValueError, match="is a file"):
        tools.existing_folder(tmp_path, "a.py")


def test_existing_folder_rejects_a_missing_folder(tmp_path):
    with pytest.raises(tools.MissingPathError, match="no folder 'nope'"):
        tools.existing_folder(tmp_path, "nope")


def test_existing_folder_rejects_a_path_outside_the_workspace(tmp_path):
    with pytest.raises(ValueError, match="outside the workspace"):
        tools.existing_folder(tmp_path, "..")


def test_missing_path_text_suggests_a_file_that_exists(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "cart.py").write_text("", encoding="utf-8")
    error = tools.MissingPathError("cart.py", "file")

    text = tools.missing_path_text(tmp_path, error, ["old/cart.py", "src/cart.py"])

    assert text == "no file 'cart.py'. Close matches:\nsrc/cart.py"


def test_missing_path_text_is_the_error_when_nothing_is_close(tmp_path):
    error = tools.MissingPathError("cart.py", "file")

    assert tools.missing_path_text(tmp_path, error, []) == str(error)


def test_close_matches_ignores_unrelated_names():
    assert tools.close_matches("src/cart.py", ["src/invoice.py", "README.md"], bool) == []


def test_read_file_returns_content(tmp_path):
    (tmp_path / "a.txt").write_text("hello", encoding="utf-8")

    assert tools.read_file(tmp_path, "a.txt") == "hello"


def test_read_file_keeps_text_of_exactly_max_chars(tmp_path):
    (tmp_path / "a.txt").write_text("x" * tools.MAX_CHARS, encoding="utf-8")

    assert tools.read_file(tmp_path, "a.txt") == "x" * tools.MAX_CHARS


NUMBERED_LINES = [f"{number:03} {'x' * 95}" for number in range(1, 101)]


@pytest.mark.parametrize(
    ("offset", "limit", "header", "shown"),
    [
        (1, None, "[lines 1-40 of 100, next offset 41]", NUMBERED_LINES[:40]),
        (41, None, "[lines 41-80 of 100, next offset 81]", NUMBERED_LINES[40:80]),
        (81, None, "[lines 81-100 of 100]", NUMBERED_LINES[80:]),
        (5, 2, "[lines 5-6 of 100, next offset 7]", NUMBERED_LINES[4:6]),
        (99, 50, "[lines 99-100 of 100]", NUMBERED_LINES[98:]),
        # The cap holds for a larger limit too.
        (1, 90, "[lines 1-40 of 100, next offset 41]", NUMBERED_LINES[:40]),
    ],
)
def test_read_file_shows_part_of_a_long_file(tmp_path, offset, limit, header, shown):
    (tmp_path / "a.txt").write_text("\n".join(NUMBERED_LINES) + "\n", encoding="utf-8")

    assert tools.read_file(tmp_path, "a.txt", offset, limit) == "\n".join([header, *shown])


def test_read_file_has_no_header_when_the_limit_covers_the_whole_file(tmp_path):
    (tmp_path / "a.txt").write_text("one\ntwo\n", encoding="utf-8")

    assert tools.read_file(tmp_path, "a.txt", 1, 2) == "one\ntwo\n"


def test_read_file_returns_nothing_for_an_empty_file(tmp_path):
    (tmp_path / "a.txt").write_text("", encoding="utf-8")

    assert tools.read_file(tmp_path, "a.txt") == ""


@pytest.mark.parametrize(
    ("content", "offset", "found"),
    [
        ("one\ntwo\n", 3, "offset 3 is past the end of 'a.txt', which has 2 lines"),
        ("one", 2, "offset 2 is past the end of 'a.txt', which has 1 line"),
        ("", 2, "offset 2 is past the end of 'a.txt', which has 0 lines"),
    ],
)
def test_read_file_rejects_an_offset_past_the_end(tmp_path, content, offset, found):
    (tmp_path / "a.txt").write_text(content, encoding="utf-8")

    with pytest.raises(ValueError, match=f"^{found}$"):
        tools.read_file(tmp_path, "a.txt", offset)


def test_read_file_cuts_a_line_over_the_cap_and_says_so(tmp_path):
    content = "one\n" + "x" * 4001 + "\nthree\n"
    (tmp_path / "a.txt").write_text(content, encoding="utf-8")

    assert tools.read_file(tmp_path, "a.txt") == "[lines 1-1 of 3, next offset 2]\none"
    assert tools.read_file(tmp_path, "a.txt", 2) == (
        "[lines 2-2 of 3, line 2 cut to 4000 of its 4001 characters, next offset 3]\n" + "x" * 4000
    )
    assert tools.read_file(tmp_path, "a.txt", 3) == "[lines 3-3 of 3]\nthree"


def test_read_file_cuts_a_file_of_one_line_over_the_cap(tmp_path):
    (tmp_path / "a.txt").write_text("x" * 9000, encoding="utf-8")

    assert tools.read_file(tmp_path, "a.txt") == (
        "[lines 1-1 of 1, line 1 cut to 4000 of its 9000 characters]\n" + "x" * 4000
    )


def _read_by_next_offset(root, path):
    """The lines of every page, read the way the header says."""
    lines = []
    offset = 1
    while True:
        header, *shown = tools.read_file(root, path, offset).split("\n")
        lines += shown
        found = re.search(r"next offset (\d+)\]$", header)
        if found is None:
            return lines
        offset = int(found[1])


@pytest.mark.parametrize("line_ending", ["\n", "\r\n", "\r"])
def test_following_each_next_offset_returns_every_line_once(tmp_path, line_ending):
    # Some lines are blank, one fills a page and some have characters only splitlines() splits on.
    lines = [f"{number}\f\x85\u2028" + "x" * (number % 7 * 40) for number in range(200)]
    lines[50:50] = ["", "", "y" * 4000, "", "z" * 3999, ""]
    (tmp_path / "a.txt").write_bytes((line_ending.join(lines) + line_ending).encode("utf-8"))

    assert _read_by_next_offset(tmp_path, "a.txt") == lines


def test_read_file_counts_lines_as_the_edit_errors_do(tmp_path):
    (tmp_path / "a.txt").write_bytes("a\fb\u2028c\r\nwanted\rd\nwanted\n".encode())

    with pytest.raises(ValueError, match="on lines 2, 4"):
        tools.prepare_edit(tmp_path, "a.txt", "wanted", "x")

    assert tools.read_file(tmp_path, "a.txt", 2, 1) == "[lines 2-2 of 4, next offset 3]\nwanted"
    assert tools.read_file(tmp_path, "a.txt", 4, 1) == "[lines 4-4 of 4]\nwanted"


def test_read_file_names_a_file_that_is_not_utf8(tmp_path):
    (tmp_path / "a.bin").write_bytes(b"\xff\xfe\x00")

    with pytest.raises(ValueError, match=r"^'a\.bin' is not UTF-8 text"):
        tools.read_file(tmp_path, "a.bin")


def test_read_file_rejects_missing_file(tmp_path):
    with pytest.raises(ValueError, match="no file"):
        tools.read_file(tmp_path, "missing.txt")


def test_prepare_edit_returns_new_content_without_writing(tmp_path):
    (tmp_path / "a.txt").write_text("one two three", encoding="utf-8")

    result = tools.prepare_edit(tmp_path, "a.txt", "two", "2")

    assert result.content == "one 2 three"
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "one two three"


def test_prepare_edit_rejects_zero_matches(tmp_path):
    (tmp_path / "a.txt").write_text("one", encoding="utf-8")

    with pytest.raises(ValueError, match=r"matched 0 times\. Read the file again"):
        tools.prepare_edit(tmp_path, "a.txt", "two", "2")


@pytest.mark.parametrize(
    ("content", "old_text", "found"),
    [
        (b"x\na\nx\n", "x", "matched 2 times, on lines 1, 3. Add more of the surrounding text"),
        (b"a\nx x\n", "x", "matched 2 times, on line 2."),
        # Lines are counted as the read tool shows them, where CRLF and a lone CR end a line too.
        (b"a\r\nx\rb\nx\r\nx", "x", "matched 3 times, on lines 2, 4, 5."),
        (b"one\r\ntwo\r\none\r\ntwo\r\n", "one\ntwo", "matched 2 times, on lines 1, 3."),
        # Overlapping matches are different places to edit.
        (b"a\na\na\n", "a\na\n", "matched 2 times, on lines 1, 2."),
        (b"x\n" * 10, "x", "matched 10 times, on lines 1, 2, 3, 4, 5, 6, 7, 8, 9, 10."),
        (b"x\n" * 5000, "x", "on lines 1, 2, 3, 4, 5, 6, 7, 8, 9, 10 and 4990 more."),
    ],
)
def test_prepare_edit_names_the_lines_of_several_matches(tmp_path, content, old_text, found):
    (tmp_path / "a.txt").write_bytes(content)

    with pytest.raises(ValueError, match="old_text must match exactly once") as caught:
        tools.prepare_edit(tmp_path, "a.txt", old_text, "y")

    assert found in str(caught.value)


def test_prepare_edit_rejects_empty_old_text(tmp_path):
    (tmp_path / "a.txt").write_text("abc", encoding="utf-8")

    with pytest.raises(ValueError, match="old_text must not be empty"):
        tools.prepare_edit(tmp_path, "a.txt", "", "y")


def test_prepare_edit_rejects_missing_file(tmp_path):
    with pytest.raises(ValueError, match="no file"):
        tools.prepare_edit(tmp_path, "missing.txt", "a", "b")


# The SHA-256 of b"old".
OLD_STATE = "cba06b5736faf67e54b07b561eae94395e774c517a7d910a54369e1263ccfbd4"


def test_write_file_creates_file_and_leaves_no_temp_file(tmp_path):
    tools.write_file(tmp_path, "new.txt", "content", tools.ABSENT)

    assert (tmp_path / "new.txt").read_text(encoding="utf-8") == "content"
    assert not (tmp_path / "new.txt.tmp").exists()


def test_write_file_replaces_existing_content(tmp_path):
    (tmp_path / "a.txt").write_text("old", encoding="utf-8")

    tools.write_file(tmp_path, "a.txt", "new", OLD_STATE)

    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "new"


def test_write_file_is_safe_to_repeat(tmp_path):
    (tmp_path / "a.txt").write_text("old", encoding="utf-8")

    tools.write_file(tmp_path, "a.txt", "new", OLD_STATE)
    tools.write_file(tmp_path, "a.txt", "new", OLD_STATE)

    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "new"


def test_write_file_keeps_a_change_made_after_the_edit_was_prepared(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"one\ntwo\n")
    edit = tools.prepare_edit(tmp_path, "a.txt", "two", "2")
    # Only the line endings differ, which a comparison of the text would miss.
    (tmp_path / "a.txt").write_bytes(b"one\r\ntwo\r\n")

    with pytest.raises(
        ValueError, match=r"'a\.txt' was created, changed or deleted .* Read the file again"
    ):
        tools.write_file(tmp_path, "a.txt", edit.content, edit.original_state)

    assert (tmp_path / "a.txt").read_bytes() == b"one\r\ntwo\r\n"
    assert not (tmp_path / "a.txt.tmp").exists()


def test_write_file_does_not_bring_back_a_deleted_file(tmp_path):
    with pytest.raises(ValueError, match="was created, changed or deleted"):
        tools.write_file(tmp_path, "a.txt", "new", OLD_STATE)

    assert list(tmp_path.iterdir()) == []


def test_write_file_refuses_a_folder_that_took_the_place_of_the_file(tmp_path):
    (tmp_path / "a.txt").mkdir()

    with pytest.raises(ValueError, match="was created, changed or deleted"):
        tools.write_file(tmp_path, "a.txt", "new", OLD_STATE)

    assert (tmp_path / "a.txt").is_dir()


def test_write_file_does_not_replace_a_file_that_should_be_absent(tmp_path):
    (tmp_path / "a.txt").write_text("old", encoding="utf-8")

    with pytest.raises(ValueError, match="was created, changed or deleted"):
        tools.write_file(tmp_path, "a.txt", "new", tools.ABSENT)

    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "old"


def test_write_file_rejects_path_outside_workspace(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()

    with pytest.raises(ValueError, match="outside the workspace"):
        tools.write_file(root, "../escaped.txt", "bad", tools.ABSENT)

    assert not (tmp_path / "escaped.txt").exists()


def test_write_file_keeps_newlines_as_given(tmp_path):
    tools.write_file(tmp_path, "a.txt", "one\ntwo\n", tools.ABSENT)

    assert (tmp_path / "a.txt").read_bytes() == b"one\ntwo\n"


def test_shell_argv_runs_windows_commands_in_powershell_with_utf8_output():
    argv = tools.shell_argv("Get-ChildItem", "win32")

    assert argv[:4] == ["powershell", "-NoProfile", "-NonInteractive", "-Command"]
    assert argv[4].startswith("[Console]::OutputEncoding = [Text.Encoding]::UTF8;")
    assert argv[4].endswith("Get-ChildItem")


def test_shell_argv_runs_other_platforms_in_sh():
    assert tools.shell_argv("pytest -q", "linux") == ["/bin/sh", "-c", "pytest -q"]


def test_trim_output_keeps_short_text_unchanged():
    assert tools.trim_output("short") == "short"


def test_trim_output_keeps_head_and_tail_and_says_how_much_was_cut():
    text = "h" * 1000 + "m" * 2000 + "t" * 3000 + "end"

    trimmed = tools.trim_output(text)

    assert trimmed.startswith("h" * 1000 + "\n[... ")
    assert trimmed.endswith("\n" + "t" * 2997 + "end")
    assert "[... 2003 chars cut ...]" in trimmed
    assert len(text) - 1000 - 3000 == 2003


def test_format_command_result_starts_with_exit_code_then_output():
    assert tools.format_command_result(0, "hello\r\n", timed_out=False) == "exit code: 0\nhello"


def test_format_command_result_reports_non_zero_exit_with_no_output():
    assert tools.format_command_result(3, "", timed_out=False) == "exit code: 3"


def test_format_command_result_reports_timeout_with_partial_output():
    result = tools.format_command_result(None, "partial", timed_out=True)

    assert result == "TIMED OUT after 120s\npartial"


@pytest.mark.parametrize(
    ("before", "after"),
    [
        # Most lines end in CRLF, and an LF line stays LF.
        (b"a\nb\r\ntwo\r\nc\nd\r\n", b"a\nb\r\n2\r\n2.5\r\nc\nd\r\n"),
        # Most lines end in LF, and a CRLF line stays CRLF.
        (b"a\r\nb\ntwo\nc\r\nd\n", b"a\r\nb\n2\n2.5\nc\r\nd\n"),
        # The line ending after the match is outside it.
        (b"a\ntwo\r\nc\nd\n", b"a\n2\n2.5\r\nc\nd\n"),
    ],
)
def test_prepare_edit_leaves_other_lines_of_a_mixed_file_alone(tmp_path, before, after):
    (tmp_path / "a.txt").write_bytes(before)

    _edit(tmp_path, "a.txt", "two", "2\n2.5")

    assert (tmp_path / "a.txt").read_bytes() == after


@pytest.mark.parametrize(
    ("before", "old_text", "new_text", "after"),
    [
        # A match over two lines of a CRLF file.
        (b"one\r\ntwo\r\nthree\r\n", "one\ntwo", "1\n1.5\n2", b"1\r\n1.5\r\n2\r\nthree\r\n"),
        # LF file, and CRLF from the model counts as LF.
        (b"one\ntwo\n", "one\r\ntwo", "1\r\n2", b"1\n2\n"),
        # No final newline.
        (b"one\r\ntwo", "two", "2\n3", b"one\r\n2\r\n3"),
        (b"one\ntwo", "two", "2\n3", b"one\n2\n3"),
        # A match that starts and ends with a line ending.
        (b"one\r\ntwo\r\nthree\r\n", "\ntwo\n", "\n", b"one\r\nthree\r\n"),
        # A lone CR, which read_file shows as LF.
        (b"one\rtwo\rthree\r", "one\ntwo", "1\n2", b"1\r2\rthree\r"),
        # No line ending to copy.
        (b"one", "one", "1\n2", b"1\n2"),
    ],
)
def test_prepare_edit_keeps_line_endings(tmp_path, before, old_text, new_text, after):
    (tmp_path / "a.txt").write_bytes(before)

    _edit(tmp_path, "a.txt", old_text, new_text)

    assert (tmp_path / "a.txt").read_bytes() == after


def test_prepare_edit_rejects_zero_matches_in_a_crlf_file(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"one\r\nthree\r\n")

    with pytest.raises(ValueError, match="matched 0 times"):
        tools.prepare_edit(tmp_path, "a.txt", "one\ntwo", "x")


def test_read_file_shows_crlf_as_lf(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"one\r\ntwo\r\n")

    assert tools.read_file(tmp_path, "a.txt") == "one\ntwo\n"


BLOCKED_PATHS = [
    ".git/config",
    ".git/hooks/pre-commit",
    ".env",
    ".env.local",
    ".envrc",
    "server.pem",
    "server.key",
    "server.p12",
    "server.pfx",
    "id_rsa",
    "id_dsa",
    "id_ecdsa",
    "id_ecdsa_sk",
    "id_ed25519",
    "id_ed25519_sk",
]
# Other names that Windows opens the same file for.
WINDOWS_SPELLINGS = [
    ".env.",
    ".env ",
    ".env. .",
    ".env::$DATA",
    "server.key.",
    ".git./config",
    ".git::$INDEX_ALLOCATION/config",
]


def _assert_refused_and_unchanged(root, path, target):
    """No file tool opens the path, and target still holds "SECRET=1"."""
    for call in (
        lambda: tools.read_file(root, path),
        lambda: tools.prepare_edit(root, path, "SECRET=1", "x"),
        lambda: tools.prepare_write(root, path, "x"),
        lambda: tools.prepare_write(root, path, "x", may_overwrite=True),
        lambda: tools.write_file(root, path, "x", tools.ABSENT),
    ):
        with pytest.raises(ValueError, match="file tools may not open") as caught:
            call()
        assert f"'{path}'" in str(caught.value)
    assert target.read_text(encoding="utf-8") == "SECRET=1"


def _secret_file(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("SECRET=1", encoding="utf-8")
    return path


def _symlink(link, target):
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except OSError as error:
        if getattr(error, "winerror", None) == 1314:
            pytest.skip("Windows refuses symlinks without the privilege or Developer Mode")
        raise


@pytest.mark.parametrize("folder", ["", "deep/er/"])
@pytest.mark.parametrize("path", BLOCKED_PATHS)
def test_file_tools_refuse_a_blocked_path_in_any_folder_and_case(tmp_path, folder, path):
    for spelling in (folder + path, folder + path.upper()):
        _assert_refused_and_unchanged(tmp_path, spelling, _secret_file(tmp_path / spelling))


@pytest.mark.parametrize("path", WINDOWS_SPELLINGS)
def test_file_tools_refuse_other_windows_spellings(tmp_path, path):
    target = _secret_file(tmp_path / path.replace("::$INDEX_ALLOCATION", ""))

    _assert_refused_and_unchanged(tmp_path, path, target)


@pytest.mark.parametrize("path", [".env", ".env.::$DATA", *WINDOWS_SPELLINGS])
def test_write_file_does_not_create_a_blocked_file(tmp_path, path):
    with pytest.raises(ValueError, match="file tools may not open"):
        tools.write_file(tmp_path, path, "x", tools.ABSENT)

    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("path", BLOCKED_PATHS)
def test_file_tools_refuse_a_symlink_to_a_blocked_file(tmp_path, path):
    target = _secret_file(tmp_path / "deep" / path)
    _symlink(tmp_path / "notes.txt", target)

    _assert_refused_and_unchanged(tmp_path, "notes.txt", target)


def test_file_tools_refuse_a_blocked_name_that_links_to_an_ordinary_file(tmp_path):
    target = _secret_file(tmp_path / "notes.txt")
    _symlink(tmp_path / ".env", target)

    _assert_refused_and_unchanged(tmp_path, ".env", target)


@pytest.mark.skipif(sys.platform != "win32", reason="junctions exist only on Windows")
@pytest.mark.parametrize(("link", "folder"), [("notes", ".git"), (".git", "notes")])
def test_file_tools_refuse_a_junction_to_or_from_a_blocked_name(tmp_path, link, folder):
    """A junction needs no privilege, so this runs where Windows refuses symlinks."""
    import _winapi

    target = _secret_file(tmp_path / folder / "config")
    _winapi.CreateJunction(str(tmp_path / folder), str(tmp_path / link))

    _assert_refused_and_unchanged(tmp_path, f"{link}/config", target)


def test_write_file_does_not_write_through_a_link_at_its_temp_path(tmp_path):
    secret = _secret_file(tmp_path / ".env")
    (tmp_path / "a.txt.tmp").hardlink_to(secret)

    tools.write_file(tmp_path, "a.txt", "new", tools.ABSENT)

    assert secret.read_text(encoding="utf-8") == "SECRET=1"
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "new"


def test_file_tools_refuse_a_blocked_absolute_path(tmp_path):
    target = _secret_file(tmp_path / ".env")

    _assert_refused_and_unchanged(tmp_path, str(target), target)


@pytest.mark.parametrize(
    "path",
    [
        ".env.example",
        ".ENV.EXAMPLE",
        ".gitignore",
        ".github/ci.yml",
        "id_utils.py",
        "id_rsa.pub",
        "env.py",
        "keys.py",
    ],
)
def test_file_tools_open_names_that_only_look_blocked(tmp_path, path):
    target = tmp_path / path
    target.parent.mkdir(exist_ok=True)
    target.write_text("old", encoding="utf-8")

    assert tools.read_file(tmp_path, path) == "old"
    _edit(tmp_path, path, "old", "new")

    assert target.read_text(encoding="utf-8") == "new"


def test_file_tools_work_in_a_workspace_below_a_blocked_name(tmp_path):
    root = tmp_path / ".git" / "worktree"
    root.mkdir(parents=True)
    (root / "a.txt").write_text("hello", encoding="utf-8")

    assert tools.read_file(root, "a.txt") == "hello"
    assert tools.read_file(root, str(root / "a.txt")) == "hello"


def _write(root, path, content, *, may_overwrite=False):
    """Prepare a write and apply it twice, as a retry would."""
    change = tools.prepare_write(root, path, content, may_overwrite=may_overwrite)
    for _ in range(2):
        tools.write_file(root, path, change.content, change.original_state)
    return change.action


def test_write_creates_a_missing_file(tmp_path):
    assert _write(tmp_path, "a.txt", "new\n") == "created"

    assert (tmp_path / "a.txt").read_bytes() == b"new\n"


def test_write_without_overwrite_refuses_an_existing_file(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"old")

    with pytest.raises(
        ValueError, match=r"'a\.txt' already exists. Use the edit tool .* overwrite"
    ):
        _write(tmp_path, "a.txt", "new")

    assert (tmp_path / "a.txt").read_bytes() == b"old"


def test_write_with_overwrite_replaces_an_existing_file(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"old")

    assert _write(tmp_path, "a.txt", "new", may_overwrite=True) == "replaced"

    assert (tmp_path / "a.txt").read_bytes() == b"new"


def test_write_with_overwrite_refuses_a_missing_file(tmp_path):
    with pytest.raises(ValueError, match=r"no file 'a\.txt' to overwrite. Leave out overwrite"):
        _write(tmp_path, "a.txt", "new", may_overwrite=True)

    assert list(tmp_path.iterdir()) == []


def test_write_creates_missing_parent_folders_only_when_applied(tmp_path):
    change = tools.prepare_write(tmp_path, "deep/er/a.txt", "new")
    assert list(tmp_path.iterdir()) == []

    tools.write_file(tmp_path, "deep/er/a.txt", change.content, change.original_state)

    assert (tmp_path / "deep" / "er" / "a.txt").read_bytes() == b"new"


@pytest.mark.parametrize("path", ["docs", "docs/", "missing/", "missing\\", "", "."])
@pytest.mark.parametrize("may_overwrite", [False, True])
def test_write_refuses_a_folder(tmp_path, path, may_overwrite):
    (tmp_path / "docs").mkdir()

    with pytest.raises(ValueError, match=re.escape(f"'{path}' is a folder")):
        _write(tmp_path, path, "new", may_overwrite=may_overwrite)


@pytest.mark.parametrize("path", ["notes.txt/a.txt", "notes.txt/deep/a.txt"])
@pytest.mark.parametrize("may_overwrite", [False, True])
def test_write_refuses_a_path_below_a_file(tmp_path, path, may_overwrite):
    (tmp_path / "notes.txt").write_bytes(b"old")

    with pytest.raises(ValueError, match=r"'notes\.txt' is a file and not a folder"):
        _write(tmp_path, path, "new", may_overwrite=may_overwrite)

    assert (tmp_path / "notes.txt").read_bytes() == b"old"


def test_write_file_refuses_a_parent_folder_that_became_a_file(tmp_path):
    change = tools.prepare_write(tmp_path, "docs/a.txt", "new")
    (tmp_path / "docs").write_bytes(b"old")

    with pytest.raises(ValueError, match=r"cannot write a file at 'docs/a\.txt'"):
        tools.write_file(tmp_path, "docs/a.txt", change.content, change.original_state)

    assert (tmp_path / "docs").read_bytes() == b"old"


@pytest.mark.parametrize(
    "path",
    [
        "a" * 300,
        pytest.param(
            "a?.txt",
            marks=pytest.mark.skipif(sys.platform != "win32", reason="? is allowed elsewhere"),
        ),
    ],
)
def test_write_names_a_path_that_no_file_can_have(tmp_path, path):
    """An OSError would make Temporal retry, and then end the run."""
    with pytest.raises(ValueError, match=r"cannot write a file at .* Use another path"):
        _write(tmp_path, path, "new")


@pytest.mark.parametrize("content", ["", "no line ending"])
def test_write_keeps_the_content_as_given(tmp_path, content):
    _write(tmp_path, "new.txt", content)
    (tmp_path / "old.txt").write_bytes(b"old\n")
    _write(tmp_path, "old.txt", content, may_overwrite=True)

    assert (tmp_path / "new.txt").read_bytes() == content.encode()
    assert (tmp_path / "old.txt").read_bytes() == content.encode()


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (b"1\n2\n", b"one\ntwo\n"),
        (b"1\r\n2\r\n", b"one\r\ntwo\r\n"),
        (b"1\r\n2\r\n3\n", b"one\ntwo\n"),
        (b"1\r2\r", b"one\ntwo\n"),
        (b"no line ending", b"one\ntwo\n"),
        (b"", b"one\ntwo\n"),
        (None, b"one\ntwo\n"),
    ],
    ids=["LF", "CRLF", "mixed", "CR", "no line ending", "empty", "new file"],
)
@pytest.mark.parametrize("content", ["one\ntwo\n", "one\r\ntwo\r\n"], ids=["sent LF", "sent CRLF"])
def test_write_keeps_crlf_only_if_the_old_file_used_it_throughout(tmp_path, before, after, content):
    if before is not None:
        (tmp_path / "a.txt").write_bytes(before)

    _write(tmp_path, "a.txt", content, may_overwrite=before is not None)

    assert (tmp_path / "a.txt").read_bytes() == after


def test_write_refuses_to_replace_a_file_that_is_not_utf8(tmp_path):
    (tmp_path / "a.bin").write_bytes(b"\xff\xfe")

    with pytest.raises(ValueError, match=r"'a\.bin' is not UTF-8 text"):
        _write(tmp_path, "a.bin", "new", may_overwrite=True)

    assert (tmp_path / "a.bin").read_bytes() == b"\xff\xfe"


@pytest.mark.parametrize("may_overwrite", [False, True])
def test_write_refuses_a_path_outside_the_workspace(tmp_path, may_overwrite):
    root = tmp_path / "workspace"
    root.mkdir()

    with pytest.raises(ValueError, match="outside the workspace"):
        _write(root, "../new/escaped.txt", "bad", may_overwrite=may_overwrite)

    assert list(tmp_path.iterdir()) == [root]


@pytest.mark.parametrize("path", [".env", ".git/hooks/new/hook", "new/.env.local"])
def test_write_does_not_create_a_blocked_file(tmp_path, path):
    with pytest.raises(ValueError, match="file tools may not open"):
        _write(tmp_path, path, "x")

    assert list(tmp_path.iterdir()) == []


def _folder_link(link, folder):
    """A junction on Windows, because it needs no privilege there. A symlink elsewhere."""
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(folder), str(link))
    else:
        link.symlink_to(folder, target_is_directory=True)


@pytest.mark.parametrize(
    ("folder", "error"), [("outside", "outside the workspace"), ("workspace/.git", "may not open")]
)
@pytest.mark.parametrize("is_linked_after_prepare", [False, True])
def test_write_creates_no_folder_through_a_link(tmp_path, folder, error, is_linked_after_prepare):
    root = tmp_path / "workspace"
    target = tmp_path / folder
    target.mkdir(parents=True)
    root.mkdir(exist_ok=True)

    if is_linked_after_prepare:
        change = tools.prepare_write(root, "link/new/a.txt", "x")
        _folder_link(root / "link", target)
        with pytest.raises(ValueError, match=error):
            tools.write_file(root, "link/new/a.txt", change.content, change.original_state)
    else:
        _folder_link(root / "link", target)
        with pytest.raises(ValueError, match=error):
            _write(root, "link/new/a.txt", "x")

    assert list(target.iterdir()) == []


@pytest.mark.parametrize("may_overwrite", [False, True])
def test_write_leaves_a_file_that_changed_after_it_was_prepared(tmp_path, may_overwrite):
    if may_overwrite:
        (tmp_path / "a.txt").write_bytes(b"old")
    change = tools.prepare_write(tmp_path, "a.txt", "new", may_overwrite=may_overwrite)
    (tmp_path / "a.txt").write_bytes(b"by someone else")

    with pytest.raises(ValueError, match=r"was created, changed .* Read the file again"):
        tools.write_file(tmp_path, "a.txt", change.content, change.original_state)

    assert (tmp_path / "a.txt").read_bytes() == b"by someone else"


def test_write_refuses_a_read_only_file(tmp_path):
    """Windows would refuse the replacement on every retry."""
    (tmp_path / "a.txt").write_bytes(b"old")
    (tmp_path / "a.txt").chmod(0o444)

    with pytest.raises(ValueError, match=r"'a\.txt' is read-only"):
        _write(tmp_path, "a.txt", "new", may_overwrite=True)

    assert [item.name for item in tmp_path.iterdir()] == ["a.txt"]


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows has file streams")
def test_write_does_not_create_a_windows_file_stream(tmp_path):
    with pytest.raises(ValueError, match="may not contain a colon"):
        _write(tmp_path, "a.txt:stream", "new")

    assert list(tmp_path.iterdir()) == []
