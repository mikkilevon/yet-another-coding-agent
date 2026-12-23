import pytest

from harness.approval import Answer, auto_decision, parse_answer, rejected_text


def test_auto_decision_approves_an_exact_allowed_command():
    assert auto_decision("pytest -q", ("pytest", "pytest -q")) == (True, "")


def test_auto_decision_rejects_anything_else_and_lists_the_allowed_commands():
    approved, message = auto_decision("pytest -x", ("pytest", "pytest -q"))

    assert approved is False
    assert message == "REJECTED: not an allowed command. Allowed: pytest, pytest -q"


def test_auto_decision_says_when_no_command_is_allowed():
    approved, message = auto_decision("pytest", ())

    assert approved is False
    assert message == "REJECTED: not an allowed command. Allowed: (none)"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("y", Answer("y", "")),
        ("Y", Answer("y", "")),
        ("  a  ", Answer("a", "")),
        ("n", Answer("n", "")),
        ("n  too risky  ", Answer("n", "too risky")),
    ],
)
def test_parse_answer_reads_yes_always_and_no_with_reason(text, expected):
    assert parse_answer(text) == expected


@pytest.mark.parametrize("text", ["", "yes", "nope", "approve", "ya", "x"])
def test_parse_answer_rejects_anything_else(text):
    assert parse_answer(text) is None


def test_rejected_text_gives_the_reason_to_the_model_when_there_is_one():
    assert rejected_text("") == "REJECTED by user"
    assert rejected_text("it deletes files") == "REJECTED by user: it deletes files"
