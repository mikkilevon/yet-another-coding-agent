"""Everything that touches the outside world."""

import asyncio
import contextlib
import logging
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from openai import AsyncOpenAI
from temporalio import activity

from harness import tools
from harness.prompts import TOOLS
from harness.settings import Settings

READ_GRACE_SECONDS = 5
logger = logging.getLogger(__name__)


def _run_id() -> str:
    """The run this activity belongs to, or "-" when it is called outside Temporal."""
    return activity.info().workflow_id or "-" if activity.in_activity() else "-"


async def _heartbeat() -> None:
    while True:
        activity.heartbeat()
        await asyncio.sleep(3)


async def _copy(stream: asyncio.StreamReader, sink: bytearray) -> None:
    """Copy output as it arrives, so the part before a timeout is kept."""
    while chunk := await stream.read(4096):
        sink.extend(chunk)


def _group_options() -> dict[str, Any]:
    """Start the shell in its own process group, so a timeout can stop everything it started."""
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def _kill_tree(process: asyncio.subprocess.Process) -> None:
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False
        )
        return
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)


async def _run_shell(
    workspace: Path, command: str, limit_seconds: float
) -> tuple[int | None, str, bool]:
    """Run a command line. Return the exit code, the output and whether it timed out."""
    process = await asyncio.create_subprocess_exec(
        *tools.shell_argv(command, sys.platform),
        cwd=workspace,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        **_group_options(),
    )
    output = bytearray()
    reader = asyncio.create_task(_copy(cast(asyncio.StreamReader, process.stdout), output))
    timed_out = False
    try:
        await asyncio.wait_for(process.wait(), limit_seconds)
    except TimeoutError:
        timed_out = True
        _kill_tree(process)
        await process.wait()
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(reader, READ_GRACE_SECONDS)
    exit_code = None if timed_out else process.returncode
    return exit_code, output.decode("utf-8", errors="replace"), timed_out


class Activities:
    """The activities. The worker registers the bound methods of one instance."""

    def __init__(
        self, settings: Settings, command_timeout: float = tools.COMMAND_TIMEOUT_SECONDS
    ) -> None:
        self._settings = settings
        self._command_timeout = command_timeout

    @activity.defn
    async def call_llm(self, model: str, messages: list[dict[str, Any]]) -> dict[str, Any]:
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
                    model=model, messages=cast(Any, messages), tools=cast(Any, TOOLS)
                )
        finally:
            beat.cancel()
        usage = response.usage
        logger.info(
            "%s %s: %.0fs, in=%s, out=%s",
            _run_id(),
            model,
            time.monotonic() - started,
            usage.prompt_tokens if usage else "?",
            usage.completion_tokens if usage else "?",
        )
        message = response.choices[0].message
        result: dict[str, Any] = {"role": "assistant", "content": message.content or ""}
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
    async def prepare_edit(
        self, workspace: str, path: str, old_text: str, new_text: str
    ) -> dict[str, str]:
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

    def all(self) -> list[Callable[..., Any]]:
        return [
            self.call_llm,
            self.list_files,
            self.read_file,
            self.prepare_edit,
            self.write_file,
            self.run_command,
        ]
