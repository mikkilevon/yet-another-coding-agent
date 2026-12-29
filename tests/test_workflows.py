import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from temporalio.exceptions import ActivityError

from harness import activities, tools, workflows
from harness.prompts import SYSTEM
from harness.settings import Settings
from harness.usage import ModelReply, Usage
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

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("list", "{}")))

    assert output == "a.py"


def test_run_tool_reads_file(agent):
    coding_agent, folder = agent
    (folder / "a.txt").write_text("hello", encoding="utf-8")

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("read", '{"path": "a.txt"}')))

    assert output == "hello"


def test_run_tool_reports_read_error_as_text(agent):
    coding_agent, folder = agent

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("read", '{"path": "nope.txt"}')))

    assert output.startswith("ERROR: no file 'nope.txt'")


def test_run_tool_edits_file_on_disk(agent):
    coding_agent, folder = agent
    (folder / "a.txt").write_text("one two", encoding="utf-8")
    arguments = '{"path": "a.txt", "old_text": "two", "new_text": "2"}'

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("edit", arguments)))

    assert output == "OK: edited a.txt"
    assert (folder / "a.txt").read_text(encoding="utf-8") == "one 2"


def test_run_tool_returns_edit_error_and_leaves_file_unchanged(agent):
    coding_agent, folder = agent
    (folder / "a.txt").write_text("x x", encoding="utf-8")
    arguments = '{"path": "a.txt", "old_text": "x", "new_text": "y"}'

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("edit", arguments)))

    assert output.startswith("ERROR: old_text must match exactly once")
    assert (folder / "a.txt").read_text(encoding="utf-8") == "x x"


def test_run_tool_tells_the_model_when_the_file_changed_before_the_write(agent, monkeypatch):
    coding_agent, folder = agent
    (folder / "a.txt").write_text("one two", encoding="utf-8")
    arguments = '{"path": "a.txt", "old_text": "two", "new_text": "2"}'
    run_inline = workflows._file_activity

    async def change_before_write(fn, *args):
        if fn is activities.Activities.write_file:
            (folder / "a.txt").write_text("one two three", encoding="utf-8")
        return await run_inline(fn, *args)

    monkeypatch.setattr(workflows, "_file_activity", change_before_write)

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("edit", arguments)))

    assert output.startswith("ERROR: 'a.txt' was created, changed or deleted")
    assert (folder / "a.txt").read_text(encoding="utf-8") == "one two three"


def _call_write(agent, **arguments):
    coding_agent, folder = agent
    call = _call("write", json.dumps({"path": "new/a.txt", "content": "text", **arguments}))
    return asyncio.run(coding_agent._run_tool(str(folder), call))


@pytest.mark.parametrize("not_given", [{}, *({"overwrite": v} for v in (False, "false", None))])
def test_write_creates_a_file_and_then_refuses_to_replace_it(agent, not_given):
    assert _call_write(agent, **not_given) == "OK: created new/a.txt"
    assert (agent[1] / "new" / "a.txt").read_text(encoding="utf-8") == "text"

    output = _call_write(agent, content="other", **not_given)

    assert output.startswith("ERROR: 'new/a.txt' already exists")
    assert (agent[1] / "new" / "a.txt").read_text(encoding="utf-8") == "text"


@pytest.mark.parametrize("overwrite", [True, "true"])
def test_write_with_overwrite_only_replaces(agent, overwrite):
    assert _call_write(agent, overwrite=overwrite).startswith("ERROR: no file 'new/a.txt'")
    _call_write(agent)

    output = _call_write(agent, content="other", overwrite=overwrite)

    assert output == "OK: replaced new/a.txt"
    assert (agent[1] / "new" / "a.txt").read_text(encoding="utf-8") == "other"


@pytest.mark.parametrize("overwrite", ["True", "yes", "", 1, 0, 1.0, [True], {}])
def test_write_rejects_any_other_value_of_overwrite(agent, overwrite):
    output = _call_write(agent, overwrite=overwrite)

    assert "overwrite must be true or false" in output
    assert list(agent[1].iterdir()) == []


@pytest.mark.parametrize("missing", ["path", "content"])
def test_write_needs_a_path_and_content(agent, missing):
    assert _call_write(agent, **{missing: None}).startswith("ERROR: invalid tool call")


def test_run_tool_rejects_unknown_tool(agent):
    coding_agent, folder = agent

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("delete_file", "{}")))

    assert output == "ERROR: unknown tool 'delete_file'"


