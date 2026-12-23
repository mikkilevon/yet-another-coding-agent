"""Project tasks. Run from the repo root with the venv active:

invoke --list
invoke check                          # lint, format check, types and unit tests
invoke test                           # run the unit tests
invoke worker                         # leave running in its own terminal
invoke agent --task "Fix the failing test" --dir some-project
agent "Fix the failing test"          # from inside a project, with the venv active
"""

import subprocess
import sys
from pathlib import Path

from invoke import task

ROOT = Path(__file__).parent


@task
def test(c):
    """Run the unit tests in tests/. Needs no Temporal server or network."""
    result = subprocess.run([sys.executable, "-m", "pytest"], check=False, cwd=ROOT)
    if result.returncode:
        raise SystemExit(result.returncode)


CHECKS = (
    ("ruff", "check"),
    ("ruff", "format", "--check"),
    ("mypy",),
    ("pytest", "-q"),
)


@task
def check(c):
    """Run every static check and the unit tests. CI runs this too."""
    failed = [
        " ".join(command)
        for command in CHECKS
        if subprocess.run([sys.executable, "-m", *command], check=False, cwd=ROOT).returncode
    ]
    if failed:
        raise SystemExit(f"Failed: {', '.join(failed)}")


@task
def worker(c):
    """Start the Temporal worker for the evals. `agent` does not need it."""
    subprocess.run([sys.executable, "-m", "harness.worker"], check=False)


@task(
    help={
        "model": "LiteLLM model alias",
        "trials": "Runs per case",
    }
)
def evals(c, model="local-qwen3.5", trials=3):
    """Run the smoke eval set. The worker must be running. Calls a model."""
    result = subprocess.run(
        [sys.executable, "-m", "evals.run", "--model", model, "--trials", str(trials)],
        check=False,
        cwd=ROOT,
    )
    if result.returncode:
        raise SystemExit(result.returncode)


@task(
    help={
        "task": "What the agent should do",
        "dir": "Git repository the agent works in (must have no uncommitted changes)",
        "model": "LiteLLM model alias",
    }
)
def agent(c, task, dir=".", model="local-qwen3.5"):
    """Run the agent on a task in dir. Starts its own worker; no separate worker is needed."""
    # -P keeps the project folder off sys.path, so its files cannot shadow our imports.
    result = subprocess.run(
        [sys.executable, "-P", "-m", "harness.cli", task, "--model", model],
        check=False,
        cwd=Path(dir).resolve(),
    )
    if result.returncode:
        raise SystemExit(result.returncode)
