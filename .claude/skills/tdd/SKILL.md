---
name: tdd
description: Test-driven development for this repo. Use when adding or changing a tool, activity, workflow helper, or any Python behavior in src/harness/, or when the user asks for TDD, red-green-refactor, or tests first.
---

# Test-driven development

Write the failing test first, watch it fail for the right reason, then write the least code that passes. Refactor only while the tests stay green.

Follow [AGENTS.md](../../../AGENTS.md) for code style, layout, and test rules. This skill covers the cycle.

## When to use

- A new tool, activity, or pure helper in `src/harness/`.
- A behavior change to an existing function.
- A bug fix: write a test that reproduces the bug first.

Skip the cycle only for pure config or docs changes, and say so.

## The cycle

1. **Pick one behavior.** State it in one sentence, such as "`safe_path` rejects a path outside the workspace".
2. **Red: write one test.** Put it in `tests/test_<module>.py`, not next to the code in `src/harness/`. Cover the success path and the failure path (bad path, zero matches, two matches, empty input).
3. **Run it and confirm it fails.** The failure must be the expected one: an `AssertionError`, or a missing function you are about to add. A `SyntaxError`, `ImportError` from a typo, or a fixture error is not a valid red. Fix the test setup first.
4. **Green: write the minimum code.** Only enough to pass this test. Do not add options or branches that no test asks for.
5. **Run the whole suite.** Every test must pass, not just the new one.
6. **Refactor.** Clean up names, split long functions, remove duplication. Run the tests after each change.
7. **Repeat** for the next behavior.

## Rules

- One failing test at a time. Do not write a batch of tests before any code.
- Test behavior through the public function. Do not assert on private helpers or call order.
- Put pure logic in plain functions. Test them with no Temporal, network, model, or clock.
- For activities, test the logic in a plain function and keep the activity a thin wrapper.
- Workflows are deterministic. Test them with the Temporal test environment, not with real time or I/O.
- Use `tmp_path` for files. Keep tests independent of order and of the network.
- Never delete or weaken a test to make it pass. If the test is wrong, fix it and say why.
- Do not mock what you own. Mock only the outside world: model calls, network, subprocesses.

## Commit

- Run `invoke check` first. It covers lint, format, types and tests.
- Commit when the test and the code pass together, as one logical change.
- The commit message says why the behavior is needed.
- Run the evals before and after any change to prompts, tools, or models (see AGENTS.md).

## Report

When done, say in one or two sentences what changed, which tests were added, and the result of the full run. If a step was skipped or a test could not run, say so.
