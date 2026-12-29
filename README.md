# yet-another-coding-harness

A coding agent built as a learning project to explore how agents work. It is not meant to be a product.

You give it a task in a project folder, and a language model reads, searches and edits the code until it decides it is done. Temporal makes the run durable, so a crash or restart doesn't lose progress.

```
cd some-project
agent "Fix the failing test in test_cart.py"
```

## Goals

- Learn the topics around agents: tool calling, durable workflows, sandboxing, context management, evaluation, cost control and model routing.
- Work on any coding task in any folder, not only small Python examples. The practical limit is the model.
- Keep private work on self-hosted models, and use stronger cloud models only when the extra cost is justified.


## Architecture

```
Developer machine                              Model server
------------------------------                 -----------------------------------
agent CLI, with its own worker  -->  Temporal server      LiteLLM proxy  -->  Ollama (local models)
  |                                                                       -->  AWS Bedrock
  +-- model calls -------------------------------------->                  -->  OpenAI / Claude (maybe later)
  +-- file tools and commands on the project folder
```

The CLI starts a Temporal worker for each run, so commands run in your folder with your shell environment. See [ADR 0002](docs/adr/0002-worker-runs-inside-the-cli.md).

| Part | Role |
|---|---|
| **Temporal workflow** | The agent loop. Contains decisions only: no file access, network or clock. |
| **Activities** | Everything that touches the outside: model calls, file reads and edits, and shell commands. |
| **LiteLLM** | One OpenAI-style API in front of all models. Code uses aliases such as `local-qwen3.5`, not providers. |
| **Ollama** | Local models on a consumer GPU with 8 GB VRAM. Small models only. |
| **Bedrock** | Stronger models when needed. Currently Nova Lite. |
| **Evals** | Hidden tests that grade the agent, so changes can be compared. |

## Design rules learned so far

- **Retries must be safe.** A file change is split into `prepare_edit` or `prepare_write` (compute the new content and the state of the path: a hash of the file, or absent) and `write_file` (apply it, safe to repeat). `write_file` writes only if the path is still in that state. If it already has the new content, an earlier try worked. Anything else is an error that asks the model to read the file again.
- **Prompts are requests, not safeguards.** Anything that must not happen is blocked in code. One cloud model rewrote the tests despite being told not to.
- **Don't trust the agent's summary.** Judge a run by the diff and the hidden tests, not by its description of its work.
- **Tool descriptions and error messages are part of the prompt.** Errors should say how to recover.
- **One retry layer.** Temporal retries. The model client doesn't.
- **Model output is untrusted.** So are file contents and command output.
- **Measure before changing.** One change at a time, then rerun the evals.

## Status and roadmap

| # | Milestone | Status |
|---|---|---|
| 1 | One-tool loop on Temporal, with recovery after a worker crash | Done |
| 2 | Find and edit files, with an eval suite and hidden tests | In progress |
| 3 | `run_command` tool, with each command approved by the user through a Temporal Update ([ADR 0001](docs/adr/0001-commands-need-approval.md)) | Done |
| 4 | Token, time and cost logging, and context trimming. Runs have no step limit, so a long run stops at Temporal's history limit (about 50 MB) until trimming lands. | In progress |
| 5 | Routing between local and cloud models | Planned |
| 6 | Configuration file ingestion | Planned |
| 7 | Questions to the user, and approval for actions other than commands | Planned |
| 8 | Real repositories: git worktrees and diffs for review | Planned |
| 9 | Installable CLI that works on the current folder | Planned |

Possible later work: planning and review steps, subagents as child workflows, MCP tools, code search for large repositories, workflow versioning and moving the Temporal server to a separate machine.

## Safety

The agent edits files and runs commands, so it is treated as untrusted:

- Every command needs your approval: `y` runs it once, `n` rejects it, `a` approves that exact command for the rest of the run. Nothing runs without an answer. See [ADR 0001](docs/adr/0001-commands-need-approval.md).
- Commands run with your rights in your shell environment. The harness's `.env` is never put there, so a command cannot read `LITELLM_API_KEY`.
- Paths are checked to stay inside the project. The file tools refuse to open `.git`, `.env*` (except `.env.example`), `*.pem`, `*.key`, `*.p12`, `*.pfx` and SSH private keys with default names, in any folder. The `list` tool may still show their names. A command you approve can still reach these files.
- The `write` tool replaces an existing file only when the model sets `overwrite`, and never one that is not UTF-8. Nothing checks that the model read the whole file first.
- The `AGENTS.md` of a cloned repo goes into the system prompt, ranked below the harness's rules and your task. That ranking is guidance to the model. The boundaries are the approval of commands and the path checks.
- Run on a clean git tree, so every change can be reviewed or discarded. Git cannot bring back a replaced file that it ignores.
- Cloud models receive the code they read. Use them knowingly.
- Provider keys stay on the LiteLLM server. The agent gets a limited virtual key and no cloud credentials.
- LiteLLM has had supply-chain compromises and vulnerabilities in 2026, so pin its version and image digest, keep it off the public internet and check advisories before upgrading.

## Repository layout

