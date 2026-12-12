# AGENT.md

Guidance for agents (and people) changing Python code in this repo. The project idea and architecture are in [README.md](README.md); this file covers how to write the code. [GLOSSARY.md](GLOSSARY.md) defines the words used in the project; use them with those meanings.

## Structure

- Keep pure logic in plain functions in `src/tools.py`-style modules: no Temporal, no network, no model calls. They are testable without a server.
- Put anything that touches the outside world (files, model calls, subprocesses, clock) in activities. Workflows only decide.
- Keep the Temporal workflow deterministic: no `datetime.now()`, `random`, file I/O or network inside it.

## Style

- Type-hint every public function and every function signature in `src/`. Use `from __future__ import annotations` only if a forward reference needs it.
- Use `pathlib.Path`, not string paths. Use `encoding="utf-8"` on every text read and write.
- Use f-strings. Use `with` for files and other resources.
- Use `is None` and `is not None` for optional checks. Never use mutable default arguments; use `None` and create the value inside.
- Name things by what they hold: `project_root`, not `p` or `d`. Booleans read as questions: `is_file`, `has_edits`.
- Keep functions short enough to read without scrolling. When a function needs a comment to explain its steps, split it instead.
- Format with `ruff format` and lint with `ruff check`, if installed. Keep a line length consistent with the code around you.

## Errors

- Raise specific exceptions with a message the caller can act on. The message names the input and says how to recover, as in `existing_file`, which lists the available files.
- Catch an exception only where you can handle it or add context. Re-raise with `raise ... from exc` when you wrap one.
- Never use a bare `except:` or `except Exception: pass`.
- Treat model output, file contents and command output as untrusted. Validate them at the boundary, and keep the validation in code, not in the prompt.

## Paths and safety

- Resolve every user- or model-supplied path against the workspace with `safe_path`. Never open a path that has not passed through it.
- Write files through a temp file and `os.replace`, so a crash never leaves a half-written file.
- Keep secrets in environment variables loaded from `.env`. Never log them, print them or put them in an exception message.

## Retries and idempotency

- Make any step that may be retried safe to repeat. Compute first, apply second.
- Retry in one place only: Temporal. Do not add retry loops inside the model client or the tools.

## Logging and output

- Use `logging` in library code, not `print`. `print` is only for the CLI's user-facing output.
- Log what happened and which run it belonged to. Do not log whole file contents or full model responses.

## Dependencies

- Pin every dependency in `requirements.txt` with `==`. Add a new one only when the standard library cannot do the job.
- Before upgrading `litellm`, `temporalio` or `openai`, check their advisories, as the README explains.

## Tests

- Add a unit test for each new tool in `tests/`, named `test_<module>.py`. Keep tests out of `src/`.
- Test the failure path as well as the success path: bad paths, zero matches, two matches, empty input.
- Make tests independent of order and of the network. Use `tmp_path` for files.
- Run the tests before committing. Run the evals before and after any change to prompts, tools or models. Read [evals/AGENTS.md](evals/AGENTS.md) before changing anything in `evals/`.

## Commits and reviews

- One logical change per commit, with a message that says why, not only what.
- Do not commit `.env`, `temporal.db`, `runs/` or `evals/results*.jsonl`.
- Judge a change by its diff and its tests, not by the author's description of it.

## Writing style

Applies to answers, code comments, commit messages and docs.

- Write short. Lead with the answer or the change, then the reason if it is not obvious.
- Use one sentence per idea. Cut filler such as "basically", "just", "in order to" and "it's worth noting".
- Use plain words and short lists. Use a table only for comparing several items on the same attributes.
- Name the file, function or command exactly, as a link or in backticks. Give the file path and line, such as `src/tools.py:12`.
- Report results in one or two sentences: what changed, what was verified, what was not verified.
- Keep docs in `docs/` to decisions and surprises. Record the decision and the reason in a few lines, not a narrative of the work.
- Write comments only for a non-obvious why. Do not restate what the code says.
