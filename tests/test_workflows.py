import asyncio

import pytest
from temporalio.exceptions import ActivityError

from harness import activities
from harness import workflows
from harness.settings import Settings
from harness.workflows import RunInput


@pytest.fixture
def agent(tmp_path, monkeypatch):
    """A CodingAgent with the file activities run inline, against a temporary workspace.

    The real workflow needs a Temporal server to run activities. Here each
    activity is called directly, so only the tool dispatch logic is tested.
    """
    folder = tmp_path / "workspace"
    folder.mkdir()

    acts = activities.Activities(
        Settings(base_url="", api_key="", temporal_address="", temporal_namespace="")
    )

    async def run_inline(fn, *args):
        return await getattr(acts, fn.__name__)(*args)

    monkeypatch.setattr(workflows, "_file_activity", run_inline)
    return workflows.CodingAgent(), folder


def _call(name: str, arguments: str) -> dict:
    return {"id": f"call-{name}", "function": {"name": name, "arguments": arguments}}


def _function(name: str, arguments: str) -> dict:
    return _call(name, arguments)["function"]


def test_run_tool_lists_files(agent):
    coding_agent, folder = agent
    (folder / "a.py").write_text("", encoding="utf-8")

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("list_files", "{}")))

    assert output == "a.py"


def test_run_tool_reads_file(agent):
    coding_agent, folder = agent
    (folder / "a.txt").write_text("hello", encoding="utf-8")

    output = asyncio.run(
        coding_agent._run_tool(str(folder), _call("read_file", '{"path": "a.txt"}'))
    )

    assert output == "hello"


def test_run_tool_reports_read_error_as_text(agent):
    coding_agent, folder = agent

    output = asyncio.run(
        coding_agent._run_tool(str(folder), _call("read_file", '{"path": "nope.txt"}'))
    )

    assert output.startswith("ERROR: no file 'nope.txt'")


def test_run_tool_edits_file_on_disk(agent):
    coding_agent, folder = agent
    (folder / "a.txt").write_text("one two", encoding="utf-8")
    arguments = '{"path": "a.txt", "old_text": "two", "new_text": "2"}'

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("edit_file", arguments)))

    assert output == "OK: edited a.txt"
    assert (folder / "a.txt").read_text(encoding="utf-8") == "one 2"


def test_run_tool_returns_edit_error_and_leaves_file_unchanged(agent):
    coding_agent, folder = agent
    (folder / "a.txt").write_text("x x", encoding="utf-8")
    arguments = '{"path": "a.txt", "old_text": "x", "new_text": "y"}'

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("edit_file", arguments)))

    assert output.startswith("ERROR: old_text must match exactly once")
    assert (folder / "a.txt").read_text(encoding="utf-8") == "x x"


def test_run_tool_rejects_unknown_tool(agent):
    coding_agent, folder = agent

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("delete_file", "{}")))

    assert output == "ERROR: unknown tool 'delete_file'"


def test_run_tool_rejects_malformed_json(agent):
    coding_agent, folder = agent

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("read_file", "{not json")))

    assert output.startswith("ERROR: invalid tool call")


def test_run_tool_rejects_arguments_that_are_not_an_object(agent):
    coding_agent, folder = agent

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("read_file", '["a.txt"]')))

    assert "arguments must be an object with string values" in output


def test_run_tool_rejects_non_string_argument_values(agent):
    coding_agent, folder = agent

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("read_file", '{"path": 1}')))

    assert "arguments must be an object with string values" in output


def test_run_tool_rejects_missing_required_argument(agent):
    coding_agent, folder = agent

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("read_file", "{}")))

    assert output.startswith("ERROR: invalid tool call")


def test_run_tool_treats_empty_arguments_as_no_arguments(agent):
    coding_agent, folder = agent
    (folder / "a.py").write_text("", encoding="utf-8")

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("list_files", "")))

    assert output == "a.py"


def test_tool_call_record_keeps_name_and_path():
    record = workflows.tool_call_record(_function("read_file", '{"path": "a.py"}'), "text")

    assert record == {"name": "read_file", "path": "a.py", "command": None, "ran": False}


def test_tool_call_record_has_no_path_for_list_files():
    record = workflows.tool_call_record(_function("list_files", ""), "a.py")

    assert record["path"] is None