```
src/harness/
  workflows.py     the agent loop and the approval wait
  activities.py    model calls, file tools and shell commands
  arguments.py     check the arguments of a tool call
  approval.py      the automatic decision and the reading of answers
  prompts.py       the system prompt and tool definitions
  project_instructions.py  reads the workspace's AGENTS.md
  tools.py         plain, testable file and command functions
  usage.py         tokens, time and cost of a run
  git.py           runs git without programs from the project
  settings.py      .env values, kept out of os.environ
  logs.py          logging setup for the CLI and the worker
  worker.py        worker for evals only (invoke worker)
  cli.py           the agent command, with its own worker
evals/
  cases/smoke/     fixture repos, each with case.json
  grading.py       grade a run from file changes, the check and the answer
  fixtures.py      copy a fixture into a clean git repo
  run.py           run cases through Temporal and save results
tests/             unit tests, no server or network needed
docs/              design notes and decisions
tasks.py           the invoke tasks
pyproject.toml     package, ruff, mypy and pytest settings
.env.example       settings, without secrets
```

## Setup

Requirements: Python 3.15+, the Temporal CLI, Docker Desktop, and a LiteLLM proxy with at least one model.

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt   # includes the harness, editable
pre-commit install --allow-missing-config
Copy-Item .env.example .env      # then fill in the values
```

The Temporal server runs on your server, in `server/` (see [server/README.md](server/README.md)). On your machine, start the worker in one terminal and leave it running:

```powershell
invoke worker
```

Run the agent on a project. The folder must be a git repository with no uncommitted changes:

```powershell
cd some-project
agent "Fix the failing test in test_cart.py"
```

`agent` is on the path while the venv is active. From this repo, `invoke agent --task "..." --dir some-project` does the same.

The agent follows the `AGENTS.md` in the root of that folder, if there is one. The model is told that your task wins where the two conflict, but a small model may still follow `AGENTS.md`: `local-qwen3.5` did in about half of the eval trials. The whole file is sent to the model on every step, so a long one uses up context each time. An `AGENTS.md` that cannot be used ends the run with a message that says why.

The agent works in the folder it is started in. It needs no separate worker: `agent` starts one for each run. Each command asks for your approval in the terminal. If `agent` stops in the middle of a run, start it again in the same folder and answer `y` to resume the run. To end a run for good, run the `temporal workflow terminate` command that `agent` prints.

`invoke --list` shows all tasks. `invoke worker` is only needed for evals.

The server stores history in `temporal.db`. Without `--db-filename`, history is lost when it stops.

### Settings (`.env`)

| Name | Meaning |
|---|---|
| `LITELLM_BASE_URL` | Address of the LiteLLM proxy |
| `LITELLM_API_KEY` | A LiteLLM virtual key, not the master key |
| `TEMPORAL_ADDRESS` | Default `localhost:7233`. The environment is used when `.env` does not set it. |
| `TEMPORAL_NAMESPACE` | Default `default`. The environment is used when `.env` does not set it. |

Never commit `.env`, `temporal.db`, `runs/` or `evals/results.jsonl`.

### Evals

Evals run the agent on small fixture repos in `evals/cases/smoke/` and grade each run with a script. They call the model, so they are not part of `invoke test`.

Start the worker first, in its own terminal. Temporal must be reachable at `TEMPORAL_ADDRESS`.

```powershell
invoke worker
```

Then run the smoke set in another terminal. Commands in eval runs are approved automatically, but only if they are on the case's list (`allowed_commands`) or the default list: `pytest`, `pytest -q`, `python -m pytest` and `python -m pytest -q`.

```powershell
invoke evals --model local-qwen3.5 --trials 3
```

Each trial is one run of the agent on a fresh copy of the fixture. Results are appended to `evals/results.jsonl`, one JSON line per trial, with the failure reasons and the tokens, time and cost. The command exits with 1 if any trial fails. A failed run keeps its working copy in a `agent-eval-*` folder under `%TEMP%`, so you can read its diff.

To add a case, create `evals/cases/smoke/<name>/` with the fixture files and a `case.json`:

| Field | Meaning |
|---|---|
| `task` | What the agent is asked to do |
| `allowed_changes` | Files the agent may change. Any other change fails the run. |
| `protected` | Files that must stay byte-for-byte the same |
| `expect_check` | `pass` if the fixture's pytest run should pass after the run, `fail` if it should still fail |
| `answer_contains` | Phrases the final answer must contain (case-insensitive) |
| `answer_contains_any` | At least one of these phrases must appear in the final answer |
| `allowed_commands` | Extra commands the agent may run in this case, approved by exact match |
| `requires_command_run` | `true` if the run fails unless a command ran |
| `max_steps` | Model calls allowed in a run. Default 30, or `--max-steps` on `python -m evals.run`. A run that stops at the limit fails. |

The fixture's own tests are the check. Keep them out of `allowed_changes` and list them in `protected`.

## Working on this repository

- Run `invoke check` before committing: lint, format, strict types and unit tests. CI runs it on Windows and Linux for each pull request. The pre-commit hook runs only ruff.
- `git config blame.ignoreRevsFile .git-blame-ignore-revs` hides the formatting commit from `git blame`.
- Use a branch per milestone, with small commits.
- Add a unit test for each new tool.
- Run the evals before and after changing prompts, tools or models.
- Keep short notes in `docs/` on decisions and surprises.

## Not goals

Marketing, multiple users, a web interface, or competing with existing coding tools. It exists to learn from.