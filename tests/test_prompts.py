from evals.records import prompt_hash
from harness import prompts


def test_tool_schemas_name_the_file_and_command_tools():
    names = [tool["function"]["name"] for tool in prompts.TOOLS]

    assert names == ["list", "read", "edit", "write", "run_command"]


def test_tool_schemas_require_their_parameters():
    by_name = {tool["function"]["name"]: tool["function"]["parameters"] for tool in prompts.TOOLS}

    assert by_name["list"]["required"] == []
    assert by_name["list"]["properties"] == {"path": {"type": "string"}}
    assert by_name["read"]["required"] == ["path"]
    assert by_name["read"]["properties"] == {
        "path": {"type": "string"},
        "offset": {"type": "integer"},
        "limit": {"type": "integer"},
    }
    assert by_name["edit"]["required"] == ["path", "old_text", "new_text"]
    assert by_name["write"]["required"] == ["path", "content"]
    assert by_name["write"]["properties"]["overwrite"] == {"type": "boolean"}
    assert by_name["run_command"]["required"] == ["command", "reason"]


def test_run_command_description_names_only_windows_shell_on_windows():
    description = prompts.run_command_tool("win32")["function"]["description"]

    assert description.endswith("The shell is PowerShell.")


def test_run_command_description_names_only_sh_elsewhere():
    description = prompts.run_command_tool("linux")["function"]["description"]

    assert description.endswith("The shell is sh.")
    assert "PowerShell" not in description


def test_prompt_hash_matches_the_recorded_windows_batches():
    """A deliberate prompt or tool change updates this hash. Run the evals before and after it."""
    windows_tools = [*prompts.TOOLS[:-1], prompts.run_command_tool("win32")]

    assert prompt_hash(prompts.SYSTEM, windows_tools) == "4a2bcda31df4"
