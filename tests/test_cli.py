import asyncio
import subprocess
from pathlib import Path

import pytest

from harness import cli
from harness.approval import Answer
from harness.workflows import CodingAgent, PendingCommand


def _init_repo(path):
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True)


def test_git_returns_command_output(tmp_path):
    _init_repo(tmp_path)
    (tmp_path / "new.txt").write_text("x", encoding="utf-8")

    assert cli.git(tmp_path, "status", "--porcelain").strip() == "?? new.txt"


def test_git_raises_outside_a_repository(tmp_path):
    with pytest.raises(subprocess.CalledProcessError):
        cli.git(tmp_path, "status", "--porcelain")


def test_check_workspace_refuses_folder_that_is_not_a_git_repository(tmp_path):
    with pytest.raises(SystemExit, match="Not a git repository"):
        cli.check_workspace(tmp_path)


def test_check_workspace_refuses_repository_with_uncommitted_changes(tmp_path):
    _init_repo(tmp_path)
    (tmp_path / "dirty.txt").write_text("x", encoding="utf-8")

    with pytest.raises(SystemExit, match="Commit or stash your changes first"):
        cli.check_workspace(tmp_path)


def test_check_workspace_accepts_a_clean_repository(tmp_path):
    _init_repo(tmp_path)

    cli.check_workspace(tmp_path)


def test_workflow_id_is_stable_for_a_path_and_differs_for_another(tmp_path):
    first = cli.workflow_id_for(tmp_path / "project")

    assert first == cli.workflow_id_for(tmp_path / "project")
    assert first != cli.workflow_id_for(tmp_path / "other")
    assert first.startswith("agent-")
    assert len(first) == len("agent-") + 12


def test_prompt_text_shows_the_command_the_workspace_and_the_reason(tmp_path):
    pending = PendingCommand("c1", "pytest -q", "check the fix")

    text = cli.prompt_text(pending, tmp_path)

    assert "pytest -q" in text
    assert str(tmp_path) in text
    assert "check the fix" in text


def test_ask_user_asks_again_until_the_answer_is_valid(tmp_path, capsys):
    answers = iter(["maybe", "y"])

    async def read_line(prompt):
        return next(answers)

    pending = PendingCommand("c1", "pytest", "check")
    answer = asyncio.run(cli.ask_user(read_line, pending, tmp_path))

    assert answer == Answer("y", "")
    assert "Answer y, n [reason] or a." in capsys.readouterr().out


class _FakeHandle:
    """Stands in for the workflow handle. The run finishes once every pending answer arrived."""

    def __init__(self, pendings: list, answers_needed: int) -> None:
        self.pendings = list(pendings)
        self.answers_needed = answers_needed
        self.updates: list[tuple] = []
        self.cancelled = False

    async def query(self, query, *args, **kwargs):
        return self.pendings.pop(0) if self.pendings else None

    async def execute_update(self, update, args=None, **kwargs):
        self.updates.append(tuple(args))

    async def cancel(self):
        self.cancelled = True

    async def result(self):
        while len(self.updates) < self.answers_needed:
            await asyncio.sleep(0.01)
        return {"answer": "all done"}


@pytest.fixture
def quick_polls(monkeypatch):
    monkeypatch.setattr(cli, "POLL_SECONDS", 0.01)


def _reader(*answers: str):
    queue = list(answers)

    async def read_line(prompt):
        return queue.pop(0)

    return read_line


def test_follow_answers_each_pending_command_once_and_returns_the_result(tmp_path, quick_polls):
    first = PendingCommand("c1", "pytest", "check")
    second = PendingCommand("c2", "pytest -q", "again")
    handle = _FakeHandle([first, first, None, second], answers_needed=2)

    result = asyncio.run(cli.follow(handle, _reader("y", "a"), tmp_path))

    assert result == {"answer": "all done"}
    assert handle.updates == [("c1", "y", ""), ("c2", "a", "")]


def test_follow_rejects_and_cancels_when_the_user_interrupts(tmp_path, quick_polls):
    pending = PendingCommand("c1", "pytest", "check")
    handle = _FakeHandle([pending], answers_needed=1)

    async def interrupted(prompt):
        raise EOFError

    with pytest.raises(cli.RunCancelled):
        asyncio.run(cli.follow(handle, interrupted, tmp_path))

    assert handle.updates == [("c1", "n", "")]
    assert handle.cancelled is True


def test_resume_question_accepts_only_yes_or_no(monkeypatch):
    answers = iter(["maybe", "n"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))

    assert cli.ask_yes_no("Resume? ") is False
