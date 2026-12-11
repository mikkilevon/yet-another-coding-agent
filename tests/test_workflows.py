import asyncio

import pytest
from temporalio.exceptions import ActivityError

import activities
import workflows
from workflows import RunInput
from settings import Settings


@pytest.fixture
def agent(tmp_path, monkeypatch):
    """A CodingAgent with activities run inline, against a temporary runs folder.

    The real workflow needs a Temporal server to run activities. Here each
    activity is called directly, so only the tool dispatch logic is tested.
    """
    folder = tmp_path / "workspace"
    folder.mkdir()

    acts = activities.Activities(Settings(base_url="", api_key="", temporal_address="",
                                          temporal_namespace=""))

    async def run_inline(fn, *args):
        return await getattr(acts, fn.__name__)(*args)

    monkeypatch.setattr(workflows, "_file_activity", run_inline)
    return workflows.CodingAgent(), folder


def _call(name: str, arguments: str) -> dict:
    return {"name": name, "arguments": arguments}


def test_run_tool_lists_files(agent):
    coding_agent, folder = agent
    (folder / "a.py").write_text("", encoding="utf-8")

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("list_files", "{}")))

    assert output == "a.py"


def test_run_tool_reads_file(agent):
    coding_agent, folder = agent
    (folder / "a.txt").write_text("hello", encoding="utf-8")

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("read_file", '{"path": "a.txt"}')))

    assert output == "hello"


def test_run_tool_reports_read_error_as_text(agent):
    coding_agent, folder = agent

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("read_file", '{"path": "nope.txt"}')))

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
    record = workflows.tool_call_record(_call("read_file", '{"path": "a.py"}'))

    assert record == {"name": "read_file", "path": "a.py"}


def test_tool_call_record_has_no_path_for_list_files():
    assert workflows.tool_call_record(_call("list_files", "")) == {
        "name": "list_files", "path": None,
    }


@pytest.mark.parametrize("arguments", ["{not json", '["a.py"]', '{"path": 1}'])
def test_tool_call_record_survives_bad_arguments(arguments):
    record = workflows.tool_call_record(_call("read_file", arguments))

    assert record == {"name": "read_file", "path": None}


def _reply(content: str = "", tool_name: str | None = None) -> dict:
    """A model reply: plain text, or one tool call when tool_name is given."""
    reply = {"role": "assistant", "content": content}
    if tool_name is not None:
        reply["tool_calls"] = [{"id": f"c{tool_name}", "type": "function",
                                "function": {"name": tool_name, "arguments": "{}"}}]
    return reply


@pytest.fixture
def model_replies(monkeypatch):
    """Replace the model activity with canned replies, one per call, and record each call."""
    calls: list[list[dict]] = []

    def install(replies: list[dict]) -> list[list[dict]]:
        queue = list(replies)

        async def fake_execute(fn, args, **kwargs):
            calls.append(args)
            return queue.pop(0)

        monkeypatch.setattr(workflows.workflow, "execute_activity", fake_execute)
        return calls

    return install


def _run(coding_agent, workspace, **fields):
    run_input = RunInput(workspace=str(workspace), model="m", task="do it", **fields)
    return asyncio.run(coding_agent.run(run_input))


def test_run_stops_when_the_model_answers(agent, model_replies):
    coding_agent, folder = agent
    model_replies([_reply("done")])

    result = _run(coding_agent, folder)

    assert result["stop_reason"] == "answered"
    assert result["steps"] == 1
    assert result["answer"] == "done"


def test_run_stops_at_max_steps_with_step_limit(agent, model_replies):
    coding_agent, folder = agent
    (folder / "a.py").write_text("", encoding="utf-8")
    model_replies([_reply(tool_name="list_files") for _ in range(5)])

    result = _run(coding_agent, folder, max_steps=2)

    assert result["stop_reason"] == "step_limit"
    assert result["steps"] == 2
    assert len(result["tool_calls"]) == 2


def test_run_without_max_steps_is_not_limited(agent, model_replies):
    coding_agent, folder = agent
    (folder / "a.py").write_text("", encoding="utf-8")
    replies = [_reply(tool_name="list_files") for _ in range(15)] + [_reply("done")]
    model_replies(replies)

    result = _run(coding_agent, folder)

    assert result["stop_reason"] == "answered"
    assert result["steps"] == 16


def _activity_error() -> ActivityError:
    return ActivityError("worker stopped", scheduled_event_id=1, started_event_id=2,
                         identity="test", activity_type="run_command", activity_id="1",
                         retry_state=None)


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
