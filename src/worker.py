"""Runs the eval workflows and activities on the `evals` queue. Start it once and leave it running.

`agent` (src/cli.py) starts its own worker per run, so it does not need this one.
"""
import asyncio

from temporalio.client import Client
from temporalio.worker import Worker

import activities
from settings import load_settings
from workflows import TASK_QUEUE, CodingAgent


async def main() -> None:
    settings = load_settings()
    client = await Client.connect(settings.temporal_address, namespace=settings.temporal_namespace)
    print("Worker running, Ctrl+C to stop")
    await Worker(
        client,
        task_queue=TASK_QUEUE,
        workflows=[CodingAgent],
        activities=activities.Activities(settings).all(),
        max_concurrent_activities=1,
    ).run()


if __name__ == "__main__":
    asyncio.run(main())
