"""Milestone 1: a one-tool agent loop on Temporal.

Run:  python milestone.py [model-alias] [runs]
Env:  LITELLM_BASE_URL, LITELLM_API_KEY (virtual key), TEMPORAL_ADDRESS (optional)
"""
import asyncio
import json
import os
import sys
import uuid
from datetime import timedelta
from pathlib import Path

from temporalio import activity, workflow
from temporalio.client import Client
from temporalio.common import RetryPolicy
from temporalio.worker import Worker

with workflow.unsafe.imports_passed_through():
    from openai import AsyncOpenAI

TASK_QUEUE = "milestone-1"
WORKSPACE = Path("workspace")
SECRET = "blue-otter-42"

TOOLS = [{
    "type": "function",
    "function": {
        "name": "read_file",
        "description": "Read a text file from the workspace.",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Relative path"}},
            "required": ["path"],
        },
    },
}]


@activity.defn
async def call_llm(model: str, messages: list[dict]) -> dict:
    # max_retries=0: Temporal is the only layer that retries.
    async with AsyncOpenAI(
        base_url=os.environ["LITELLM_BASE_URL"],
        api_key=os.environ["LITELLM_API_KEY"],
        max_retries=0,
        timeout=170,
    ) as client:
        response = await client.chat.completions.create(
            model=model, messages=messages, tools=TOOLS
        )
    message = response.choices[0].message
    result = {"role": "assistant", "content": message.content or ""}
    if message.tool_calls:
        result["tool_calls"] = [c.model_dump() for c in message.tool_calls]
    return result


@activity.defn
async def read_file(path: str) -> str:
    root = WORKSPACE.resolve()
    target = (root / path).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        files = [p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()]
        return f"ERROR: cannot read '{path}'. Available files: {files}. Use one of these exact paths."
    return target.read_text(encoding="utf-8")[:4000]


@workflow.defn
class AgentWorkflow:
    @workflow.run
    async def run(self, model: str, task: str) -> dict:
        messages = [{"role": "user", "content": task}]
        used_tool = False
        retry = RetryPolicy(maximum_attempts=3)

        for _ in range(5):  # step limit
            reply = await workflow.execute_activity(
                call_llm,
                args=[model, messages],
                start_to_close_timeout=timedelta(minutes=3),
                retry_policy=retry,
            )
            messages.append(reply)
            calls = reply.get("tool_calls")
            if not calls:
                return {"answer": reply["content"], "used_tool": used_tool}

            for call in calls:
                try:
                    name = call["function"]["name"]
                    args = json.loads(call["function"]["arguments"])
                    path = args["path"]
                    if name != "read_file" or not isinstance(path, str):
                        raise ValueError("unknown tool or wrong argument type")
                except (ValueError, KeyError, TypeError) as error:
                    output = f"ERROR: invalid tool call: {error}"
                else:
                    output = await workflow.execute_activity(
                        read_file,
                        path,
                        start_to_close_timeout=timedelta(seconds=10),
                        retry_policy=retry,
                    )
                    used_tool = used_tool or not output.startswith("ERROR:")
                messages.append(
                    {"role": "tool", "tool_call_id": call["id"], "content": output}
                )

        return {"answer": "step limit reached", "used_tool": used_tool}


async def main() -> None:
    from dotenv import load_dotenv  # imported here to stay out of the workflow sandbox

    load_dotenv(Path(__file__).parent.parent / ".env")
    model = sys.argv[1] if len(sys.argv) > 1 else "local-coder"
    runs = int(sys.argv[2]) if len(sys.argv) > 2 else 20

    WORKSPACE.mkdir(exist_ok=True)
    (WORKSPACE / "notes.txt").write_text(f"The code word is {SECRET}.\n", encoding="utf-8")

    client = await Client.connect(os.getenv("TEMPORAL_ADDRESS", "localhost:7233"))
    passed = 0
    async with Worker(
        client,
        task_queue=TASK_QUEUE,
        workflows=[AgentWorkflow],
        activities=[call_llm, read_file],
        max_concurrent_activities=1,  # one GPU, one request at a time
    ):
        if runs == 0:  # worker only: finishes workflows left over from a killed run
            print("Worker running, Ctrl+C to stop")
            await asyncio.Future()
        for i in range(1, runs + 1):
            try:
                result = await client.execute_workflow(
                    AgentWorkflow.run,
                    args=[model, "What is the code word in notes.txt? Use the tool."],
                    id=f"m1-{uuid.uuid4()}",
                    task_queue=TASK_QUEUE,
                )
                ok = result["used_tool"] and SECRET in result["answer"]
                detail = result["answer"][:100]
            except Exception as error:
                ok, detail = False, repr(error.__cause__ or error)
            passed += ok
            print(f"{i:2}: {'PASS' if ok else 'FAIL'}  {detail!r}")
    print(f"{model}: {passed}/{runs}")


if __name__ == "__main__":
    asyncio.run(main())