"""The agent loop. Decisions only: no files, network or clock."""
import json
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    import activities

TASK_QUEUE = "milestone-2"
MAX_STEPS = 12
RETRY = RetryPolicy(maximum_attempts=3)
SYSTEM = (
    "You are a coding agent. Inspect the project with the tools, then fix the problem "
    "with edit_file. Do not change tests. You cannot run code. "
    "When finished, reply with a short summary and no tool call."
)


async def _file_activity(fn, *args):
    return await workflow.execute_activity(
        fn, args=list(args),
        start_to_close_timeout=timedelta(seconds=30), retry_policy=RETRY,
    )


@workflow.defn
class CodingAgent:
    @workflow.run
    async def run(self, run_id: str, model: str, task: str) -> dict:
        messages = [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": task},
        ]
        for step in range(1, MAX_STEPS + 1):
            reply = await workflow.execute_activity(
                activities.call_llm,
                args=[model, messages],
                start_to_close_timeout=timedelta(minutes=5),
                heartbeat_timeout=timedelta(seconds=15),
                retry_policy=RETRY,
            )
            messages.append(reply)
            if not reply.get("tool_calls"):
                return {"finished": True, "steps": step, "answer": reply["content"]}
            for call in reply["tool_calls"]:
                output = await self._run_tool(run_id, call["function"])
                messages.append(
                    {"role": "tool", "tool_call_id": call["id"], "content": output}
                )
        return {"finished": False, "steps": MAX_STEPS, "answer": "step limit reached"}

    async def _run_tool(self, run_id: str, function: dict) -> str:
        name = function["name"]
        try:
            args = json.loads(function["arguments"] or "{}")
            if not isinstance(args, dict) or not all(isinstance(v, str) for v in args.values()):
                raise ValueError("arguments must be an object with string values")
            if name == "list_files":
                return await _file_activity(activities.list_files, run_id)
            if name == "read_file":
                return await _file_activity(activities.read_file, run_id, args["path"])
            if name == "edit_file":
                path = args["path"]
                plan = await _file_activity(
                    activities.prepare_edit, run_id, path, args["old_text"], args["new_text"]
                )
                if "error" in plan:
                    return plan["error"]
                return await _file_activity(activities.write_file, run_id, path, plan["content"])
            return f"ERROR: unknown tool '{name}'"
        except (ValueError, KeyError) as error:
            return f"ERROR: invalid tool call: {error!r}"
