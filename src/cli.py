import argparse, asyncio, os, subprocess, sys, uuid
from pathlib import Path

from dotenv import load_dotenv
from temporalio.client import Client

from workflows import TASK_QUEUE, CodingAgent, RunInput


def git(folder: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(folder), *args], check=True,
                          capture_output=True, text=True, encoding="utf-8").stdout


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("task")
    parser.add_argument("--dir", default=".")
    parser.add_argument("--model", default="local-qwen3.5")
    args = parser.parse_args()
    folder = Path(args.dir).resolve()

    try:
        dirty = git(folder, "status", "--porcelain")
    except subprocess.CalledProcessError:
        sys.exit("Not a git repository")
    if dirty:
        sys.exit("Commit or stash your changes first")

    load_dotenv(Path(__file__).parent.parent / ".env")
    # Client only: src/worker.py must be running to do the work.
    client = await Client.connect(
        os.getenv("TEMPORAL_ADDRESS", "localhost:7233"),
        namespace=os.getenv("TEMPORAL_NAMESPACE", "default"),
    )
    result = await client.execute_workflow(
        CodingAgent.run, args=[RunInput(workspace=str(folder), model=args.model, task=args.task)],
        id=f"agent-{uuid.uuid4().hex[:8]}", task_queue=TASK_QUEUE,
    )
    print(result["answer"])


if __name__ == "__main__":
    asyncio.run(main())