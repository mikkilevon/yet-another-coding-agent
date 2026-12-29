"""Run the eval cases against the agent and grade each run.

Needs the Temporal stack and the worker: `invoke worker` in another terminal.
Calls a model, so it is not part of `invoke test`.

    python -m evals.run --model local-qwen3.5 --trials 3
"""

import argparse
import asyncio
import json
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from openai import AsyncOpenAI, OpenAIError
from temporalio.client import Client, WorkflowFailureError

from evals.fixtures import prepare_workdir, remove_tree
from evals.grading import (
    Case,
    JudgeError,
    Verdict,
    check_judge_is_not_agent,
    grade,
    load_case,
    snapshot,
)
from evals.judge import JUDGE_MODEL, ask_judge
from evals.records import group_records, new_batch_id, pass_counts, prompt_hash, usage_fields
from harness.prompts import TOOLS, fixed_wording
from harness.settings import Settings, load_settings
from harness.workflows import TASK_QUEUE, CodingAgent, RunInput

EVALS = Path(__file__).parent
ROOT = EVALS.parent
DEFAULT_CASES = EVALS / "cases" / "smoke"
DEFAULT_MAX_STEPS = 30
# Commands every eval run may approve. A case adds its own in allowed_commands.
DEFAULT_ALLOWED_COMMANDS = ("pytest", "pytest -q", "python -m pytest", "python -m pytest -q")
RESULTS = EVALS / "results.jsonl"
ANSWER_LIMIT = 2000


def git_state(root: Path) -> tuple[str, bool]:
    """The short commit hash and whether there are uncommitted changes."""

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        ).stdout.strip()

    return git("rev-parse", "--short", "HEAD"), bool(git("status", "--porcelain"))


def run_info_for() -> dict[str, Any]:
    """Fields that tie every record of one invocation to the code and prompt it ran."""
    commit, dirty = git_state(ROOT)
    return {
        "batch_id": new_batch_id(),
        "commit": commit,
        "dirty": dirty,
        "prompt_hash": prompt_hash(fixed_wording(), TOOLS),
    }


def run_check(workdir: Path) -> bool:
    """Run the fixture's tests in the workdir. True when they all pass."""
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
        cwd=workdir,
        capture_output=True,
        check=False,
    )
    return result.returncode == 0


async def judge_outcome(
    judge_client: AsyncOpenAI, case: Case, answer: str
) -> Verdict | JudgeError | None:
    """The judge's verdict on the case's question, or the error that stopped it."""
    if case.judge is None or not answer.strip():
        return None
    try:
        return await ask_judge(judge_client, case.judge.question, answer, case.judge.note)
    except (JudgeError, OpenAIError) as error:
        return error if isinstance(error, JudgeError) else JudgeError(f"judge call failed: {error}")


async def run_trial(
    client: Client,
    judge_client: AsyncOpenAI,
    case_dir: Path,
    model: str,
    trial: int,
    run_info: dict[str, Any],
    default_max_steps: int,
) -> dict[str, Any]:
    case = load_case(case_dir)
    max_steps = case.max_steps if case.max_steps is not None else default_max_steps
    allowed = tuple(dict.fromkeys(DEFAULT_ALLOWED_COMMANDS + case.allowed_commands))
    workdir = Path(tempfile.mkdtemp(prefix=f"agent-eval-{case.name}-")) / "repo"
    prepare_workdir(case_dir, workdir)
    before = snapshot(workdir)
    started = time.monotonic()
    try:
        result = await client.execute_workflow(
            CodingAgent.run,
            RunInput(
                workspace=str(workdir),
                model=model,
                task=case.task,
                max_steps=max_steps,
                approval_policy="auto",
                allowed_commands=allowed,
            ),
            id=f"eval-{case.name}-{uuid.uuid4().hex[:8]}",
            task_queue=TASK_QUEUE,
        )
    except WorkflowFailureError as error:
        return _record(
            case,
            model,
            trial,
            started,
            workdir,
            run_info,
            [f"workflow failed: {error.cause}"],
            answer="",
            steps=None,
            finished=False,
            tool_calls=[],
            usage_steps=None,
            max_steps=max_steps,
        )
    after = snapshot(workdir)
    outcome = await judge_outcome(judge_client, case, result["answer"])
    stop_reason = result["stop_reason"]
    failures = grade(
        case,
        before,
        after,
        run_check(workdir),
        result["answer"],
        stop_reason,
        max_steps,
        result["tool_calls"],
        outcome,
    )
    return _record(
        case,
        model,
        trial,
        started,
        workdir,
        run_info,
        failures,
        answer=result["answer"],
        steps=result["steps"],
        finished=stop_reason == "answered",
        tool_calls=result["tool_calls"],
        usage_steps=result["usage_steps"],
        max_steps=max_steps,
    )