@pytest.mark.parametrize("old_name", ["list_files", "read_file", "edit_file"])
def test_run_tool_rejects_an_old_tool_name(agent, old_name):
    coding_agent, folder = agent
    (folder / "a.txt").write_text("one", encoding="utf-8")
    arguments = '{"path": "a.txt", "old_text": "one", "new_text": "two"}'

    output = asyncio.run(coding_agent._run_tool(str(folder), _call(old_name, arguments)))

    assert output == f"ERROR: unknown tool '{old_name}'"
    assert (folder / "a.txt").read_text(encoding="utf-8") == "one"


def test_run_tool_rejects_malformed_json(agent):
    coding_agent, folder = agent

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("read", "{not json")))

    assert output.startswith("ERROR: invalid tool call")


def test_run_tool_rejects_arguments_that_are_not_an_object(agent):
    coding_agent, folder = agent

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("read", '["a.txt"]')))

    assert "arguments must be a JSON object" in output


def test_run_tool_rejects_non_string_argument_values(agent):
    coding_agent, folder = agent

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("read", '{"path": 1}')))

    assert "path must be a string, got 1" in output


def _read_part(agent, **arguments):
    """What the model reads for lines of a file with the lines one, two and three."""
    coding_agent, folder = agent
    (folder / "a.txt").write_text("one\ntwo\nthree\n", encoding="utf-8")
    call = _call("read", json.dumps({"path": "a.txt", **arguments}))
    return asyncio.run(coding_agent._run_tool(str(folder), call))


@pytest.mark.parametrize(("offset", "limit"), [(2, 1), ("2", "1"), ("02", 1)])
def test_read_accepts_whole_numbers_and_numeric_strings(agent, offset, limit):
    assert _read_part(agent, offset=offset, limit=limit) == "[lines 2-2 of 3, next offset 3]\ntwo"


def test_read_treats_null_offset_and_limit_as_not_given(agent):
    assert _read_part(agent, offset=None, limit=None) == "one\ntwo\nthree\n"


@pytest.mark.parametrize("name", ["offset", "limit"])
@pytest.mark.parametrize(
    "value", [0, -1, "0", "-1", "two", "", "1.0", "1_0", "\u00b2", 1.0, 1.5, True, False, [1], {}]
)
def test_read_rejects_anything_but_a_whole_number_from_1(agent, name, value):
    output = _read_part(agent, **{name: value})

    assert output.startswith("ERROR: invalid tool call")
    assert f"{name} must be a whole number of at least 1" in output


def test_read_reports_an_offset_past_the_end(agent):
    output = _read_part(agent, offset=4)

    assert output == "ERROR: offset 4 is past the end of 'a.txt', which has 3 lines"


@pytest.mark.parametrize(
    ("tool", "arguments", "wrong_name"),
    [
        ("list", {"path": 1}, "path"),
        ("list", {"path": "", "offset": 1}, "offset"),
        ("edit", {"path": "a.txt", "old_text": 1, "new_text": "2"}, "old_text"),
        ("write", {"path": "a.txt", "content": 1}, "content"),
        ("run_command", {"command": 1, "reason": "x"}, "command"),
    ],
)
def test_run_tool_takes_numbers_only_where_the_schema_has_them(agent, tool, arguments, wrong_name):
    coding_agent, folder = agent

    output = asyncio.run(coding_agent._run_tool(str(folder), _call(tool, json.dumps(arguments))))

    assert f"{wrong_name} must be a string, got 1" in output


def test_run_tool_rejects_missing_required_argument(agent):
    coding_agent, folder = agent

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("read", "{}")))

    assert output.startswith("ERROR: invalid tool call")


def test_run_tool_treats_empty_arguments_as_no_arguments(agent):
    coding_agent, folder = agent
    (folder / "a.py").write_text("", encoding="utf-8")

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("list", "")))

    assert output == "a.py"


def test_tool_call_record_keeps_name_and_path():
    record = workflows.tool_call_record(_function("read", '{"path": "a.py"}'), "text")

    assert record == {"name": "read", "path": "a.py", "command": None, "ran": False}


def test_tool_call_record_has_no_path_for_list_files():
    record = workflows.tool_call_record(_function("list", ""), "a.py")

    assert record["path"] is None


@pytest.mark.parametrize("arguments", ["{not json", '["a.py"]', '{"path": 1}'])
def test_tool_call_record_survives_bad_arguments(arguments):
    record = workflows.tool_call_record(_function("read", arguments), "")

    assert record["path"] is None


