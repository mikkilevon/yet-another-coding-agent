"""The agent loop. Decisions only: no files, network or clock."""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any, cast

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from harness import activities, approval
    from harness.prompts import INTEGER_PARAMETERS, SYSTEM
    from harness.usage import Usage

TASK_QUEUE = "evals"
RETRY = RetryPolicy(maximum_attempts=3)
# A command may not be safe to repeat, so it is never retried.
# See docs/adr/0001-commands-need-approval.md.
COMMAND_RETRY = RetryPolicy(maximum_attempts=1)
NOT_FINISHED_TEXT = (
    "NOT FINISHED: the worker stopped while the command ran. It may have partly run."
)


@dataclass(frozen=True)
class RunInput:
    """Everything one run needs. max_steps None means no limit."""

    workspace: str
    model: str
    task: str
    approval_policy: str = "ask"
    allowed_commands: tuple[str, ...] = ()
    max_steps: int | None = None


RAN_PREFIXES = ("exit code:", "TIMED OUT")
ANSWERS = ("y", "n", "a")


@dataclass(frozen=True)
class PendingCommand:
    """A command waiting for the user's answer at the approval prompt."""

    call_id: str
    command: str
    reason: str


def _arguments(function: dict[str, Any]) -> dict[str, Any] | None:
    try:
        args = json.loads(function.get("arguments") or "{}")
    except ValueError:
        return None
    return args if isinstance(args, dict) else None


def _whole_number(name: str, value: object) -> int:
    """An integer argument. Small models send "90" for 90. A bool is an int in Python, not here."""
    is_digits = isinstance(value, str) and value.isascii() and value.isdecimal()
    is_integer = isinstance(value, int) and not isinstance(value, bool)
    number = int(cast(str | int, value)) if is_digits or is_integer else 0
    if number < 1:
        raise ValueError(f"{name} must be a whole number of at least 1, got {value!r}")
    return number


def _checked_arguments(tool_name: str, arguments: str) -> dict[str, Any]:
    """The arguments the model gave: strings, or integers where the tool's schema has them."""
    args = json.loads(arguments or "{}")
    if not isinstance(args, dict):
        raise ValueError("arguments must be an object with string values")
    integer_names = INTEGER_PARAMETERS.get(tool_name, set())
    checked: dict[str, Any] = {}
    for name, value in args.items():
        # Models send null for an optional argument they leave out.
        if value is None:
            continue
        if name in integer_names:
            checked[name] = _whole_number(name, value)
        elif isinstance(value, str):
            checked[name] = value
        else:
            raise ValueError("arguments must be an object with string values")
    return checked


def tool_call_record(function: dict[str, Any], output: str) -> dict[str, Any]:
    """Name, path and command of a call, and whether the command ran. Accepts bad arguments."""
    name = function.get("name")
    args = _arguments(function) or {}
    path = args.get("path")
    command = args.get("command")
    is_command = name == "run_command" and isinstance(command, str)
    return {
        "name": name,
        "path": path if isinstance(path, str) else None,
        "command": command if is_command else None,
        "ran": is_command and output.startswith(RAN_PREFIXES),
    }


async def _file_activity[T](fn: Callable[..., Awaitable[T]], *args: Any) -> T:  # noqa: ANN401 - forwarded to Temporal unchanged
    return await workflow.execute_activity(
        fn,
        args=list(args),
        start_to_close_timeout=timedelta(seconds=30),
        retry_policy=RETRY,
    )


