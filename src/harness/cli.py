"""`agent`: run the agent on a task in the folder it is started in.

The CLI starts its own Temporal worker for the run, so commands run here, in this folder and
with this shell's environment. See docs/adr/0002-worker-runs-inside-the-cli.md.
"""

import argparse
import asyncio
import hashlib
import subprocess
import sys
import threading
from collections.abc import Awaitable, Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

from temporalio.client import (
    Client,
    WorkflowExecutionStatus,
    WorkflowHandle,
    WorkflowUpdateFailedError,
)
from temporalio.common import WorkflowIDConflictPolicy
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError, RPCStatusCode
from temporalio.worker import Worker

from harness import activities
from harness.approval import Answer, parse_answer
from harness.git import run_git
from harness.logs import show_harness_logs
from harness.settings import load_settings
from harness.usage import Usage, usage_line
from harness.workflows import CodingAgent, PendingCommand, RunInput

POLL_SECONDS = 0.5
ANSWER_PROMPT = "Run it? y = once, n = reject (n <reason> to say why), a = always for this run: "
ReadLine = Callable[[str], Awaitable[str]]
RunHandle = WorkflowHandle[CodingAgent, dict[str, Any]]


class RunCancelled(Exception):
    """The user interrupted the run at the approval prompt."""


def git(folder: Path, *args: str) -> str:
    return run_git(folder, *args).decode("utf-8", errors="replace")


def check_workspace(workspace: Path) -> None:
    try:
        dirty = git(workspace, "status", "--porcelain")
    except subprocess.CalledProcessError:
        sys.exit("Not a git repository")
    except FileNotFoundError as error:
        sys.exit(str(error))
    if dirty:
        sys.exit("Commit or stash your changes first")


def workflow_id_for(workspace: Path) -> str:
    """One run per folder: the same folder always gives the same id, and so the same task queue."""
    digest = hashlib.sha256(str(workspace.resolve()).encode("utf-8")).hexdigest()
    return f"agent-{digest[:12]}"


def prompt_text(pending: PendingCommand, workspace: Path) -> str:
    return f"\nCommand: {pending.command}\nWorkspace: {workspace}\nReason: {pending.reason}"


async def read_line(prompt: str) -> str:
    """Read one line on a daemon thread, so a Ctrl+C here does not wait for the thread to finish."""
    loop = asyncio.get_running_loop()
    future: asyncio.Future[str] = loop.create_future()

    def resolve(result: str, error: BaseException | None) -> None:
        if future.done():
            return
        if error is not None:
            future.set_exception(error)
        else:
            future.set_result(result)

    def read() -> None:
        try:
            line = input(prompt)
        except EOFError, KeyboardInterrupt:
            # Raised as EOFError: a KeyboardInterrupt cannot end a task.
            loop.call_soon_threadsafe(resolve, "", EOFError())
        else:
            loop.call_soon_threadsafe(resolve, line, None)

    threading.Thread(target=read, daemon=True).start()
    return await future


async def ask_user(read: ReadLine, pending: PendingCommand, workspace: Path) -> Answer:
    print(prompt_text(pending, workspace))
    while True:
        answer = parse_answer(await read(ANSWER_PROMPT))
        if answer is not None:
            return answer
        print("Answer y, n [reason] or a.")


def ask_yes_no(prompt: str) -> bool:
    while True:
        answer = input(prompt).strip().lower()
        if answer in ("y", "n"):
            return answer == "y"
        print("Answer y or n.")


async def _answer(
    handle: RunHandle, pending: PendingCommand, read: ReadLine, workspace: Path
) -> None:
    try:
        answer = await ask_user(read, pending, workspace)
    except (EOFError, asyncio.CancelledError) as error:
        with suppress(WorkflowUpdateFailedError):
            await handle.execute_update(CodingAgent.answer_command, args=[pending.call_id, "n", ""])
        await handle.cancel()
        raise RunCancelled from error
    await handle.execute_update(
        CodingAgent.answer_command, args=[pending.call_id, answer.decision, answer.reason]
    )


async def follow(handle: RunHandle, read: ReadLine, workspace: Path) -> dict[str, Any]:
    """Wait for the run to finish, answering each pending command once."""
    result = asyncio.ensure_future(handle.result())
    answered: str | None = None
    while True:
        done, _ = await asyncio.wait({result}, timeout=POLL_SECONDS)
        if done:
            return result.result()
        pending = await handle.query(CodingAgent.pending_command)
        if pending is not None and pending.call_id != answered:
            await _answer(handle, pending, read, workspace)
            answered = pending.call_id


async def find_running(client: Client, workflow_id: str) -> RunHandle | None:
    handle = client.get_workflow_handle(workflow_id)
    try:
        description = await handle.describe()
    except RPCError as error:
        if error.status == RPCStatusCode.NOT_FOUND:
            return None
        raise
    return handle if description.status == WorkflowExecutionStatus.RUNNING else None


async def start_run(
    client: Client, workspace: Path, workflow_id: str, model: str, task: str
) -> RunHandle:
    try:
        return await client.start_workflow(
            CodingAgent.run,
            RunInput(workspace=str(workspace), model=model, task=task, approval_policy="ask"),
            id=workflow_id,
            task_queue=workflow_id,
            id_conflict_policy=WorkflowIDConflictPolicy.FAIL,
        )
    except WorkflowAlreadyStartedError:
        sys.exit("Another run started in this folder just now. Run agent again to follow it.")


async def run_cli() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("task")
    parser.add_argument("--model", default="local-qwen3.5")
    args = parser.parse_args()
    workspace = Path.cwd()
    workflow_id = workflow_id_for(workspace)

    settings = load_settings()
    client = await Client.connect(settings.temporal_address, namespace=settings.temporal_namespace)
    handle = await find_running(client, workflow_id)
    if handle is not None:
        if not ask_yes_no("Resume the unfinished run in this folder? [y/n] "):
            sys.exit(
                f"Run {workflow_id} is still open. To end it: "
                f"temporal workflow terminate --workflow-id {workflow_id}"
            )
    else:
        check_workspace(workspace)
        handle = await start_run(client, workspace, workflow_id, args.model, args.task)

    async with Worker(
        client,
        task_queue=workflow_id,
        workflows=[CodingAgent],
        activities=activities.Activities(settings).all(),
        max_concurrent_activities=1,
    ):
        try:
            result = await follow(handle, read_line, workspace)
        except RunCancelled:
            print("run cancelled")
            sys.exit(1)
    print(result["answer"])
    print(usage_line([Usage(**step) for step in result["usage_steps"]]))


def main() -> None:
    show_harness_logs()
    asyncio.run(run_cli())


if __name__ == "__main__":
    main()
