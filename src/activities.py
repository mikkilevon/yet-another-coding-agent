"""Everything that touches the outside world."""
import asyncio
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
]


async def _heartbeat() -> None:
    while True:
        activity.heartbeat()
        await asyncio.sleep(3)


class Activities:
    """The activities, built from settings. The worker registers the bound methods of one instance."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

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

    def all(self) -> list[Callable]:
        return [self.call_llm, self.list_files, self.read_file, self.prepare_edit, self.write_file]