@workflow.defn
class CodingAgent:
    def __init__(self) -> None:
        self._approval_policy = "ask"
        self._allowed_commands: tuple[str, ...] = ()
        self._always_approved: set[str] = set()
        self._pending: PendingCommand | None = None
        self._answer: approval.Answer | None = None
        self._approval_seconds = 0.0

    @workflow.run
    async def run(self, run_input: RunInput) -> dict[str, Any]:
        self._approval_policy = run_input.approval_policy
        self._allowed_commands = run_input.allowed_commands
        messages = [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": run_input.task},
        ]
        tool_calls: list[dict[str, Any]] = []
        usage_steps: list[Usage] = []
        step = 0
        while run_input.max_steps is None or step < run_input.max_steps:
            step += 1
            model_reply = await workflow.execute_activity(
                activities.Activities.call_llm,
                args=[run_input.model, messages],
                start_to_close_timeout=timedelta(minutes=5),
                heartbeat_timeout=timedelta(seconds=15),
                retry_policy=RETRY,
            )
            reply = model_reply.message
            messages.append(reply)
            if not reply.get("tool_calls"):
                usage_steps.append(model_reply.usage)
                return {
                    "stop_reason": "answered",
                    "steps": step,
                    "answer": reply["content"],
                    "tool_calls": tool_calls,
                    "usage_steps": usage_steps,
                }
            tools_started = workflow.time()
            self._approval_seconds = 0.0
            for call in reply["tool_calls"]:
                output = await self._run_tool(run_input.workspace, call)
                tool_calls.append(tool_call_record(call["function"], output))
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": output})
            tool_seconds = workflow.time() - tools_started - self._approval_seconds
            usage_steps.append(replace(model_reply.usage, tool_seconds=tool_seconds))
        return {
            "stop_reason": "step_limit",
            "steps": step,
            "answer": "step limit reached",
            "tool_calls": tool_calls,
            "usage_steps": usage_steps,
        }

    async def _execute_command(self, workspace: str, command: str) -> str:
        try:
            return await workflow.execute_activity(
                activities.Activities.run_command,
                args=[workspace, command],
                start_to_close_timeout=timedelta(seconds=150),
                heartbeat_timeout=timedelta(seconds=15),
                retry_policy=COMMAND_RETRY,
            )
        except ActivityError:
            return NOT_FINISHED_TEXT

    @workflow.query
    def pending_command(self) -> PendingCommand | None:
        return self._pending

    @workflow.update
    def answer_command(self, call_id: str, decision: str, reason: str) -> None:
        self._answer = approval.Answer(decision, reason)

    @answer_command.validator
    def _check_answer(self, call_id: str, decision: str, reason: str) -> None:
        if self._pending is None:
            raise ValueError("no command is waiting for an answer")
        if call_id != self._pending.call_id:
            raise ValueError(
                f"call_id {call_id!r} does not match the command waiting for an answer"
            )
        if decision not in ANSWERS:
            raise ValueError(f"decision must be 'y', 'n' or 'a', got {decision!r}")

    async def _ask(self, call_id: str, command: str, reason: str) -> approval.Answer:
        self._pending = PendingCommand(call_id, command, reason)
        self._answer = None
        asked = workflow.time()
        await workflow.wait_condition(lambda: self._answer is not None)
        self._approval_seconds += workflow.time() - asked
        answer = cast(approval.Answer, self._answer)
        self._pending = None
        self._answer = None
        return answer

    async def _run_command_tool(self, workspace: str, call_id: str, args: dict[str, Any]) -> str:
        command = args["command"]
        if self._approval_policy == "auto":
            approved, message = approval.auto_decision(command, self._allowed_commands)
            if not approved:
                return message
        elif command not in self._always_approved:
            answer = await self._ask(call_id, command, args["reason"])
            if answer.decision == "n":
                return approval.rejected_text(answer.reason)
            if answer.decision == "a":
                self._always_approved.add(command)
        return await self._execute_command(workspace, command)

    async def _run_tool(self, workspace: str, call: dict[str, Any]) -> str:
        function = call["function"]
        name = function["name"]
        try:
            args = _checked_arguments(name, function["arguments"])
            if name == "run_command":
                return await self._run_command_tool(workspace, call["id"], args)
            if name == "list":
                return await _file_activity(
                    activities.Activities.list_files, workspace, args.get("path", "")
                )
            if name == "read":
                return await _file_activity(
                    activities.Activities.read_file,
                    workspace,
                    args["path"],
                    args.get("offset", 1),
                    args.get("limit"),
                )
            if name == "edit":
                path = args["path"]
                plan = await _file_activity(
                    activities.Activities.prepare_edit,
                    workspace,
                    path,
                    args["old_text"],
                    args["new_text"],
                )
                if "error" in plan:
                    return plan["error"]
                return await _file_activity(
                    activities.Activities.write_file,
                    workspace,
                    path,
                    plan["content"],
                    plan["original_state"],
                )
            return f"ERROR: unknown tool '{name}'"
        except (ValueError, KeyError) as error:
            return f"ERROR: invalid tool call: {error!r}"
