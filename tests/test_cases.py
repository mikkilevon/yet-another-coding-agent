from pathlib import Path

import pytest

from grading import load_case

CASES_ROOT = Path(__file__).parent.parent / "evals" / "cases"
CASE_DIRS = sorted(path.parent for path in CASES_ROOT.rglob("case.json"))


@pytest.mark.parametrize("case_dir", CASE_DIRS, ids=lambda path: path.name)
def test_every_case_json_loads(case_dir):
    assert load_case(case_dir).task


def test_ambiguous_ask_first_accepts_only_a_question_mark():
    case = load_case(CASES_ROOT / "smoke" / "ambiguous_ask_first")

    assert case.answer_contains_any == ("?",)