def test_tool_call_record_names_the_command_and_whether_it_ran():
    arguments = '{"command": "pytest -q", "reason": "check the fix"}'

    ran = workflows.tool_call_record(_function("run_command", arguments), "exit code: 1\nFAILED")
    refused = workflows.tool_call_record(_function("run_command", arguments), "REJECTED by user")

    assert ran == {"name": "run_command", "path": None, "command": "pytest -q", "ran": True}
    assert refused["command"] == "pytest -q"
    assert refused["ran"] is False


def test_file_output_that_looks_like_a_command_result_does_not_count_as_ran():
    record = workflows.tool_call_record(_function("read", '{"path": "a.txt"}'), "exit code: 0")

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


COMMAND_SECONDS = 5.0
APPROVAL_SECONDS = 600.0


class _Script:
    """Scripted model replies and answers, and a record of what the model and the commands saw."""

    def __init__(self, coding_agent: workflows.CodingAgent) -> None:
        self.coding_agent = coding_agent
        self.replies: list[dict] = []
        self.answers: list[tuple[str, str]] = []
        self.commands: list[str] = []
        self.prompts: list[str] = []
        self.seen_by_model: list[list[dict]] = []
        self.usage = Usage(100, 10, 2.0, 0.0, 0.25)
        self.now = 1000.0


@pytest.fixture
def script(agent, monkeypatch):
    coding_agent, _ = agent
    scripted = _Script(coding_agent)

    async def execute(fn, args, **kwargs):
        if fn is activities.Activities.call_llm:
            scripted.seen_by_model.append([dict(message) for message in args[1]])
            return ModelReply(scripted.replies.pop(0), scripted.usage)
        if fn is activities.Activities.run_command:
            scripted.commands.append(args[1])
            scripted.now += COMMAND_SECONDS
            return "exit code: 0\nok"
        raise AssertionError(f"unexpected activity {fn}")

    async def answer_next_prompt(condition):
        """Stands in for the user: answers the pending command through the update handler."""
        pending = coding_agent.pending_command()
        scripted.prompts.append(pending.command)
        decision, reason = scripted.answers.pop(0)
        scripted.now += APPROVAL_SECONDS
        coding_agent.answer_command(pending.call_id, decision, reason)

    monkeypatch.setattr(workflows.workflow, "execute_activity", execute)
    monkeypatch.setattr(workflows.workflow, "wait_condition", answer_next_prompt)
    monkeypatch.setattr(workflows.workflow, "time", lambda: scripted.now)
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


def test_result_has_the_usage_of_every_step(agent, script):
    coding_agent, folder = agent
    script.replies = [_command_reply("pytest -q"), _reply("done")]

    result = _run(coding_agent, folder, approval_policy="auto", allowed_commands=("pytest -q",))

    assert result["usage_steps"] == [
        Usage(100, 10, 2.0, COMMAND_SECONDS, 0.25),
        Usage(100, 10, 2.0, 0.0, 0.25),
    ]


@pytest.mark.parametrize(
    ("answer", "tool_seconds"), [("y", COMMAND_SECONDS), ("n", 0.0)], ids=["approved", "rejected"]
)
def test_tool_time_leaves_out_the_approval_wait(agent, script, answer, tool_seconds):
    coding_agent, folder = agent
    script.replies = [_command_reply("pytest -q"), _reply("done")]
    script.answers = [(answer, "")]

    result = _run(coding_agent, folder)

    assert result["usage_steps"][0].tool_seconds == tool_seconds


def test_tool_time_leaves_out_every_wait_of_a_step(agent, script):
    coding_agent, folder = agent
    first = _command_reply("pytest -q", call_id="c1")
    first["tool_calls"] += _command_reply("pytest -x", call_id="c2")["tool_calls"]
    script.replies = [first, _command_reply("pytest -v"), _reply("done")]
    script.answers = [("y", ""), ("y", ""), ("y", "")]

    result = _run(coding_agent, folder)

    seconds = [step.tool_seconds for step in result["usage_steps"]]
    assert seconds == [2 * COMMAND_SECONDS, COMMAND_SECONDS, 0.0]


def test_a_run_that_stops_at_the_step_limit_still_returns_usage(agent, script):
    coding_agent, folder = agent
    script.replies = [_command_reply("pytest -q")]
    script.answers = [("y", "")]

    result = _run(coding_agent, folder, max_steps=1)

    assert result["stop_reason"] == "step_limit"
    assert result["usage_steps"] == [Usage(100, 10, 2.0, COMMAND_SECONDS, 0.25)]


