"""Runs the agent's workflows and activities. Start it once and leave it running.

The CLI (src/cli.py) only starts workflows. Nothing runs until this worker is up.
"""
import asyncio
import os
from pathlib import Path

from dotenv import load_dotenv
from temporalio.client import Client
from temporalio.worker import Worker

import activities
from workflows import TASK_QUEUE, CodingAgent


async def main() -> None:
    load_dotenv(Path(__file__).parent.parent / ".env")
    client = await Client.connect(
        os.getenv("TEMPORAL_ADDRESS", "localhost:7233"),
        namespace=os.getenv("TEMPORAL_NAMESPACE", "default"),
    )
    print("Worker running, Ctrl+C to stop")
    await Worker(
        client,
        task_queue=TASK_QUEUE,
        workflows=[CodingAgent],
        activities=activities.ALL,
        max_concurrent_activities=1,
    ).run()


if __name__ == "__main__":
    asyncio.run(main())
