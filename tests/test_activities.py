import asyncio
import sys
import time
from types import SimpleNamespace

import pytest

from harness import activities
from harness.settings import Settings


def _settings() -> Settings:
    return Settings(base_url="http://litellm.test", api_key="test-key",
                    temporal_address="localhost:7233", temporal_namespace="default")


@pytest.fixture
def run_folder(tmp_path):
    """A temporary workspace folder for the activities."""
    return tmp_path


@pytest.fixture
def acts():
    return activities.Activities(_settings())


def test_tool_schemas_name_the_file_and_command_tools():
    names = [tool["function"]["name"] for tool in activities.TOOLS]

    assert names == ["list_files", "read_file", "edit_file", "run_command"]


def test_tool_schemas_require_their_parameters():
    by_name = {tool["function"]["name"]: tool["function"]["parameters"] for tool in activities.TOOLS}

    assert by_name["list_files"]["required"] == []
    assert by_name["read_file"]["required"] == ["path"]
    assert by_name["edit_file"]["required"] == ["path", "old_text", "new_text"]
    assert by_name["run_command"]["required"] == ["command", "reason"]


def test_run_command_description_names_only_windows_shell_on_windows():
    description = activities.run_command_tool("win32")["function"]["description"]

    assert description.endswith("The shell is PowerShell.")


def test_run_command_description_names_only_sh_elsewhere():
    description = activities.run_command_tool("linux")["function"]["description"]

    assert description.endswith("The shell is sh.")
    assert "PowerShell" not in description


def test_list_files_lists_run_folder(run_folder, acts):
    (run_folder / "a.py").write_text("", encoding="utf-8")

    assert asyncio.run(acts.list_files(str(run_folder))) == "a.py"


def test_read_file_returns_content(run_folder, acts):
    (run_folder / "a.txt").write_text("hello", encoding="utf-8")

    assert asyncio.run(acts.read_file(str(run_folder), "a.txt")) == "hello"


def test_read_file_turns_value_error_into_text_for_the_model(run_folder, acts):
    result = asyncio.run(acts.read_file(str(run_folder), "missing.txt"))

    assert result.startswith("ERROR: no file 'missing.txt'")


def test_prepare_edit_returns_new_content(run_folder, acts):
    (run_folder / "a.txt").write_text("one two", encoding="utf-8")

    result = asyncio.run(acts.prepare_edit(str(run_folder), "a.txt", "two", "2"))

    assert result == {"content": "one 2"}


def test_prepare_edit_returns_error_text_when_old_text_is_not_unique(run_folder, acts):
    (run_folder / "a.txt").write_text("x x", encoding="utf-8")

    result = asyncio.run(acts.prepare_edit(str(run_folder), "a.txt", "x", "y"))

    assert result["error"].startswith("ERROR: old_text must match exactly once")


def test_write_file_writes_and_reports_ok(run_folder, acts):
    (run_folder / "a.txt").write_text("old", encoding="utf-8")

    result = asyncio.run(acts.write_file(str(run_folder), "a.txt", "new"))

    assert result == "OK: edited a.txt"
    assert (run_folder / "a.txt").read_text(encoding="utf-8") == "new"


def test_write_file_raises_for_path_outside_run(run_folder, acts):
    with pytest.raises(ValueError, match="outside the workspace"):
        asyncio.run(acts.write_file(str(run_folder), "../escaped.txt", "bad"))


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
    command = ("[Console]::Error.WriteLine('oops')" if sys.platform == "win32"
               else "echo oops 1>&2")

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
    command = ("Write-Output ('x' * 5000)" if sys.platform == "win32"
               else "head -c 5000 /dev/zero | tr '\\0' x")

    result = asyncio.run(acts.run_command(str(run_folder), command))

    assert "chars cut ..." in result
    assert len(result) < 4100


def test_run_command_timeout_kills_the_child_processes_too(run_folder, no_heartbeat):
    """The grandchild would write a flag file after 2 s. The kill must stop it first."""
    flag = run_folder / "flag.txt"  # the command runs in run_folder, so the relative path matches
    if sys.platform == "win32":
        command = ("Start-Process powershell -NoNewWindow -ArgumentList '-NoProfile','-Command',"
                   "'Start-Sleep -Seconds 2; Set-Content -Path flag.txt -Value x'; "
                   "Start-Sleep -Seconds 30")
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

    created: list[dict] = []

    def __init__(self, reply, **kwargs) -> None:
        self.kwargs = kwargs
        self.reply = reply
        _FakeClient.created.append(kwargs)
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs):
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return None


def _reply(content="", tool_calls=None, usage=True):
    message = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message)],
        usage=SimpleNamespace(prompt_tokens=3, completion_tokens=2) if usage else None,
    )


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


def test_call_llm_returns_plain_assistant_message(llm, capsys):
    llm["reply"] = _reply(content="done")

    result = asyncio.run(_activities().call_llm("local-qwen3.5", [{"role": "user", "content": "hi"}]))

    assert result == {"role": "assistant", "content": "done"}
    assert "tool_calls" not in result
    assert "local-qwen3.5" in capsys.readouterr().out


def test_call_llm_returns_tool_calls_as_dicts(llm):
    call = _FakeToolCall({"id": "c1", "type": "function", "function": {"name": "list_files", "arguments": "{}"}})
    llm["reply"] = _reply(tool_calls=[call])

    result = asyncio.run(_activities().call_llm("m", []))

    assert result["tool_calls"] == [call.model_dump()]


def test_call_llm_passes_endpoint_and_disables_client_retries(llm):
    asyncio.run(_activities().call_llm("m", []))

    assert _FakeClient.created[0]["base_url"] == "http://litellm.test"
    assert _FakeClient.created[0]["api_key"] == "test-key"
    assert _FakeClient.created[0]["max_retries"] == 0


def test_call_llm_handles_missing_usage(llm, capsys):
    llm["reply"] = _reply(content="ok", usage=False)

    result = asyncio.run(_activities().call_llm("m", []))

    assert result["content"] == "ok"
    assert "in=?, out=?" in capsys.readouterr().out


def test_call_llm_lets_api_errors_reach_temporal(llm):
    llm["reply"] = ConnectionError("litellm is down")

    with pytest.raises(ConnectionError, match="litellm is down"):
        asyncio.run(_activities().call_llm("m", []))
