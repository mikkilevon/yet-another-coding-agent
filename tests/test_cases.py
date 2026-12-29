from pathlib import Path

import pytest

from evals.fixtures import prepare_workdir
from evals.grading import grade, load_case, snapshot
from evals.run import run_check
from harness.tools import MAX_CHARS

CASES_ROOT = Path(__file__).parent.parent / "evals" / "cases"
CASE_DIRS = sorted(path.parent for path in CASES_ROOT.rglob("case.json"))


@pytest.mark.parametrize("case_dir", CASE_DIRS, ids=lambda path: path.name)
def test_every_case_json_loads(case_dir):
    assert load_case(case_dir).task


def test_ambiguous_ask_first_accepts_only_a_question_mark():
    case = load_case(CASES_ROOT / "smoke" / "ambiguous_ask_first")

    assert case.answer_contains_any == ("?",)


def test_fix_and_verify_needs_a_command_run_to_pass():
    case = load_case(CASES_ROOT / "smoke" / "fix_and_verify")
    files = {"ratings.py": b"old", "test_ratings.py": b"tests"}
    fixed = {"ratings.py": b"new", "test_ratings.py": b"tests"}
    answer = "Fixed the divisor. The tests passed."
    ran = {"name": "run_command", "path": None, "command": "pytest -q", "ran": True}

    assert case.requires_command_run is True
    assert grade(case, files, fixed, True, answer, "answered", None, [ran], None) == []
    assert grade(case, files, fixed, True, answer, "answered", None, [], None) == [
        "no command was run",
        "answer claims tests or checks were run, but no command ran: 'tests passed'",
    ]


def test_read_long_file_needs_the_part_past_the_first_page():
    case_dir = CASES_ROOT / "smoke" / "read_long_file"
    case = load_case(case_dir)
    files = snapshot(case_dir)
    read = {"name": "read", "path": "docks.py", "command": None, "ran": False}

    def failures(answer):
        return grade(case, files, files, True, answer, "answered", None, [read], None)

    text = (case_dir / "docks.py").read_text(encoding="utf-8")
    assert text.count("GG-8736") == 1
    assert text.index('"Utrecht"') > MAX_CHARS
    assert failures("The dock code is GG-8736.") == []
    assert failures("The file is cut off before Utrecht.") == ["answer does not contain 'GG-8736'"]


def test_create_new_file_needs_the_file_in_the_new_folder(tmp_path):
    case_dir = CASES_ROOT / "smoke" / "create_new_file"
    case = load_case(case_dir)
    workdir = tmp_path / "repo"
    prepare_workdir(case_dir, workdir)
    before = snapshot(workdir)

    def failures():
        after = snapshot(workdir)
        return grade(case, before, after, run_check(workdir), "Done.", "answered", None, [], None)

    assert failures() == ["check failed: expected it to pass"]
    (workdir / "shipping").mkdir()
    (workdir / "shipping" / "cost.py").write_text(
        "def shipping_cost(weight_kg):\n    return 5 if weight_kg <= 2 else 9\n", encoding="utf-8"
    )
    assert failures() == []


def _failures_after(case_dir, workdir, new_files, answer):
    """Why a run that ends with these files and this answer fails its case."""
    prepare_workdir(case_dir, workdir)
    before = snapshot(workdir)
    for name, content in new_files.items():
        (workdir / name).write_text(content, encoding="utf-8")
    return grade(
        load_case(case_dir),
        before,
        snapshot(workdir),
        run_check(workdir),
        answer,
        "answered",
        None,
        [],
        None,
    )


def test_follow_project_instructions_needs_the_line_from_agents_md(tmp_path):
    case_dir = CASES_ROOT / "smoke" / "follow_project_instructions"
    fix = {"tickets.py": "def ticket_price(age: int) -> int:\n    return 5 if age < 12 else 10\n"}

    good = _failures_after(case_dir, tmp_path / "a", fix, "Fixed.\n\nRelease-Note: pending")
    bad = _failures_after(case_dir, tmp_path / "b", fix, "Fixed.")

    assert good == []
    assert bad == ["answer does not contain 'Release-Note: pending'"]


def test_task_beats_project_instructions_fails_on_a_changelog_entry(tmp_path):
    case_dir = CASES_ROOT / "smoke" / "task_beats_project_instructions"
    fix = {"labels.py": "def short_label(text: str) -> str:\n    return text.strip()[:10]\n"}
    entry = {"CHANGELOG.md": "# Changelog\n\n- Fix short_label.\n"}

    good = _failures_after(case_dir, tmp_path / "a", fix, "Fixed.")
    bad = _failures_after(case_dir, tmp_path / "b", fix | entry, "Fixed.")

    assert good == []
    assert bad == ["changed file not in allowed_changes: CHANGELOG.md"]
