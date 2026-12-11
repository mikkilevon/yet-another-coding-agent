"""Everything that touches the outside world."""
import asyncio
import contextlib
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from openai import AsyncOpenAI
from temporalio import activity

import tools
from settings import Settings


def _function(name: str, description: str, *params: str) -> dict:
    return {"type": "function", "function": {
        "name": name,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": {p: {"type": "string"} for p in params},
            "required": list(params),
        },
    }}


TOOLS = [
    _function("list_files", "List all files in the project."),
    _function("read_file", "Read a file. Path is relative to the project root.", "path"),
    _function("edit_file", "Replace text old_text, which must occur exactly once, with new_text, on file at path.",
              "path", "old_text", "new_text"),
    _function("run_command",
              "Run one shell command in the project folder and return its exit code and output. "
              "The shell is PowerShell on Windows and sh elsewhere. The user must approve each "
              "command. To check your work, find the project's test command in its README or "
              "AGENTS.md. Give a one-sentence reason for the command.",
              "command", "reason"),
]


READ_GRACE_SECONDS = 5


async def _heartbeat() -> None:
    while True:
        activity.heartbeat()
        await asyncio.sleep(3)


async def _copy(stream: asyncio.StreamReader, sink: bytearray) -> None:
    """Copy output as it arrives, so the part before a timeout is kept."""
    while chunk := await stream.read(4096):
        sink.extend(chunk)


def _group_options() -> dict:
    """Start the shell in its own process group, so a timeout can stop everything it started."""
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def _kill_tree(process: asyncio.subprocess.Process) -> None:
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)],
                       capture_output=True, check=False)
        return
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)


async def _run_shell(workspace: Path, command: str, timeout: float) -> tuple[int | None, str, bool]:
    """Run a command line in the workspace. Return the exit code, the output and whether it timed out."""
    process = await asyncio.create_subprocess_exec(
        *tools.shell_argv(command, sys.platform),
        cwd=workspace,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        **_group_options(),
    )
    output = bytearray()
    reader = asyncio.create_task(_copy(process.stdout, output))
    timed_out = False
    try:
        await asyncio.wait_for(process.wait(), timeout)
    except asyncio.TimeoutError:
        timed_out = True
        _kill_tree(process)
        await process.wait()
    with contextlib.suppress(asyncio.TimeoutError):
        await asyncio.wait_for(reader, READ_GRACE_SECONDS)
    exit_code = None if timed_out else process.returncode
    return exit_code, output.decode("utf-8", errors="replace"), timed_out


class Activities:
    """The activities, built from settings. The worker registers the bound methods of one instance."""

    def __init__(self, settings: Settings,
                 command_timeout: float = tools.COMMAND_TIMEOUT_SECONDS) -> None:
        self._settings = settings
        self._command_timeout = command_timeout

    @activity.defn
    async def call_llm(self, model: str, messages: list[dict]) -> dict:
        beat = asyncio.create_task(_heartbeat())

        try:
            async with AsyncOpenAI(
                base_url=self._settings.base_url,
                api_key=self._settings.api_key,
                max_retries=0,  # Temporal does the retrying
                timeout=290,
            ) as client:
                started = time.monotonic()
                response = await client.chat.completions.create(
                    model=model, messages=messages, tools=TOOLS
                )
        finally:
            beat.cancel()
        usage = response.usage
        print(f"{model}: {time.monotonic() - started:.0f}s, "
              f"in={usage.prompt_tokens if usage else '?'}, "
              f"out={usage.completion_tokens if usage else '?'}", flush=True)
        message = response.choices[0].message
        result = {"role": "assistant", "content": message.content or ""}
        if message.tool_calls:
            result["tool_calls"] = [c.model_dump() for c in message.tool_calls]
        return result

    # ValueError becomes text for the model. Other errors are retried by Temporal.
    @activity.defn
    async def list_files(self, workspace: str) -> str:
        return tools.list_files(Path(workspace))

    @activity.defn
    async def read_file(self, workspace: str, path: str) -> str:
        try:
            return tools.read_file(Path(workspace), path)
        except ValueError as error:
            return f"ERROR: {error}"

    @activity.defn
    async def prepare_edit(self, workspace: str, path: str, old_text: str, new_text: str) -> dict:
        try:
            return {"content": tools.prepare_edit(Path(workspace), path, old_text, new_text)}
        except ValueError as error:
            return {"error": f"ERROR: {error}"}

    @activity.defn
    async def write_file(self, workspace: str, path: str, content: str) -> str:
        tools.write_file(Path(workspace), path, content)
        return f"OK: edited {path}"

    @activity.defn
    async def run_command(self, workspace: str, command: str) -> str:
        beat = asyncio.create_task(_heartbeat())
        try:
            exit_code, output, timed_out = await _run_shell(
                Path(workspace), command, self._command_timeout
            )
        finally:
            beat.cancel()
        return tools.format_command_result(exit_code, output, timed_out)

    def all(self) -> list[Callable]:
        return [self.call_llm, self.list_files, self.read_file, self.prepare_edit,
                self.write_file, self.run_command]
