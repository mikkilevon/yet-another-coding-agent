import asyncio
import sys
import time
from types import SimpleNamespace
from typing import ClassVar

import pytest

from harness import activities
from harness.settings import Settings
from harness.usage import Usage


def _settings() -> Settings:
    return Settings(
        base_url="http://litellm.test",
        api_key="test-key",
        temporal_address="localhost:7233",
        temporal_namespace="default",
    )


@pytest.fixture
def run_folder(tmp_path):
    """A temporary workspace folder for the activities."""
    return tmp_path


@pytest.fixture
def acts():
    return activities.Activities(_settings())


def test_list_files_lists_run_folder(run_folder, acts):
    (run_folder / "a.py").write_text("", encoding="utf-8")

    assert asyncio.run(acts.list_files(str(run_folder), "")) == "a.py"


def test_read_file_returns_content(run_folder, acts):
    (run_folder / "a.txt").write_text("hello", encoding="utf-8")

    assert asyncio.run(acts.read_file(str(run_folder), "a.txt")) == "hello"


def test_read_file_turns_value_error_into_text_for_the_model(run_folder, acts):
    result = asyncio.run(acts.read_file(str(run_folder), "missing.txt"))

    assert result.startswith("ERROR: no file 'missing.txt'")


def test_load_project_instructions_logs_the_size_and_not_the_text(run_folder, acts, caplog):
    caplog.set_level("INFO", logger="harness")
    (run_folder / "AGENTS.md").write_text("Use tabs.", encoding="utf-8")

    result = asyncio.run(acts.load_project_instructions(str(run_folder)))

    assert result == {"text": "Use tabs."}
    assert [record.getMessage() for record in caplog.records] == [
        "- loaded AGENTS.md (9 characters)"
    ]


@pytest.mark.parametrize("content", [None, "", " \n\t\n"])
def test_load_project_instructions_says_nothing_about_a_missing_or_blank_file(
    run_folder, acts, caplog, content
):
    caplog.set_level("INFO", logger="harness")
    if content is not None:
        (run_folder / "AGENTS.md").write_text(content, encoding="utf-8")

    assert asyncio.run(acts.load_project_instructions(str(run_folder))) == {"text": ""}
    assert caplog.records == []


def test_load_project_instructions_returns_an_unusable_file_as_an_error(run_folder, acts):
    (run_folder / "AGENTS.md").mkdir()

    result = asyncio.run(acts.load_project_instructions(str(run_folder)))

    assert list(result) == ["error"]
    assert result["error"].startswith("AGENTS.md cannot be used: it is not a file.")


def test_prepare_edit_returns_new_content_and_the_hash_of_the_original_bytes(run_folder, acts):
    (run_folder / "a.txt").write_bytes(b"one\r\ntwo")

    result = asyncio.run(acts.prepare_edit(str(run_folder), "a.txt", "two", "2"))

    assert result == {
        "content": "one\r\n2",
        "original_state": "29a776bb35efe730dabb1b1d3ad74dbf80cc3e9009e168241798ea73adca3dcf",
        "action": "edited",
    }


def test_prepare_edit_returns_error_text_when_old_text_is_not_unique(run_folder, acts):
    (run_folder / "a.txt").write_text("x x", encoding="utf-8")

    result = asyncio.run(acts.prepare_edit(str(run_folder), "a.txt", "x", "y"))

    assert result["error"].startswith("ERROR: old_text must match exactly once")


def test_file_activities_tell_the_model_that_a_path_is_blocked(run_folder, acts):
    (run_folder / ".env").write_text("SECRET=1", encoding="utf-8")

    read = asyncio.run(acts.read_file(str(run_folder), ".env"))
    edit = asyncio.run(acts.prepare_edit(str(run_folder), ".env", "SECRET=1", "x"))

    assert read.startswith("ERROR: the file tools may not open '.env'")
    assert edit == {"error": read}
    write = asyncio.run(acts.prepare_write(str(run_folder), ".env", "x", True))
    assert write == {"error": read}


def test_write_file_reports_ok_also_when_temporal_repeats_it(run_folder, acts):
    (run_folder / "a.txt").write_text("old", encoding="utf-8")

    plan = asyncio.run(acts.prepare_edit(str(run_folder), "a.txt", "old", "new"))

    write = (str(run_folder), "a.txt", *plan.values())
    results = [asyncio.run(acts.write_file(*write)) for _ in range(2)]

    assert results == ["OK: edited a.txt"] * 2
    assert (run_folder / "a.txt").read_text(encoding="utf-8") == "new"


