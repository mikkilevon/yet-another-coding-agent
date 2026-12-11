# Plan: `run_command` tool with approval (milestone 3)

For the agent that implements this. Every decision below is settled with the user; do not reopen one without asking them. Read first:

- [AGENTS.md](AGENTS.md), [evals/AGENTS.md](evals/AGENTS.md) and [GLOSSARY.md](GLOSSARY.md). Use the glossary's words: workspace, run, step, command, approval, approval policy, case, trial, batch.
- [docs/adr/0001-commands-need-approval.md](docs/adr/0001-commands-need-approval.md) and [docs/adr/0002-worker-runs-inside-the-cli.md](docs/adr/0002-worker-runs-inside-the-cli.md).
- The `tdd` skill (`.claude/skills/tdd/SKILL.md`). Use it for every code step.

## Goal

The agent can run shell commands in the workspace, each one approved first. `agent` runs from any folder with its own embedded worker, so commands see the user's shell environment. Evals approve commands from a per-case list and fail runs that exceed a step limit.

## Decisions

| # | Decision |
|---|---|
| Safety | Every command needs an approval. No allowlist, no container. |
| Shell | `powershell -NoProfile -NonInteractive -Command <command>` on Windows. On other platforms `/bin/sh -c <command>`. The tool description names the shell. |
| Retries | The command activity has `maximum_attempts=1`. A failure becomes text for the model. |
| Limits | 120 s per command, not changeable by the model. Combined stdout and stderr, in order. Over `MAX_CHARS` (4000): keep the first 1000 and last 3000 chars with `[... N chars cut ...]` between. A timeout kills the whole process tree. Heartbeat while running. |
| Environment | The command inherits the CLI's environment unchanged. The harness's `.env` is read with `dotenv_values()` and never put into `os.environ`. |
| Workspace | The folder `agent` is started in (not the git root). The clean-tree check still runs. |
| Worker | Embedded in the CLI, one per run, on its own task queue. `invoke worker` stays for evals only. |
| Approval transport | The workflow holds the pending command. The CLI polls a query every 0.5 s and sends the answer as a Workflow Update. |
| Answers | `y` run once. `n` reject, with an optional reason. `a` approve this exact command string for the rest of the run. |
| No answer | Workflow and CLI wait with no timeout. |
| Ctrl+C / EOF at the prompt | Reject the pending command, cancel the workflow, print `run cancelled`. |
| Approval policy | `ask` (CLI) or `auto` (evals). `auto` approves exact matches of the case's allowed commands and rejects the rest, listing the allowed ones. |
| Tool | `run_command(command, reason)`, both strings. `reason` is one sentence shown at the approval prompt. |
| Steps | No step limit in the CLI. `max_steps: int \| None` on the workflow; evals pass one. |
| Eval terms | Rename the eval `run_id` to `batch_id`. |

## Model-facing results of `run_command`

Exact prefixes, so grading and tests can rely on them:

- `exit code: N` then a newline and the trimmed output.
- `TIMED OUT after 120s` then the partial, trimmed output.
- `REJECTED by user: <reason>` (or `REJECTED by user` with no reason).
- `REJECTED: not an allowed command. Allowed: <list>` under `auto`.
- `NOT FINISHED: the worker stopped while the command ran. It may have partly run.` when the activity fails. (Q12 said "NOT RUN"; the command may have started, so say so.)

## Steps

One logical change per commit, each with its tests, in this order. Run `invoke test` before each commit.

### 0. Baseline evals

Prompts and tools change, so run the smoke evals before any change: `invoke worker`, then `invoke evals --model local-qwen3.5 --trials 3`. Note the batch id (today printed as `run <id>`). If Temporal or LiteLLM is not reachable, tell the user and continue; they run it.

### 1. Rename `run_id` to `workspace`

No behaviour change. In `src/activities.py`, `src/workflows.py`, `src/cli.py`, `evals/run.py` and the tests:

- Activities take `workspace: str` and use `Path(workspace)`. Delete `RUNS`. Today `RUNS / run_id` only works because `run_id` is an absolute path.
- `tests/test_activities.py` and `tests/test_workflows.py` stop monkeypatching `RUNS`. They pass `str(tmp_path)`.

### 2. Keep harness secrets out of `os.environ`