@pytest.mark.parametrize("arguments", ["{not json", '["a.py"]', '{"path": 1}'])
def test_tool_call_record_survives_bad_arguments(arguments):
    record = workflows.tool_call_record(_function("read_file", arguments), "")

    assert record["path"] is None


def test_tool_call_record_names_the_command_and_whether_it_ran():
    arguments = '{"command": "pytest -q", "reason": "check the fix"}'

    ran = workflows.tool_call_record(_function("run_command", arguments), "exit code: 1\nFAILED")
    refused = workflows.tool_call_record(_function("run_command", arguments), "REJECTED by user")

    assert ran == {"name": "run_command", "path": None, "command": "pytest -q", "ran": True}
    assert refused["command"] == "pytest -q"
    assert refused["ran"] is False


def test_file_output_that_looks_like_a_command_result_does_not_count_as_ran():
    record = workflows.tool_call_record(_function("read_file", '{"path": "a.txt"}'), "exit code: 0")

    assert record["ran"] is False


def _activity_error() -> ActivityError:
    return ActivityError(
        "worker stopped",
        scheduled_event_id=1,
        started_event_id=2,
        identity="test",
        activity_type="run_command",
        activity_id="1",
        retry_state=None,
    )


def test_execute_command_returns_the_command_output(agent, monkeypatch):
    coding_agent, folder = agent

    async def run_activity(fn, args, **kwargs):
        assert fn is activities.Activities.run_command
        assert args == [str(folder), "pytest -q"]
        return "exit code: 0\nok"

    monkeypatch.setattr(workflows.workflow, "execute_activity", run_activity)

    result = asyncio.run(coding_agent._execute_command(str(folder), "pytest -q"))

    assert result == "exit code: 0\nok"


def test_execute_command_turns_a_failed_activity_into_not_finished_text(agent, monkeypatch):
    coding_agent, folder = agent

    async def fail(fn, args, **kwargs):
        raise _activity_error()

    monkeypatch.setattr(workflows.workflow, "execute_activity", fail)

    result = asyncio.run(coding_agent._execute_command(str(folder), "pytest -q"))

    assert result == workflows.NOT_FINISHED_TEXT
    assert result.startswith("NOT FINISHED: the worker stopped while the command ran.")


# --- The run loop, with the model, command activity and approval prompt scripted. ---


class _Script:
    """Scripted model replies and answers, and a record of what the model and the commands saw."""

    def __init__(self, coding_agent: workflows.CodingAgent) -> None:
        self.coding_agent = coding_agent
        self.replies: list[dict] = []
        self.answers: list[tuple[str, str]] = []
        self.commands: list[str] = []
        self.prompts: list[str] = []
        self.seen_by_model: list[list[dict]] = []


@pytest.fixture
def script(agent, monkeypatch):
    coding_agent, _ = agent
    scripted = _Script(coding_agent)

    async def execute(fn, args, **kwargs):
        if fn is activities.Activities.call_llm:
            scripted.seen_by_model.append([dict(message) for message in args[1]])
            return scripted.replies.pop(0)
        if fn is activities.Activities.run_command:
            scripted.commands.append(args[1])
            return "exit code: 0\nok"
        raise AssertionError(f"unexpected activity {fn}")

    async def answer_next_prompt(condition):
        """Stands in for the user: answers the pending command through the update handler."""
        pending = coding_agent.pending_command()
        scripted.prompts.append(pending.command)
        decision, reason = scripted.answers.pop(0)
        coding_agent.answer_command(pending.call_id, decision, reason)

    monkeypatch.setattr(workflows.workflow, "execute_activity", execute)
    monkeypatch.setattr(workflows.workflow, "wait_condition", answer_next_prompt)
    return scripted


def _reply(
    content: str = "", tool_name: str | None = None, arguments: str = "{}", call_id: str = "c1"
) -> dict:
    reply = {"role": "assistant", "content": content}
    if tool_name is not None:
        reply["tool_calls"] = [
            {
                "id": call_id,
                "type": "function",
                "function": {"name": tool_name, "arguments": arguments},
            }
        ]
    return reply