def test_a_repeated_create_reports_ok(run_folder, acts):
    plan = asyncio.run(acts.prepare_write(str(run_folder), "new/a.txt", "text", False))

    write = (str(run_folder), "new/a.txt", *plan.values())
    results = [asyncio.run(acts.write_file(*write)) for _ in range(2)]

    assert results == ["OK: created new/a.txt"] * 2
    assert (run_folder / "new" / "a.txt").read_text(encoding="utf-8") == "text"


def test_write_file_returns_its_refusals_as_text_for_the_model(run_folder, acts):
    """An exception would make Temporal retry a write that can never succeed."""
    changed = asyncio.run(acts.write_file(str(run_folder), "gone.txt", "new", "hash", "edited"))
    outside = asyncio.run(
        acts.write_file(str(run_folder), "../escaped.txt", "bad", "hash", "edited")
    )

    assert changed.startswith("ERROR: 'gone.txt' was created, changed or deleted")
    assert outside.startswith("ERROR: '../escaped.txt' is outside the workspace")


def _say(text: str) -> str:
    """A shell command that prints text, in the shell the platform uses."""
    return f"Write-Output '{text}'" if sys.platform == "win32" else f"echo '{text}'"


@pytest.fixture
def no_heartbeat(monkeypatch):
    monkeypatch.setattr(activities.activity, "heartbeat", lambda *args, **kwargs: None)


def test_run_command_returns_exit_code_and_output(run_folder, acts, no_heartbeat):
    result = asyncio.run(acts.run_command(str(run_folder), _say("hello")))

    assert result == "exit code: 0\nhello"


def test_run_command_merges_stderr_into_the_output(run_folder, acts, no_heartbeat):
    command = "[Console]::Error.WriteLine('oops')" if sys.platform == "win32" else "echo oops 1>&2"

    result = asyncio.run(acts.run_command(str(run_folder), command))

    assert "oops" in result


def test_run_command_reports_a_non_zero_exit_code(run_folder, acts, no_heartbeat):
    command = "exit 3"

    result = asyncio.run(acts.run_command(str(run_folder), command))

    assert result == "exit code: 3"


def test_run_command_runs_in_the_workspace(run_folder, acts, no_heartbeat):
    command = "(Get-Location).Path" if sys.platform == "win32" else "pwd"

    result = asyncio.run(acts.run_command(str(run_folder), command))

    assert str(run_folder) in result


def test_run_command_trims_long_output_to_head_and_tail(run_folder, acts, no_heartbeat):
    command = (
        "Write-Output ('x' * 5000)"
        if sys.platform == "win32"
        else "head -c 5000 /dev/zero | tr '\\0' x"
    )

    result = asyncio.run(acts.run_command(str(run_folder), command))

    assert "chars cut ..." in result
    assert len(result) < 4100


def test_run_command_timeout_kills_the_child_processes_too(run_folder, no_heartbeat):
    """The grandchild would write a flag file after 2 s. The kill must stop it first."""
    flag = run_folder / "flag.txt"  # the command runs in run_folder, so the relative path matches
    if sys.platform == "win32":
        command = (
            "Start-Process powershell -NoNewWindow -ArgumentList '-NoProfile','-Command',"
            "'Start-Sleep -Seconds 2; Set-Content -Path flag.txt -Value x'; "
            "Start-Sleep -Seconds 30"
        )
    else:
        command = "(sleep 2; echo x > flag.txt) & sleep 30"
    short = activities.Activities(_settings(), command_timeout=1)

    started = time.monotonic()
    result = asyncio.run(short.run_command(str(run_folder), command))
    time.sleep(3)

    assert result.startswith("TIMED OUT after 120s")
    assert time.monotonic() - started < 25
    assert not flag.exists()


class _FakeToolCall:
    def __init__(self, data: dict) -> None:
        self._data = data

    def model_dump(self) -> dict:
        return self._data


class _FakeClient:
    """Stands in for AsyncOpenAI: records the kwargs and returns a canned reply or raises."""

    created: ClassVar[list[dict]] = []

    def __init__(self, reply, **kwargs) -> None:
        self.kwargs = kwargs
        self.reply = reply
        _FakeClient.created.append(kwargs)
        raw = SimpleNamespace(create=self._create)
        self.chat = SimpleNamespace(completions=SimpleNamespace(with_raw_response=raw))

    async def _create(self, **kwargs):
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return None


def _reply(
    content="", tool_calls=None, usage=True, headers=None, finish_reason="stop", **extra_fields
):
    message = SimpleNamespace(content=content, tool_calls=tool_calls, **extra_fields)
    completion = SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason=finish_reason)],
        usage=SimpleNamespace(prompt_tokens=3, completion_tokens=2) if usage else None,
    )
    return SimpleNamespace(headers=headers or {}, parse=lambda: completion)


def _activities() -> activities.Activities:
    return activities.Activities(_settings())