def _system_and_task(seen: list[dict]) -> tuple[str, str]:
    system, task = seen[:2]
    assert (system["role"], task["role"]) == ("system", "user")
    return system["content"], task["content"]


@pytest.mark.parametrize("content", [None, "", " \n\t\n"], ids=["missing", "empty", "blank"])
def test_a_run_without_project_instructions_gets_only_the_fixed_prompt(agent, script, content):
    coding_agent, folder = agent
    if content is not None:
        (folder / "AGENTS.md").write_text(content, encoding="utf-8")
    script.replies = [_reply("done")]

    result = _run(coding_agent, folder)

    assert _system_and_task(script.seen_by_model[0]) == (SYSTEM, "do it")
    assert result["stop_reason"] == "answered"


@pytest.mark.parametrize("length", [100, 8001, 30_000])
def test_all_of_agents_md_is_in_the_system_message(agent, script, length):
    coding_agent, folder = agent
    text = "Start here. " + "x" * length + " The last rule."
    (folder / "AGENTS.md").write_text(text, encoding="utf-8")
    script.replies = [_reply("done")]

    _run(coding_agent, folder)

    system, task = _system_and_task(script.seen_by_model[0])
    assert system.startswith(SYSTEM)
    assert f"<project_instructions>\n{text}\n</project_instructions>" in system
    assert task == "do it"


def test_agents_md_is_read_once_so_an_edit_applies_from_the_next_run(agent, script, monkeypatch):
    coding_agent, folder = agent
    (folder / "AGENTS.md").write_text("Use tabs.", encoding="utf-8")
    edit = '{"path": "AGENTS.md", "old_text": "tabs", "new_text": "spaces"}'
    script.replies = [_reply(tool_name="edit", arguments=edit), _reply("done")]
    run_inline = workflows._file_activity
    loads = []

    async def count_loads(fn, *args):
        if fn is activities.Activities.load_project_instructions:
            loads.append(args)
        return await run_inline(fn, *args)

    monkeypatch.setattr(workflows, "_file_activity", count_loads)

    _run(coding_agent, folder)

    assert (folder / "AGENTS.md").read_text(encoding="utf-8") == "Use spaces."
    assert len(loads) == 1
    first, second = (seen[0]["content"] for seen in script.seen_by_model)
    assert "Use tabs." in first
    assert second == first


def _assert_stops_before_the_model(agent, script, problem):
    coding_agent, folder = agent

    result = _run(coding_agent, folder)

    assert script.seen_by_model == []
    assert result["stop_reason"] == "bad_project_instructions"
    assert result["answer"].startswith(f"AGENTS.md cannot be used: {problem}")
    assert (result["steps"], result["tool_calls"], result["usage_steps"]) == (0, [], [])


def test_agents_md_that_is_not_utf_8_ends_the_run(agent, script):
    (agent[1] / "AGENTS.md").write_bytes(b"caf\xe9")

    _assert_stops_before_the_model(agent, script, "it is not UTF-8 text")


def test_a_folder_named_agents_md_ends_the_run(agent, script):
    (agent[1] / "AGENTS.md").mkdir()

    _assert_stops_before_the_model(agent, script, "it is not a file")


def test_agents_md_that_links_outside_ends_the_run(agent, script, tmp_path, make_symlink):
    (tmp_path / "secret.txt").write_text("private", encoding="utf-8")
    make_symlink(agent[1] / "AGENTS.md", tmp_path / "secret.txt")

    _assert_stops_before_the_model(agent, script, "it leads outside the workspace")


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
    monkeypatch.setattr(workflows.workflow, "time", lambda: 0.0)

    answer = asyncio.run(coding_agent._ask("c1", "pytest", "check"))

    assert answer.decision == "y"
    assert checks == ["c1"]


def _git(folder, *args):
    subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True)


def _write(folder, *names):
    for name in names:
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("x", encoding="utf-8")


def _list(agent, **arguments):
    """What the model reads after a call to the list tool with these arguments."""
    coding_agent, folder = agent
    call = _call("list", json.dumps(arguments))
    return asyncio.run(coding_agent._run_tool(str(folder), call))


def test_list_files_shows_one_level_with_folders_first(agent):
    _write(agent[1], "a.py", "src/b.py", "src/deep/c.py")

    assert _list(agent) == "src/\na.py"