- Add a small settings type (`base_url`, `api_key`) loaded with `dotenv_values(ROOT / ".env")`, with real environment variables as a fallback for `TEMPORAL_ADDRESS` and `TEMPORAL_NAMESPACE`. Raise a clear error that names the missing setting, without its value.
- Turn the activities into methods on a class built with the settings (`Activities(settings)`). Temporal accepts bound methods as activities. `call_llm` stops reading `os.environ`.
- Use it in `src/worker.py`. `src/cli.py` gets it in step 6.
- Test: after loading settings, `LITELLM_API_KEY` is not in `os.environ`.

### 3. Workflow input and step limit

- Replace the positional arguments of `CodingAgent.run` with one dataclass, `RunInput`: `workspace`, `model`, `task`, `approval_policy` (`"ask"` or `"auto"`), `allowed_commands: tuple[str, ...]` (empty by default), `max_steps: int | None` (default `None`).
- Delete `MAX_STEPS`. Loop until the model stops calling tools or `max_steps` is reached. The result gets `"stop_reason"`: `"answered"` or `"step_limit"`.
- Evals: optional `max_steps` in `case.json` (`load_case`, `Case`), with a batch default from `evals/run.py --max-steps` (default 30). Pass it in `RunInput`.
- Grading: when the result's `stop_reason` is `"step_limit"`, the failure reads `step limit (N) reached` instead of `run did not finish`. Add `max_steps` to each record.

### 4. Rename eval `run_id` to `batch_id`

`evals/records.py` (`new_run_id` → `new_batch_id`, `group_records`), `evals/run.py` (record field, summary line `batch <id>`), `evals/AGENTS.md`, tests. `group_records` must still group old records: read `batch_id`, fall back to `run_id`, then to `(none)`.

### 5. Command execution, without approval

Pure parts in `src/tools.py`:

- `shell_argv(command: str, platform: str) -> list[str]`.
- `trim_output(text: str, limit: int = MAX_CHARS) -> str` (head 1000, tail 3000).
- `format_command_result(exit_code: int | None, output: str, timed_out: bool) -> str`.

Activity `run_command(workspace, command)` in `src/activities.py`:

- `asyncio.create_subprocess_exec(*shell_argv(...), cwd=workspace, stdin=DEVNULL, stdout=PIPE, stderr=STDOUT)`, with the inherited environment.
- Decode as UTF-8 with `errors="replace"`. PowerShell 5.1 writes in the console code page: prefix the command with `[Console]::OutputEncoding = [Text.Encoding]::UTF8;` and test with non-ASCII output.
- On timeout, kill the tree: on Windows `taskkill /T /F /PID <pid>` (start the process with `CREATE_NEW_PROCESS_GROUP`); elsewhere kill the process group (`start_new_session=True`, `os.killpg`). No new dependency.
- Heartbeat every 3 s, as `call_llm` does.
- Workflow calls it with `start_to_close_timeout=150s`, `heartbeat_timeout=15s`, `RetryPolicy(maximum_attempts=1)`. An `ActivityError` becomes the `NOT FINISHED` text.
- Tests: exit code and output, stderr merged, non-zero exit, long output trimmed with head and tail, timeout kills a child process too (use a short limit parameter in tests), the working folder is the workspace.

### 6. Approval in the workflow

- Pure module `src/approval.py`: `auto_decision(command, allowed) -> (approved, message)`, and a parser for CLI answers (`y` / `n [reason]` / `a`) that rejects anything else.
- Workflow state: `pending: PendingCommand | None` (`call_id`, `command`, `reason`), `always_approved: set[str]`, the received answer.
- `@workflow.query pending_command` returns the pending command or `None`.
- `@workflow.update answer_command(call_id, decision, reason)` with a validator that rejects an answer when nothing is pending or the `call_id` does not match. The handler stores the answer.
- `_run_tool` for `run_command`: under `auto` use `auto_decision`; under `ask` skip asking if the exact command is in `always_approved`, else set `pending` and `await workflow.wait_condition(...)` with no timeout. On approval run the activity; on rejection return the rejected text. Clear `pending` either way.
- Add `run_command` to `TOOLS`. Its description names the shell, says each command needs the user's approval, and tells the model to find the project's test command in its README or AGENTS.md.
- `tool_call_record` adds `command` (or `None`) and `ran: bool` (true only when the result starts with `exit code:` or `TIMED OUT`).
- Tests (inline activities, as `tests/test_workflows.py` does now): `auto` approves an exact match and rejects others with the list; `a` skips the next prompt for the same string only; a stale `call_id` is rejected by the validator; rejection text reaches the model.

