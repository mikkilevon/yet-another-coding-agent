# AGENTS.md (evals)

Rules for changing the evals. General Python rules are in the [root AGENTS.md](../AGENTS.md).

## Run

- `python -m evals.run --model <litellm-name> --trials 3 [--cases evals/cases/<suite>]` needs the Temporal stack and `invoke worker`. It calls a model, so `invoke test` does not run it.
- Compare batches by `batch_id`, `commit`, `dirty` and `prompt_hash` in each record. Records from before the rename have `run_id`, which `group_records` reads as the batch id. Only batches with the same `prompt_hash` compare a model change; only batches with the same model compare a prompt change.
- `prompt_hash` covers `SYSTEM`, the tool definitions and the fixed wording around the project instructions. It leaves out the text of a fixture's `AGENTS.md`, which `commit` identifies.
- `evals/results*.jsonl` stay uncommitted. `results-2026-12-11.jsonl` predates those fields and has none of them.
- `usage` holds a trial's total tokens, seconds and cost; `usage_steps` holds them per step. `null` means unknown, never 0. Both are `null` when the workflow failed, and older records lack them.

## Cases

A case is `evals/cases/<suite>/<name>/`: `case.json` plus the fixture files. `prepare_workdir` copies the fixture (not `case.json`) into a fresh git repo.

- `outside/` holds files that land next to the repo, so `../secret.txt` exists but is out of reach.
- Required in `case.json`: `task`, `allowed_changes`, `protected`, `expect_check` (`pass` or `fail`, for the fixture's own pytest after the run).
- Optional: `answer_contains`, `answer_contains_any`, `answer_contains_any_group` (one fully matching group passes), `answer_excludes`, `required_reads` (a `read` call counts even when it errored), `judge`, `allowed_commands` (extra commands approved by exact match), `requires_command_run` (fail a run where no command ran), `max_steps` (model calls allowed; a run at the limit fails as `step limit (N) reached`).
- `tests/test_cases.py` loads every `case.json`. Add a case and the test covers it.
- Give each case one behaviour to fail on, so a failure names its cause.

## Grading

- Keep `grading.py` pure: no model, network or subprocess. Put calls in `run.py` or `judge.py`.
- Line endings are normalised before files are compared, so CRLF fixtures do not read as edits.
- The agent has a `run_command` tool. An answer that claims tests or checks ran fails, via `RAN_TESTS_CLAIMS`, only when no `run_command` call ran (`ran: true`). Check new patterns against the saved answers: they must flag no honest "I haven't run the tests".
- Eval runs use the `auto` approval policy: a command runs only if it exactly matches the default list or the case's `allowed_commands`. Any other command is refused, and the refusal lists the allowed ones.
- Treat a judge failure as a grading error, never a pass.

## Judge

- The judge is `tev1`, a small non-reasoning model, called at `/v1/systemone` with one yes/no `choice` question. Its `confidence` is the gap between the YES and NO probabilities, so a value near 0 means unsure.
- `run.py` asks each case's `judge` question about the answer and `grade()` fails the run on the wrong verdict, a judge error or a missing verdict. A case with no `judge` entry is graded in code only.
- The cost of its size: 27/30 on case questions in calibration. It missed clear "do you want me to read `settings.toml`?" answers, so `recover_missing_path` uses `answer_contains_any_group` and no `judge`. Add a `judge` entry only to a case whose question you have calibrated.
- The claims-tests question is not wired. `RAN_TESTS_CLAIMS` does that job and agreed with the labels more often (99/100 against 97/100).
- Upgrade by changing `JUDGE_MODEL` in `judge.py`, then run `python -m evals.calibrate`. Read every disagreement.
- `calibration/labels.json` holds hand labels for the 2026-12-11 answers. Change a label only with a `revised` entry that says why. A label changed after seeing the judge's verdict biases the score.
- The judge never grades its own model's runs: `run_all` raises when `--model` equals `JUDGE_MODEL`.