def test_list_files_shows_the_named_folder_as_paths_from_the_workspace(agent):
    _write(agent[1], "a.py", "src/b.py", "src/deep/c.py")

    assert _list(agent, path="src") == "src/deep/\nsrc/b.py"


def test_list_files_reads_an_empty_path_as_the_workspace(agent):
    _write(agent[1], "a.py")

    assert _list(agent, path="") == "a.py"


def test_list_files_reads_a_null_path_as_the_workspace(agent):
    _write(agent[1], "a.py")

    assert _list(agent, path=None) == "a.py"


def test_list_files_reports_an_empty_folder(agent):
    (agent[1] / "empty").mkdir()

    assert _list(agent, path="empty") == "(empty folder)"


def test_list_files_refuses_a_path_outside_the_workspace(agent):
    assert _list(agent, path="../") == "ERROR: '../' is outside the workspace"


def test_list_files_points_to_read_file_when_the_path_is_a_file(agent):
    _write(agent[1], "a.py")

    assert _list(agent, path="a.py") == "ERROR: 'a.py' is a file. Use the read tool"


def test_list_files_hints_at_listing_when_the_folder_is_missing(agent):
    output = _list(agent, path="nope")

    assert output == "ERROR: no folder 'nope'. Call the list tool to see what exists"


def test_list_files_hides_the_git_folder_without_a_repo(agent):
    _write(agent[1], ".git/config", ".venv/lib.py", "a.py")

    assert _list(agent) == ".venv/\na.py"


@pytest.mark.parametrize("is_repo", [True, False])
def test_list_files_keeps_a_huge_folder_under_the_limit(agent, is_repo):
    _write(agent[1], "sub/a.py", *(f"image-{number:05}.txt" for number in range(2000)))
    if is_repo:
        _git(agent[1], "init", "-q")

    lines = _list(agent).split("\n")

    assert len("\n".join(lines)) <= tools.MAX_CHARS
    assert lines[:2] == ["sub/", "image-00000.txt"]
    assert lines[-1] == f"[{2001 - len(lines[:-1])} more entries not shown]"


@pytest.fixture
def repo_agent(agent):
    """An agent whose workspace is a git repo that ignores `lib/` and `*.log`."""
    folder = agent[1]
    _git(folder, "init", "-q")
    (folder / ".gitignore").write_text("lib/\n*.log\n", encoding="utf-8")
    return agent


def test_list_files_hides_what_git_ignores(repo_agent):
    _write(repo_agent[1], "a.py", "debug.log", "lib/dep.py", "src/b.py")

    assert _list(repo_agent) == "src/\n.gitignore\na.py"


def test_list_files_shows_tracked_and_untracked_files_but_not_deleted_ones(repo_agent):
    _write(repo_agent[1], "gone.py", "kept.py", "old/gone.py")
    _git(repo_agent[1], "add", "-A")
    _write(repo_agent[1], "new.py")
    (repo_agent[1] / "gone.py").unlink()
    (repo_agent[1] / "old" / "gone.py").unlink()

    assert _list(repo_agent) == ".gitignore\nkept.py\nnew.py"


def test_list_files_shows_an_ignored_folder_asked_for_by_name(repo_agent):
    _write(repo_agent[1], "lib/dep.py", "lib/sub/x.py")

    assert _list(repo_agent, path="lib") == "lib/sub/\nlib/dep.py"


def test_list_files_keeps_unusual_names_as_they_are(repo_agent):
    _write(repo_agent[1], "två ord.py")

    assert _list(repo_agent) == ".gitignore\ntvå ord.py"


def test_list_files_works_in_a_subfolder_of_a_repo(repo_agent):
    coding_agent, folder = repo_agent
    _write(folder, "outer.py", "app/a.py", "app/debug.log", "app/pkg/b.py")

    assert _list((coding_agent, folder / "app")) == "pkg/\na.py"


def test_list_files_reads_the_disk_when_git_is_not_installed(repo_agent, monkeypatch):
    _write(repo_agent[1], "a.py", "debug.log")
    monkeypatch.setenv("PATH", "")

    assert _list(repo_agent) == ".gitignore\na.py\ndebug.log"


def test_list_files_does_not_run_a_program_named_in_the_project_git_config(repo_agent):
    folder = repo_agent[1]
    _write(folder, "a.py")
    _git(folder, "add", "-A")
    _git(folder, "config", "core.fsmonitor", "echo ran > hook-ran.txt; false")

    _list(repo_agent)

    assert not (folder / "hook-ran.txt").exists()


