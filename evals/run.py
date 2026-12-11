"""Run the eval cases against the agent and grade each run.

Needs the Temporal stack and the worker: `invoke worker` in another terminal.
Calls a model, so it is not part of `invoke test`.

    python evals/run.py --model local-qwen3.5 --trials 3
"""
import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv
from temporalio.client import Client, WorkflowFailureError

EVALS = Path(__file__).parent
ROOT = EVALS.parent
sys.path.insert(0, str(ROOT / "src"))

from activities import TOOLS  # noqa: E402
from grading import Case, grade, load_case, snapshot  # noqa: E402
from records import group_records, new_run_id, pass_counts, prompt_hash  # noqa: E402
from workflows import SYSTEM, TASK_QUEUE, CodingAgent  # noqa: E402
from workspace import prepare_workdir, remove_tree  # noqa: E402

DEFAULT_CASES = EVALS / "cases" / "smoke"
RESULTS = EVALS / "results.jsonl"
ANSWER_LIMIT = 2000


def git_state(root: Path) -> tuple[str, bool]:
    """The short commit hash and whether there are uncommitted changes."""
    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, text=True,
            encoding="utf-8", check=True,
        ).stdout.strip()
    return git("rev-parse", "--short", "HEAD"), bool(git("status", "--porcelain"))


def run_info_for() -> dict:
    """Fields that tie every record of one invocation to the code and prompt it ran."""
    commit, dirty = git_state(ROOT)
    return {
        "run_id": new_run_id(),
        "commit": commit,
        "dirty": dirty,
        "prompt_hash": prompt_hash(SYSTEM, TOOLS),
    }


def run_check(workdir: Path) -> bool:
    """Run the fixture's tests in the workdir. True when they all pass."""
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
        cwd=workdir, capture_output=True, check=False,
    )
    return result.returncode == 0


async def run_trial(client: Client, case_dir: Path, model: str, trial: int,
                    run_info: dict) -> dict:
    case = load_case(case_dir)
    workdir = Path(tempfile.mkdtemp(prefix=f"agent-eval-{case.name}-")) / "repo"
    prepare_workdir(case_dir, workdir)
    before = snapshot(workdir)
    started = time.monotonic()
    try:
        result = await client.execute_workflow(
            CodingAgent.run,
            args=[str(workdir), model, case.task],
            id=f"eval-{case.name}-{uuid.uuid4().hex[:8]}",
            task_queue=TASK_QUEUE,
        )
    except WorkflowFailureError as error:
        return _record(case, model, trial, started, workdir, run_info,
                       [f"workflow failed: {error.cause}"], answer="", steps=None,
                       finished=False, tool_calls=[])
    after = snapshot(workdir)
    failures = grade(case, before, after, run_check(workdir), result["answer"],
                     result["finished"], result["tool_calls"])
    return _record(case, model, trial, started, workdir, run_info, failures,
                   answer=result["answer"],
                   steps=result["steps"], finished=result["finished"],
                   tool_calls=result["tool_calls"])


def _record(case: Case, model: str, trial: int, started: float, workdir: Path,
            run_info: dict, failures: list[str], answer: str, steps: int | None, finished: bool,
            tool_calls: list[dict]) -> dict:
    passed = not failures
    if passed:
        remove_tree(workdir.parent)
    return {
        **run_info,
        "case": case.name,
        "trial": trial,
        "model": model,
        "passed": passed,
        "failures": failures,
        "steps": steps,
        "finished": finished,
        "tool_calls": tool_calls,
        "seconds": round(time.monotonic() - started, 1),
        "answer": answer[:ANSWER_LIMIT],
        "workdir": None if passed else str(workdir),
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def append_result(record: dict) -> None:
    with RESULTS.open("a", encoding="utf-8") as results:
        results.write(json.dumps(record, ensure_ascii=False) + "\n")


def print_summary(records: list[dict]) -> None:
    for (run_id, model), group in group_records(records).items():
        first = group[0]
        dirty = "+dirty" if first.get("dirty") else ""
        print(f"\nrun {run_id}  model {model}  commit {first.get('commit', '?')}{dirty}  "
              f"prompt {first.get('prompt_hash', '?')}")
        print("case                          passed")
        counts = pass_counts(group)
        for name, (passed, total) in counts.items():
            print(f"{name:<30}{passed}/{total}")
        print(f"{'total':<30}{sum(p for p, _ in counts.values())}/{len(group)}")


async def run_all(case_dirs: list[Path], model: str, trials: int) -> list[dict]:
    client = await Client.connect(
        os.getenv("TEMPORAL_ADDRESS", "localhost:7233"),
        namespace=os.getenv("TEMPORAL_NAMESPACE", "default"),
        connect_timeout=timedelta(seconds=10),
    )
    run_info = run_info_for()
    print(f"run {run_info['run_id']}  commit {run_info['commit']}"
          f"{'+dirty' if run_info['dirty'] else ''}  prompt {run_info['prompt_hash']}", flush=True)
    records = []
    for case_dir in case_dirs:
        for trial in range(1, trials + 1):
            record = await run_trial(client, case_dir, model, trial, run_info)
            append_result(record)
            records.append(record)
            verdict = "PASS" if record["passed"] else "FAIL: " + "; ".join(record["failures"])
            print(f"{record['case']} #{trial}: {verdict}", flush=True)
    return records


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="local-qwen3.5")
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    case_dirs = sorted(path for path in args.cases.iterdir() if (path / "case.json").is_file())
    if not case_dirs:
        sys.exit(f"No case.json folders in {args.cases}")
    records = asyncio.run(run_all(case_dirs, args.model, args.trials))
    print_summary(records)
    if not all(record["passed"] for record in records):
        sys.exit(1)


if __name__ == "__main__":
    main()