@pytest.fixture
def llm(monkeypatch):
    """Install a fake LLM client and silence heartbeats, which need a Temporal activity context."""
    monkeypatch.setattr(activities.activity, "heartbeat", lambda *args, **kwargs: None)
    _FakeClient.created = []
    state = {"reply": _reply()}

    def factory(**kwargs):
        return _FakeClient(state["reply"], **kwargs)

    monkeypatch.setattr(activities, "AsyncOpenAI", factory)
    return state


def test_call_llm_returns_plain_assistant_message(llm, caplog):
    caplog.set_level("INFO", logger="harness")
    llm["reply"] = _reply(content="done")

    result = asyncio.run(
        _activities().call_llm("local-qwen3.5", [{"role": "user", "content": "hi"}])
    )

    assert result.message == {"role": "assistant", "content": "done"}
    assert "local-qwen3.5" in caplog.text


def test_call_llm_returns_tool_calls_as_dicts(llm):
    call = _FakeToolCall(
        {"id": "c1", "type": "function", "function": {"name": "list", "arguments": "{}"}}
    )
    llm["reply"] = _reply(tool_calls=[call])

    result = asyncio.run(_activities().call_llm("m", []))

    assert result.message["tool_calls"] == [call.model_dump()]


@pytest.mark.parametrize("content", ["", None, " \n"])
def test_call_llm_reads_the_answer_from_the_reasoning_when_content_is_empty(llm, content, caplog):
    caplog.set_level("INFO", logger="harness")
    llm["reply"] = _reply(content=content, reasoning_content="I changed a.py.")

    result = asyncio.run(_activities().call_llm("m", []))

    assert result.message == {"role": "assistant", "content": "I changed a.py."}
    assert "answer taken from the reasoning" in caplog.text
    assert "I changed a.py." not in caplog.text


def test_call_llm_keeps_the_content_when_there_is_reasoning_too(llm):
    llm["reply"] = _reply(content="done", reasoning_content="thinking")

    assert asyncio.run(_activities().call_llm("m", [])).message["content"] == "done"


def test_call_llm_does_not_read_a_cut_off_reasoning_as_the_answer(llm):
    llm["reply"] = _reply(finish_reason="length", reasoning_content="Thinking: 1.")

    assert asyncio.run(_activities().call_llm("m", [])).message["content"] == ""


def test_call_llm_does_not_read_the_reasoning_before_a_tool_call_as_the_answer(llm):
    call = _FakeToolCall({"id": "c1"})
    llm["reply"] = _reply(tool_calls=[call], reasoning_content="I should list the files.")

    assert asyncio.run(_activities().call_llm("m", [])).message["content"] == ""


@pytest.mark.parametrize("reasoning", [None, "", "  ", ["not text"]])
def test_call_llm_leaves_the_answer_empty_without_usable_reasoning(llm, reasoning):
    llm["reply"] = _reply(reasoning_content=reasoning)

    assert asyncio.run(_activities().call_llm("m", [])).message["content"] == ""


def test_call_llm_passes_endpoint_and_disables_client_retries(llm):
    asyncio.run(_activities().call_llm("m", []))

    assert _FakeClient.created[0]["base_url"] == "http://litellm.test"
    assert _FakeClient.created[0]["api_key"] == "test-key"
    assert _FakeClient.created[0]["max_retries"] == 0


def test_call_llm_handles_missing_usage(llm, caplog):
    caplog.set_level("INFO", logger="harness")
    llm["reply"] = _reply(content="ok", usage=False)

    result = asyncio.run(_activities().call_llm("m", []))

    assert result.message["content"] == "ok"
    assert result.usage.tokens_in is None
    assert result.usage.tokens_out is None
    assert "in=?, out=?" in caplog.text


def test_call_llm_returns_the_usage_of_the_call(llm, monkeypatch):
    clock = iter([10.0, 12.5])
    # Replaces the module's name only: the event loop reads the real clock.
    monkeypatch.setattr(activities, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    llm["reply"] = _reply(headers={"x-litellm-response-cost": "0.002"})

    result = asyncio.run(_activities().call_llm("m", []))

    assert result.usage == Usage(3, 2, 2.5, 0.0, 0.002)


@pytest.mark.parametrize(
    ("headers", "cost"),
    [({"x-litellm-response-cost": "0"}, 0.0), ({}, None), ({"x-litellm-response-cost": "?"}, None)],
)
def test_call_llm_tells_a_free_call_from_an_unknown_cost(llm, headers, cost):
    llm["reply"] = _reply(headers=headers)

    assert asyncio.run(_activities().call_llm("m", [])).usage.cost == cost


def test_call_llm_lets_api_errors_reach_temporal(llm):
    llm["reply"] = ConnectionError("litellm is down")

    with pytest.raises(ConnectionError, match="litellm is down"):
        asyncio.run(_activities().call_llm("m", []))