def _record(
    case: Case,
    model: str,
    trial: int,
    started: float,
    workdir: Path,
    run_info: dict[str, Any],
    failures: list[str],
    answer: str,
    steps: int | None,
    finished: bool,
    tool_calls: list[dict[str, Any]],
    usage_steps: list[dict[str, Any]] | None,
    max_steps: int,
) -> dict[str, Any]:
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
        "max_steps": max_steps,
        "finished": finished,
        "tool_calls": tool_calls,
        **usage_fields(usage_steps),
        "seconds": round(time.monotonic() - started, 1),
        "answer": answer[:ANSWER_LIMIT],
        "workdir": None if passed else str(workdir),
        "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def append_result(record: dict[str, Any]) -> None:
    with RESULTS.open("a", encoding="utf-8") as results:
        results.write(json.dumps(record, ensure_ascii=False) + "\n")


def print_summary(records: list[dict[str, Any]]) -> None:
    for (batch_id, model), group in group_records(records).items():
        first = group[0]
        dirty = "+dirty" if first.get("dirty") else ""
        print(
            f"\nbatch {batch_id}  model {model}  commit {first.get('commit', '?')}{dirty}  "
            f"prompt {first.get('prompt_hash', '?')}"
        )
        print("case                          passed")
        counts = pass_counts(group)
        for name, (passed, total) in counts.items():
            print(f"{name:<30}{passed}/{total}")
        print(f"{'total':<30}{sum(p for p, _ in counts.values())}/{len(group)}")


async def run_all(
    settings: Settings, case_dirs: list[Path], model: str, trials: int, max_steps: int
) -> list[dict[str, Any]]:
    check_judge_is_not_agent(JUDGE_MODEL, model)
    judge_client = AsyncOpenAI(
        base_url=settings.base_url,
        api_key=settings.api_key,
        max_retries=0,
        timeout=60,
    )
    client = await Client.connect(
        settings.temporal_address,
        namespace=settings.temporal_namespace,
        connect_timeout=timedelta(seconds=10),
    )
    run_info = run_info_for()
    print(
        f"batch {run_info['batch_id']}  commit {run_info['commit']}"
        f"{'+dirty' if run_info['dirty'] else ''}  prompt {run_info['prompt_hash']}",
        flush=True,
    )
    records = []
    for case_dir in case_dirs:
        for trial in range(1, trials + 1):
            record = await run_trial(
                client, judge_client, case_dir, model, trial, run_info, max_steps
            )
            append_result(record)
            records.append(record)
            verdict = "PASS" if record["passed"] else "FAIL: " + "; ".join(record["failures"])
            print(f"{record['case']} #{trial}: {verdict}", flush=True)
    await judge_client.close()
    return records


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="local-qwen3.5")
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument(
        "--max-steps",
        type=int,
        default=DEFAULT_MAX_STEPS,
        help="model calls per trial, unless the case sets max_steps",
    )
    args = parser.parse_args()

    settings = load_settings()
    case_dirs = sorted(path for path in args.cases.iterdir() if (path / "case.json").is_file())
    if not case_dirs:
        sys.exit(f"No case.json folders in {args.cases}")
    records = asyncio.run(run_all(settings, case_dirs, args.model, args.trials, args.max_steps))
    print_summary(records)
    if not all(record["passed"] for record in records):
        sys.exit(1)


if __name__ == "__main__":
    main()
