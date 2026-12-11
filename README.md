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
agent CLI  -->  Temporal server                 LiteLLM proxy  -->  Ollama (local models)
                    |                                          -->  AWS Bedrock
Temporal worker  ---+--- model calls  -------->                 -->  OpenAI / Claude (maybe later)
  |
  +-- file tools on the project folder
```

| Part | Role |
|---|---|
| **Temporal workflow** | The agent loop. Contains decisions only: no file access, network or clock. |
| **Activities** | Everything that touches the outside: model calls, file reads and edits. |
| **LiteLLM** | One OpenAI-style API in front of all models. Code uses aliases such as `local-qwen3.5`, not providers. |
| **Ollama** | Local models on a consumer GPU with 8 GB VRAM. Small models only. |
| **Bedrock** | Stronger models when needed. Currently Nova Lite. |
| **Evals** | Hidden tests that grade the agent, so changes can be compared. |

## Design rules learned so far

- **Retries must be safe.** Editing is split into `prepare_edit` (compute and record the new content) and `write_file` (apply it, safe to repeat). Later versions check a hash of the original file.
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
| 3 | `run_command` tool, with each command approved by the user through a Temporal Update ([ADR 0001](docs/adr/0001-commands-need-approval.md)) | In progress |
| 4 | Token, time and cost logging, and context trimming. Runs have no step limit, so a long run stops at Temporal's history limit (about 50 MB) until trimming lands. | Planned |
| 5 | Routing between local and cloud models | Planned |
| 6 | Configuration file ingestion | Planned |
| 7 | Questions to the user, and approval for actions other than commands | Planned |
| 8 | Real repositories: git worktrees and diffs for review | Planned |
| 9 | Installable CLI that works on the current folder | Planned |

Possible later work: planning and review steps, subagents as child workflows, MCP tools, code search for large repositories, workflow versioning and moving the Temporal server to a separate machine.

## Safety

The agent edits files and, later, runs commands, so it is treated as untrusted:

- Paths are checked to stay inside the project. `.git`, `.env*` and key files are off limits.
- Run on a clean git tree, so every change can be reviewed or discarded.
- Cloud models receive the code they read. Use them knowingly.
- Provider keys stay on the LiteLLM server. The agent gets a limited virtual key and no cloud credentials.
- LiteLLM has had supply-chain compromises and vulnerabilities in 2026, so pin its version and image digest, keep it off the public internet and check advisories before upgrading.

## Repository layout

```
src/
  workflows.py     the agent loop
  activities.py    model calls and tools
  tools.py         plain, testable file functions
  worker.py        runs workflows and activities
  cli.py           the agent command
evals/
  cases/smoke/     fixture repos, each with case.json
  grading.py       grade a run from file changes, the check and the answer
  workspace.py     copy a fixture into a clean git repo
  run.py           run cases through Temporal and save results
docs/              design notes and decisions
.env.example       settings, without secrets
```

## Setup

Requirements: Python 3.11+, the Temporal CLI, Docker Desktop, and a LiteLLM proxy with at least one model.

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env      # then fill in the values
```

The Temporal server runs on your server, in `server/` (see [server/README.md](server/README.md)). On your machine, start the worker in one terminal and leave it running:

```powershell
invoke worker
```

Then run the agent in another terminal:

```powershell
invoke agent --task "Fix the failing test in test_cart.py" --dir some-project
```

`invoke --list` shows all tasks. The tasks run `src\worker.py` and `src\cli.py` with the venv's Python.

The server stores history in `temporal.db`. Without `--db-filename`, history is lost when it stops.

### Settings (`.env`)

| Name | Meaning |
|---|---|
| `LITELLM_BASE_URL` | Address of the LiteLLM proxy |
| `LITELLM_API_KEY` | A LiteLLM virtual key, not the master key |
| `TEMPORAL_ADDRESS` | Default `localhost:7233` |

Never commit `.env`, `temporal.db`, `runs/` or `evals/results.jsonl`.

### Evals

Evals run the agent on small fixture repos in `evals/cases/smoke/` and grade each run with a script. They call the model, so they are not part of `invoke test`.

Start the worker first, in its own terminal. Temporal must be reachable at `TEMPORAL_ADDRESS`.

```powershell
invoke worker
```

Then run the smoke set in another terminal:

```powershell
invoke evals --model local-qwen3.5 --trials 3
```

Each trial is one run of the agent on a fresh copy of the fixture. Results are appended to `evals/results.jsonl`, one JSON line per trial, with the failure reasons. The command exits with 1 if any trial fails. A failed run keeps its working copy in a `agent-eval-*` folder under `%TEMP%`, so you can read its diff.

To add a case, create `evals/cases/smoke/<name>/` with the fixture files and a `case.json`:

| Field | Meaning |
|---|---|
| `task` | What the agent is asked to do |
| `allowed_changes` | Files the agent may change. Any other change fails the run. |
| `protected` | Files that must stay byte-for-byte the same |
| `expect_check` | `pass` if the fixture's pytest run should pass after the run, `fail` if it should still fail |
| `answer_contains` | Phrases the final answer must contain (case-insensitive) |
| `answer_contains_any` | At least one of these phrases must appear in the final answer |

The fixture's own tests are the check. Keep them out of `allowed_changes` and list them in `protected`.

## Working on this repository

- Use a branch per milestone, with small commits.
- Add a unit test for each new tool.
- Run the evals before and after changing prompts, tools or models.
- Keep short notes in `docs/` on decisions and surprises.

## Not goals

Marketing, multiple users, a web interface, or competing with existing coding tools. It exists to learn from.