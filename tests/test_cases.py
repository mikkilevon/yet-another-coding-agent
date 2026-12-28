from pathlib import Path

import pytest

from evals.grading import grade, load_case, snapshot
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