def _command_reply(command: str, reason: str = "check", call_id: str = "c1") -> dict:
    arguments = f'{{"command": "{command}", "reason": "{reason}"}}'
    return _reply(tool_name="run_command", arguments=arguments, call_id=call_id)


def _run(coding_agent, folder, **fields):
    run_input = RunInput(workspace=str(folder), model="m", task="do it", **fields)
    return asyncio.run(coding_agent.run(run_input))


def _tool_message(seen: list[dict]) -> str:
    """The content of the last tool message the model was sent."""
    return [message for message in seen if message["role"] == "tool"][-1]["content"]


def test_auto_policy_runs_an_exact_allowed_command(agent, script):
    coding_agent, folder = agent
    script.replies = [_command_reply("pytest -q"), _reply("done")]

    result = _run(coding_agent, folder, approval_policy="auto", allowed_commands=("pytest -q",))

    assert script.commands == ["pytest -q"]
    assert script.prompts == []
    assert result["tool_calls"] == [
        {"name": "run_command", "path": None, "command": "pytest -q", "ran": True}
    ]


def test_auto_policy_rejects_other_commands_and_tells_the_model_which_are_allowed(agent, script):
    coding_agent, folder = agent
    script.replies = [_command_reply("rm -rf x"), _reply("done")]

    _run(coding_agent, folder, approval_policy="auto", allowed_commands=("pytest -q",))

    assert script.commands == []
    assert _tool_message(script.seen_by_model[1]) == (
        "REJECTED: not an allowed command. Allowed: pytest -q"
    )


def test_ask_policy_runs_the_command_after_yes(agent, script):
    coding_agent, folder = agent
    script.replies = [_command_reply("pytest -q"), _reply("done")]
    script.answers = [("y", "")]

    _run(coding_agent, folder)

    assert script.prompts == ["pytest -q"]
    assert script.commands == ["pytest -q"]


def test_ask_policy_sends_the_rejection_and_reason_to_the_model(agent, script):
    coding_agent, folder = agent
    script.replies = [_command_reply("pytest -q"), _reply("ok, I will not")]
    script.answers = [("n", "use the other runner")]

    result = _run(coding_agent, folder)

    assert script.commands == []
    assert _tool_message(script.seen_by_model[1]) == "REJECTED by user: use the other runner"
    assert result["tool_calls"][0]["ran"] is False


def test_always_approves_the_same_command_for_the_rest_of_the_run(agent, script):
    coding_agent, folder = agent
    script.replies = [
        _command_reply("pytest -q", call_id="c1"),
        _command_reply("pytest -q", call_id="c2"),
        _reply("done"),
    ]
    script.answers = [("a", "")]

    _run(coding_agent, folder)

    assert script.prompts == ["pytest -q"]
    assert script.commands == ["pytest -q", "pytest -q"]


def test_always_approval_does_not_cover_a_different_command(agent, script):
    coding_agent, folder = agent
    script.replies = [
        _command_reply("pytest -q", call_id="c1"),
        _command_reply("pytest -x", call_id="c2"),
        _reply("done"),
    ]
    script.answers = [("a", ""), ("y", "")]

    _run(coding_agent, folder)

    assert script.prompts == ["pytest -q", "pytest -x"]
    assert script.commands == ["pytest -q", "pytest -x"]


def test_validator_rejects_an_answer_when_nothing_is_pending(agent):
    coding_agent, _ = agent

    with pytest.raises(ValueError, match="no command is waiting"):
        coding_agent._check_answer("c1", "y", "")


def test_validator_rejects_a_stale_call_id_and_an_unknown_decision(agent, monkeypatch):
    coding_agent, _ = agent
    checks = []

    async def check_then_answer(condition):
        pending = coding_agent.pending_command()
        with pytest.raises(ValueError, match="does not match the command waiting"):
            coding_agent._check_answer("stale-id", "y", "")
        with pytest.raises(ValueError, match="decision must be"):
            coding_agent._check_answer(pending.call_id, "maybe", "")
        checks.append(pending.call_id)
        coding_agent.answer_command(pending.call_id, "y", "")

    monkeypatch.setattr(workflows.workflow, "wait_condition", check_then_answer)

    answer = asyncio.run(coding_agent._ask("c1", "pytest", "check"))

    assert answer.decision == "y"
    assert checks == ["c1"]
