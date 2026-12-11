"""Start one task:  python milestone2/start.py [model-alias] [project]"""
import asyncio
import difflib
import os
import shutil
import sys
import uuid
from pathlib import Path

from dotenv import load_dotenv
from temporalio.client import Client

from activities import RUNS
from workflows import TASK_QUEUE, CodingAgent

TASKS = {
    "sample_project": "The test in test_stats.py fails. Find the bug and fix it.",
    "shop_project": "Some tests in test_cart.py fail. Find the causes and fix them.",
}


async def main() -> None:
    load_dotenv(Path(__file__).parent.parent / ".env")
    model = sys.argv[1] if len(sys.argv) > 1 else "local-qwen3"
    project = sys.argv[2] if len(sys.argv) > 2 else "sample_project"
    sample = Path(__file__).parent / project
    task = TASKS[project]
    run_id = f"m2-{uuid.uuid4().hex[:8]}"
    workspace = RUNS / run_id
    shutil.copytree(sample, workspace, ignore=shutil.ignore_patterns("__pycache__"))

    client = await Client.connect(os.getenv("TEMPORAL_ADDRESS", "localhost:7233"))
    print(f"Started {run_id} with {model} on {project}")
    result = await client.execute_workflow(
        CodingAgent.run, args=[run_id, model, task], id=run_id, task_queue=TASK_QUEUE
    )
    print(result)

    for original in sorted(sample.glob("*.py")):
        sys.stdout.writelines(difflib.unified_diff(
            original.read_text(encoding="utf-8").splitlines(keepends=True),
            (workspace / original.name).read_text(encoding="utf-8").splitlines(keepends=True),
            f"before/{original.name}", f"after/{original.name}",
        ))
    print(f"\nReview the diff, then test:\n  python -m unittest discover -s \"{workspace}\"")


if __name__ == "__main__":
    asyncio.run(main())
