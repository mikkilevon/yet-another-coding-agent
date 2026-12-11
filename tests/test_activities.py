import asyncio
from types import SimpleNamespace

import pytest

import activities


@pytest.fixture
def run_folder(tmp_path, monkeypatch):
    """Point the activities at a temporary runs folder and return one run's folder."""
    monkeypatch.setattr(activities, "RUNS", tmp_path)
    folder = tmp_path / "run1"
    folder.mkdir()
    return folder


def test_tool_schemas_name_the_three_file_tools():
    names = [tool["function"]["name"] for tool in activities.TOOLS]

    assert names == ["list_files", "read_file", "edit_file"]


def test_tool_schemas_require_their_parameters():
    by_name = {tool["function"]["name"]: tool["function"]["parameters"] for tool in activities.TOOLS}

    assert by_name["list_files"]["required"] == []
    assert by_name["read_file"]["required"] == ["path"]
    assert by_name["edit_file"]["required"] == ["path", "old_text", "new_text"]


def test_list_files_lists_run_folder(run_folder):
    (run_folder / "a.py").write_text("", encoding="utf-8")

    assert asyncio.run(activities.list_files("run1")) == "a.py"


def test_read_file_returns_content(run_folder):
    (run_folder / "a.txt").write_text("hello", encoding="utf-8")

    assert asyncio.run(activities.read_file("run1", "a.txt")) == "hello"


def test_read_file_turns_value_error_into_text_for_the_model(run_folder):
    result = asyncio.run(activities.read_file("run1", "missing.txt"))

    assert result.startswith("ERROR: no file 'missing.txt'")


def test_prepare_edit_returns_new_content(run_folder):
    (run_folder / "a.txt").write_text("one two", encoding="utf-8")

    result = asyncio.run(activities.prepare_edit("run1", "a.txt", "two", "2"))

    assert result == {"content": "one 2"}


def test_prepare_edit_returns_error_text_when_old_text_is_not_unique(run_folder):
    (run_folder / "a.txt").write_text("x x", encoding="utf-8")

    result = asyncio.run(activities.prepare_edit("run1", "a.txt", "x", "y"))

    assert result["error"].startswith("ERROR: old_text must match exactly once")


def test_write_file_writes_and_reports_ok(run_folder):
    (run_folder / "a.txt").write_text("old", encoding="utf-8")

    result = asyncio.run(activities.write_file("run1", "a.txt", "new"))

    assert result == "OK: edited a.txt"
    assert (run_folder / "a.txt").read_text(encoding="utf-8") == "new"


def test_write_file_raises_for_path_outside_run(run_folder):
    with pytest.raises(ValueError, match="outside the workspace"):
        asyncio.run(activities.write_file("run1", "../escaped.txt", "bad"))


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


@pytest.fixture
def llm(monkeypatch):
    """Install a fake LLM client and silence heartbeats, which need a Temporal activity context."""
    monkeypatch.setenv("LITELLM_BASE_URL", "http://litellm.test")
    monkeypatch.setenv("LITELLM_API_KEY", "test-key")
    monkeypatch.setattr(activities.activity, "heartbeat", lambda *args, **kwargs: None)
    _FakeClient.created = []
    state = {"reply": _reply()}

    def factory(**kwargs):
        return _FakeClient(state["reply"], **kwargs)

    monkeypatch.setattr(activities, "AsyncOpenAI", factory)
    return state


def test_call_llm_returns_plain_assistant_message(llm, capsys):
    llm["reply"] = _reply(content="done")

    result = asyncio.run(activities.call_llm("local-qwen3.5", [{"role": "user", "content": "hi"}]))

    assert result == {"role": "assistant", "content": "done"}
    assert "tool_calls" not in result
    assert "local-qwen3.5" in capsys.readouterr().out


def test_call_llm_returns_tool_calls_as_dicts(llm):
    call = _FakeToolCall({"id": "c1", "type": "function", "function": {"name": "list_files", "arguments": "{}"}})
    llm["reply"] = _reply(tool_calls=[call])

    result = asyncio.run(activities.call_llm("m", []))

    assert result["tool_calls"] == [call.model_dump()]


def test_call_llm_passes_endpoint_and_disables_client_retries(llm):
    asyncio.run(activities.call_llm("m", []))

    assert _FakeClient.created[0]["base_url"] == "http://litellm.test"
    assert _FakeClient.created[0]["api_key"] == "test-key"
    assert _FakeClient.created[0]["max_retries"] == 0


def test_call_llm_handles_missing_usage(llm, capsys):
    llm["reply"] = _reply(content="ok", usage=False)

    result = asyncio.run(activities.call_llm("m", []))

    assert result["content"] == "ok"
    assert "in=?, out=?" in capsys.readouterr().out


def test_call_llm_raises_when_endpoint_is_not_configured(llm, monkeypatch):
    monkeypatch.delenv("LITELLM_BASE_URL")

    with pytest.raises(KeyError, match="LITELLM_BASE_URL"):
        asyncio.run(activities.call_llm("m", []))


def test_call_llm_lets_api_errors_reach_temporal(llm):
    llm["reply"] = ConnectionError("litellm is down")

    with pytest.raises(ConnectionError, match="litellm is down"):
        asyncio.run(activities.call_llm("m", []))
