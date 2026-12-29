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
from dataclasses import asdict
from pathlib import Path
from typing import Any, cast

from openai import AsyncOpenAI
from openai.types.chat.chat_completion import Choice
from temporalio import activity

from harness import tools
from harness.git import run_git
from harness.project_instructions import (
    FILE_NAME,
    BadProjectInstructionsError,
    read_project_instructions,
)
from harness.prompts import TOOLS
from harness.settings import Settings
from harness.usage import ModelReply, Usage, parse_cost

READ_GRACE_SECONDS = 5
# Below the 30 seconds a file activity may take, so a slow git still gives a listing.
GIT_TIMEOUT_SECONDS = 15
COST_HEADER = "x-litellm-response-cost"
logger = logging.getLogger(__name__)


def _run_id() -> str:
    """The run this activity belongs to, or "-" when it is called outside Temporal."""
    return activity.info().workflow_id or "-" if activity.in_activity() else "-"


def _message_text(choice: Choice) -> str:
    """The text of a reply. local-qwen3.5 often puts its final answer in the reasoning field.

    The reasoning counts only when the model finished and asked for no tool: otherwise it is an
    unfinished thought, not an answer.
    """
    message = choice.message
    if (message.content or "").strip() or message.tool_calls or choice.finish_reason != "stop":
        return message.content or ""
    reasoning = getattr(message, "reasoning_content", None)  # LiteLLM's field, not OpenAI's
    if not isinstance(reasoning, str) or not reasoning.strip():
        return ""
    logger.info("%s content is empty, answer taken from the reasoning", _run_id())
    return reasoning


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


def _git_files(workspace: Path) -> list[str]:
    """Tracked and untracked files that git does not ignore. Empty when git cannot answer."""
    options = ("-z", "--cached", "--others", "--exclude-standard")
    try:
        output = run_git(workspace, "ls-files", *options, timeout=GIT_TIMEOUT_SECONDS)
    except (OSError, subprocess.SubprocessError) as error:
        logger.info("%s git cannot list the workspace: %s", _run_id(), type(error).__name__)
        return []
    return [name for name in output.decode("utf-8", errors="replace").split("\0") if name]


async def _error_text(workspace: Path, error: ValueError) -> str:
    """The text the model reads for a tool error, with close matches for a missing path."""
    if not isinstance(error, tools.MissingPathError):
        return f"ERROR: {error}"
    git_files = await asyncio.to_thread(_git_files, workspace)
    text = await asyncio.to_thread(tools.missing_path_text, workspace, error, git_files)
    return f"ERROR: {text}"


class Activities:
    """The activities. The worker registers the bound methods of one instance."""

    def __init__(
        self, settings: Settings, command_timeout: float = tools.COMMAND_TIMEOUT_SECONDS
    ) -> None:
        self._settings = settings
        self._command_timeout = command_timeout

    @activity.defn
    async def call_llm(self, model: str, messages: list[dict[str, Any]]) -> ModelReply:
        beat = asyncio.create_task(_heartbeat())

        try:
            async with AsyncOpenAI(
                base_url=self._settings.base_url,
                api_key=self._settings.api_key,
                max_retries=0,  # Temporal does the retrying
                timeout=290,
            ) as client:
                started = time.monotonic()
                response = await client.chat.completions.with_raw_response.create(
                    model=model, messages=cast(Any, messages), tools=cast(Any, TOOLS)
                )
        finally:
            beat.cancel()
        model_seconds = time.monotonic() - started
        completion = response.parse()
        usage = completion.usage
        logger.info(
            "%s %s: %.0fs, in=%s, out=%s",
            _run_id(),
            model,
            model_seconds,
            usage.prompt_tokens if usage else "?",
            usage.completion_tokens if usage else "?",
        )
        choice = completion.choices[0]
        message = choice.message
        result: dict[str, Any] = {"role": "assistant", "content": _message_text(choice)}
        if message.tool_calls:
            result["tool_calls"] = [c.model_dump() for c in message.tool_calls]
        return ModelReply(
            message=result,
            usage=Usage(
                tokens_in=usage.prompt_tokens if usage else None,
                tokens_out=usage.completion_tokens if usage else None,
                model_seconds=model_seconds,
                tool_seconds=0.0,
                cost=parse_cost(response.headers.get(COST_HEADER)),
            ),
        )

    @activity.defn
    async def load_project_instructions(self, workspace: str) -> dict[str, str]:
        """The "text" of AGENTS.md, empty when it is missing or blank, or an "error" for the user.

        An unusable file is a result and not a failure, so the user gets a message, not a traceback.
        """
        try:
            text = read_project_instructions(Path(workspace))
        except BadProjectInstructionsError as error:
            return {"error": str(error)}
        if text:
            logger.info("%s loaded %s (%d characters)", _run_id(), FILE_NAME, len(text))
        return {"text": text}

    # ValueError becomes text for the model. Other errors are retried by Temporal.
    @activity.defn
    async def list_files(self, workspace: str, path: str) -> str:
        git_files = await asyncio.to_thread(_git_files, Path(workspace))
        try:
            return tools.list_folder(Path(workspace), path, git_files)
        except ValueError as error:
            return await _error_text(Path(workspace), error)

    @activity.defn
    async def read_file(
        self, workspace: str, path: str, offset: int = 1, limit: int | None = None
    ) -> str:
        try:
            return tools.read_file(Path(workspace), path, offset, limit)
        except ValueError as error:
            return await _error_text(Path(workspace), error)

    # The prepare activities return a PreparedChange as a dict, or only an "error".
    @activity.defn
    async def prepare_edit(
        self, workspace: str, path: str, old_text: str, new_text: str
    ) -> dict[str, str]:
        try:
            return asdict(tools.prepare_edit(Path(workspace), path, old_text, new_text))
        except ValueError as error:
            return {"error": await _error_text(Path(workspace), error)}

    @activity.defn
    async def prepare_write(
        self, workspace: str, path: str, content: str, may_overwrite: bool
    ) -> dict[str, str]:
        try:
            return asdict(
                tools.prepare_write(Path(workspace), path, content, may_overwrite=may_overwrite)
            )
        except ValueError as error:
            return {"error": await _error_text(Path(workspace), error)}

    @activity.defn
    async def write_file(
        self, workspace: str, path: str, content: str, original_state: str, action: str
    ) -> str:
        try:
            tools.write_file(Path(workspace), path, content, original_state)
        except ValueError as error:
            return await _error_text(Path(workspace), error)
        return f"OK: {action} {path}"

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
            self.load_project_instructions,
            self.call_llm,
            self.list_files,
            self.read_file,
            self.prepare_edit,
            self.prepare_write,
            self.write_file,
            self.run_command,
        ]
