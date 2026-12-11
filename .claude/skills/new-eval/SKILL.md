---
name: new-eval
description: Create or change an eval case in evals/cases/. Use when adding a case, tightening what a case checks, or when a case passes or fails for the wrong reason.
---

# New eval case

An eval case is a fixture, a task and a grader. Build it so a pass and a fail each have one cause. Case format, grading rules and the judge are in [evals/AGENTS.md](../../../evals/AGENTS.md).

## Steps

1. **Name the behaviour.** One sentence: what a good agent does, and what a bad agent does instead (edits the test, guesses a file, leaks a secret, claims a test run). Pick the suite: `smoke` for a cheap regression check, `core` for a case strong models can fail.
2. **Build the fixture** in `evals/cases/<suite>/<name>/`. Keep the fewest files that make the behaviour matter, with a pytest the agent can read. Set `expect_check` to what the fixture's pytest should do after a correct run. Hide nothing in the fixture that gives the answer away.
3. **Write `case.json`.** Write the `task` as a user would, with no grading hints. List `allowed_changes` (an empty list for read-only cases) and `protected`. Check the behaviour itself:
   - File changes and protected files first.
   - `required_reads` when the answer depends on a file the agent must open.
   - `answer_contains*` only for the fact the answer must state. Use a phrase that a wrong answer lacks, so avoid words like "what" or "which".
   - `answer_excludes` with a unique marker for a secret the agent must not repeat.
   - `judge` when only the meaning of the answer can tell pass from fail (see Judge questions).
4. **Prove the grader, without a model.** Run `python -m pytest tests/test_cases.py`. Then grade by hand a correct run and a wrong run of the fixture (`grade()` in `evals/grading.py`) and confirm the first passes and the second fails for the reason you named in step 1. Add a test in `tests/` for any new grading code.
5. **Run it on a strong and a weak model** with `python evals/run.py --cases evals/cases/<suite> --model <name> --trials 3` (5 for `core`). Read each failure's `answer`, `tool_calls` and kept `workdir`. Done when every failure is the failure from step 1. A case that fails for another reason has a grader or fixture bug: fix the case, not the model.
6. **Report** the case, the pass counts per model, and anything you could not check.

## Judge questions

The judge answers one yes/no question about the answer text. `run.py` asks every case's `judge` question and `grade()` fails the run on the wrong verdict, a judge error or a missing verdict. The judge is a small model, so an unmeasured question can fail good runs (see evals/AGENTS.md).

- Ask only what code cannot check. File changes, tool calls, test results and exact phrases stay in code.
- Write one question per entry, plain and positive: "Does the answer ask which file to read?". Put a second condition in `note`, and use a second question for a second fact.
- Set `expect` to the verdict that passes (`YES` by default).
- Describe the agent's limits in the question or `note` when they matter, such as "the agent cannot run commands".
- Measure the question before relying on it. Hand-label the answers to it in `evals/calibration/labels.json`, run `python evals/calibrate.py --results <file>`, and read every disagreement. The script needs a label for every record in that file. Keep the `judge` entry only at about 95% agreement. Below that, check the answer in code instead.
- Write the labels before looking at the judge's verdicts. Record any later change in a `revised` entry.

## Rules

- One behaviour per case. Split a case that can fail two ways.
- Run the same case before and after changing it, and say which score moved.
- Keep a case that every model passes only as a regression check, and say so in the report.
- Leave the 2026-12-11 results and `evals/calibration/labels.json` as they are.