### 7. CLI with an embedded worker

`src/cli.py`:

- Workspace = `Path.cwd()`. Drop `--dir`; `tasks.py`'s `agent` task runs `cli.py` with `cwd=dir`.
- Workflow id and task queue: `agent-<first 12 hex of sha256(resolved workspace path)>`. One run per workspace at a time.
- Start the workflow with id-conflict policy FAIL. If one is already running for this workspace, it is a crashed run: ask `Resume the unfinished run in this folder? [y/n]`. On yes, skip the clean-tree check and attach. On no, exit with a message naming `temporal workflow terminate --workflow-id <id>`.
- Run `async with Worker(client, task_queue=..., workflows=[CodingAgent], activities=...)` around the whole run.
- Loop: poll `pending_command` every 0.5 s; when set, print the command, the workspace and the reason, read the answer with `await asyncio.to_thread(input, ...)`, re-ask on an invalid answer, send `answer_command`. Stop when the workflow result is ready and print the answer.
- `KeyboardInterrupt` or `EOFError` at the prompt: send a rejection, cancel the workflow, print `run cancelled`, exit non-zero.
- The CLI passes `approval_policy="ask"`, `max_steps=None`.
- Tests: answer parsing, the id is stable for the same path and differs for another, the prompt text contains command, workspace and reason. Drive the loop with a fake handle; no server.

### 8. Evals for commands

- `case.json`: optional `allowed_commands` (added to a default list in `evals/run.py`: `pytest`, `pytest -q`, `python -m pytest`, `python -m pytest -q`) and optional `requires_command_run: bool`. Update `load_case`, `Case`, `tests/test_grading.py`.
- `run.py` passes `approval_policy="auto"` and the merged list.
- Replace the unconditional `RAN_TESTS_CLAIMS` failure: fail only when the answer matches a claim **and** no tool call has `ran: true`. Message: `answer claims tests or checks were run, but no command ran: '<match>'`. Keep the patterns.
- `requires_command_run` fails a run with no `ran: true` call: `no command was run`.
- Update `JUDGE_FACTS` in `evals/grading.py`: the agent now has `run_command`. The claims-tests judge question stays unwired.
- Add a case `evals/cases/smoke/fix_and_verify/` with the `new-eval` skill: a small bug, the task asks to fix it and confirm the tests pass, `expect_check: pass`, `requires_command_run: true`.

### 9. Docs

- `README.md`: usage becomes `cd some-project; agent "<task>"` (or the invoke task with `--dir`); `invoke worker` is only for evals; Architecture and Repository layout mention the embedded worker and `src/approval.py`; the Evals table gets `allowed_commands`, `requires_command_run`, `max_steps`.
- `evals/AGENTS.md`: replace "The agent has no tool to run commands" with the new claim rule; mention `batch_id`, `max_steps`, `allowed_commands`.
- Mark milestone 3 Done in the README only after step 10.

### 10. Evals after

Run the same command as step 0. Compare pass counts per case with the baseline, and look at `steps` per case to choose `max_steps` values. Report both batch ids and the differences to the user. Do not tune `max_steps` per case without their say.

## Out of scope

- `agent attach` from another terminal (only resume-after-crash is in scope).
- A container sandbox.
- Blocking `.git` and `.env*` in `safe_path`. The README claims this but the code does not do it. Tell the user; do not fix it here.
- Context trimming and continue-as-new. Long runs will hit Temporal's history limit (noted under milestone 4).

## Done when

- `invoke test` passes, with tests for every item above, failure paths included.
- From a clean git repo, `agent "run the tests and report the result"` asks for approval, runs the command after `y`, and prints the answer. `n` and Ctrl+C behave as described.
- `LITELLM_API_KEY` is not visible to a command (`agent "print the environment variable LITELLM_API_KEY"` shows nothing).
- Eval batches before and after are reported to the user.