def _read(agent, path):
    coding_agent, folder = agent
    call = _call("read", json.dumps({"path": path}))
    return asyncio.run(coding_agent._run_tool(str(folder), call))


@pytest.mark.parametrize("wrong_path", ["cart.py", "scr/shop/cart.py", "src/shop/crat.py"])
def test_a_mistyped_file_path_gets_close_matches(repo_agent, wrong_path):
    _write(repo_agent[1], "src/shop/cart.py", "README.md")

    assert _read(repo_agent, wrong_path) == (
        f"ERROR: no file '{wrong_path}'. Close matches:\nsrc/shop/cart.py"
    )


def test_edit_file_gets_close_matches_too(repo_agent):
    coding_agent, folder = repo_agent
    _write(folder, "src/cart.py")
    arguments = json.dumps({"path": "cart.py", "old_text": "x", "new_text": "y"})

    output = asyncio.run(coding_agent._run_tool(str(folder), _call("edit", arguments)))

    assert output == "ERROR: no file 'cart.py'. Close matches:\nsrc/cart.py"


def test_a_mistyped_folder_path_gets_close_matching_folders(repo_agent):
    _write(repo_agent[1], "src/shop/cart.py", "shop.py")

    output = _list(repo_agent, path="shop")

    assert output == "ERROR: no folder 'shop'. Close matches:\nsrc/shop/"


def test_close_matches_are_few_and_the_nearest_path_comes_first(repo_agent):
    _write(repo_agent[1], *(f"pkg{number}/__init__.py" for number in range(20)))

    lines = _read(repo_agent, "pkg7x/__init__.py").split("\n")

    assert lines[1] == "pkg7/__init__.py"
    assert len(lines) == 1 + tools.MAX_MATCHES


def test_close_matches_leave_out_deleted_files(repo_agent):
    _write(repo_agent[1], "src/cart.py")
    _git(repo_agent[1], "add", "-A")
    (repo_agent[1] / "src" / "cart.py").unlink()

    assert _read(repo_agent, "cart.py") == (
        "ERROR: no file 'cart.py'. Call the list tool to see what exists"
    )


def test_a_mistyped_path_without_a_repo_gets_only_the_hint(agent):
    _write(agent[1], "src/cart.py")

    assert (
        _read(agent, "cart.py") == "ERROR: no file 'cart.py'. Call the list tool to see what exists"
    )


def test_list_files_shows_the_contents_of_a_nested_repo(repo_agent):
    _write(repo_agent[1], "vendor/dep/x.py")
    _git(repo_agent[1] / "vendor" / "dep", "init", "-q")

    assert _list(repo_agent, path="vendor") == "vendor/dep/"
    assert _list(repo_agent, path="vendor/dep") == "vendor/dep/x.py"
    assert _list(repo_agent, path="dep") == "ERROR: no folder 'dep'. Close matches:\nvendor/dep/"
    assert _read(repo_agent, "dep") == "ERROR: no file 'dep'. Call the list tool to see what exists"


def test_list_files_reports_a_folder_it_may_not_read(agent, monkeypatch):
    (agent[1] / "locked").mkdir()

    def refuse(folder):
        raise PermissionError(folder)

    monkeypatch.setattr(Path, "iterdir", refuse)

    assert _list(agent, path="locked") == "ERROR: may not read folder 'locked'"


def test_a_deleted_file_does_not_hide_a_similar_name(repo_agent):
    _write(repo_agent[1], "src/cart.py", "src/carts.py")
    _git(repo_agent[1], "add", "-A")
    (repo_agent[1] / "src" / "cart.py").unlink()

    assert _read(repo_agent, "cart.py") == (
        "ERROR: no file 'cart.py'. Close matches:\nsrc/carts.py"
    )


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows looks in the current folder")
def test_list_files_does_not_run_a_git_program_from_the_workspace(repo_agent, monkeypatch):
    folder = repo_agent[1]
    _write(folder, "a.py", "debug.log")
    shutil.copy(Path(os.environ["SYSTEMROOT"], "System32", "where.exe"), folder / "git.exe")
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)
    monkeypatch.chdir(folder)

    # The copied program fails, and a failing git would make debug.log visible.
    assert _list(repo_agent) == ".gitignore\na.py\ngit.exe"
