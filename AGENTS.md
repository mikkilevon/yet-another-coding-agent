# AGENT.md

Guidance for agents (and people) changing Python code in this repo. The project idea and architecture are in [README.md](README.md); this file covers how to write the code. [CONTEXT.md](CONTEXT.md) defines the words used in the project; use them with those meanings.

## Structure

- The harness is the `harness` package in `src/harness/`. The evals are the `evals` package in `evals/`, which is run from the repo root and not installed. Import by full name, such as `from harness import tools`. Never edit `sys.path`.
- Keep the system prompt and tool definitions in `src/harness/prompts.py`.
- Keep pure logic in plain functions in `src/harness/tools.py`-style modules: no Temporal, no network, no model calls. They are testable without a server.
- Put anything that touches the outside world (files, model calls, subprocesses, clock) in activities. Workflows only decide.
- Keep the Temporal workflow deterministic: no `datetime.now()`, `random`, file I/O or network inside it.

## Style

Run `invoke check` before committing. It runs `ruff check`, `ruff format --check`, `mypy` in strict mode and the unit tests; the settings are in `pyproject.toml`. What those tools enforce is not repeated here.

- Fix a finding instead of silencing it. A `# noqa` or `# type: ignore` names the rule and gives the reason. Tests are exempt from annotations.
- Never lint, format or tidy `evals/cases/`. Those files are the input of the evals.
- Use `from __future__ import annotations` only if a forward reference needs it.
- Use `encoding="utf-8"` on every text read and write.
- Use `with` for files and other resources.
- Name things by what they hold: `project_root`, not `p` or `d`. Booleans read as questions: `is_file`, `has_edits`.
- Keep functions short enough to read without scrolling. When a function needs a comment to explain its steps, split it instead.

## Errors

- Raise specific exceptions with a message the caller can act on. The message names the input and says how to recover, as in `MissingPathError`, which points to the `list` tool.
- Catch an exception only where you can handle it or add context. Re-raise with `raise ... from exc` when you wrap one.
- Treat model output, file contents and command output as untrusted. Validate them at the boundary, and keep the validation in code, not in the prompt.

## Paths and safety

- Resolve every user- or model-supplied path against the workspace with `safe_path`. Never open a path that has not passed through it.
- Write files through a temp file and `Path.replace`, so a crash never leaves a half-written file.
- Keep secrets in environment variables loaded from `.env`. Never log them, print them or put them in an exception message.

## Retries and idempotency

- Make any step that may be retried safe to repeat. Compute first, apply second.
- Retry in one place only: Temporal. Do not add retry loops inside the model client or the tools.

## Logging and output

- Use `logging` in library code, not `print`. `print` is only for the user-facing output of command line programs, listed in `pyproject.toml`.
- Log what happened and which run it belonged to. Do not log whole file contents or full model responses.

## Dependencies

- List direct dependencies in `pyproject.toml`. Pin every package with `==`: what the harness needs in `requirements.txt`, development tools in `requirements-dev.txt`. Ruff's version is also in `.pre-commit-config.yaml`; change both together. Add a new one only when the standard library cannot do the job.
- Before upgrading `litellm`, `temporalio` or `openai`, check their advisories, as the README explains.

## Tests

- Add a unit test for each new tool in `tests/`, named `test_<module>.py`. Keep tests out of `src/`. A tool changes the prompt hash, so update it in `tests/test_prompts.py`.
- Test the failure path as well as the success path: bad paths, zero matches, two matches, empty input.
- Make tests independent of order and of the network. Use `tmp_path` for files.
- Run the evals before and after any change to prompts, tools or models. Read [evals/AGENTS.md](evals/AGENTS.md) before changing anything in `evals/`.

## Commits and reviews

- One logical change per commit, with a message that says why, not only what.
- Do not commit `.env`, `temporal.db`, `runs/` or `evals/results*.jsonl`.
- Judge a change by its diff and its tests, not by the author's description of it.

## Writing style

Applies to answers, code comments, commit messages and docs.

- Write short. Lead with the answer or the change, then the reason if it is not obvious.
- Use one sentence per idea. Cut filler such as "basically", "just", "in order to" and "it's worth noting".
- Use plain words and short lists. Use a table only for comparing several items on the same attributes.
- Name the file, function or command exactly, as a link or in backticks. Give the file path and line, such as `src/harness/tools.py:12`.
- Report results in one or two sentences: what changed, what was verified, what was not verified.
- Keep docs in `docs/` to decisions and surprises. Record the decision and the reason in a few lines, not a narrative of the work.
- Write comments only for a non-obvious why. Do not restate what the code says.

## Agent skills

### Issue tracker

Issues live in this repo's GitHub Issues, through the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default labels: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `CONTEXT.md` and `docs/adr/`. See `docs/agents/domain.md`.
