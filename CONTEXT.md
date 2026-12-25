# Glossary

Words used in this project, with one meaning each. Use these words in code, docs and prompts.

## Agent

**Harness**:
The program around the model: the loop, the tools, the approvals and the CLI.
_Avoid_: agent (for the program)

**Workspace**:
The folder the agent may read, edit and run commands in. Every path the agent gives is relative to it.
_Avoid_: run_id, root, folder, workdir, project folder

**Project instructions**:
The workspace's own guidance for agents, written by its maintainers in `AGENTS.md`.
_Avoid_: rules, memory, context file, system prompt (for this)

**Run**:
One execution of the agent workflow on one task, from the first model call to the final answer.
_Avoid_: session, job

**Step**:
One model call in a run, together with the tool calls it asks for.
_Avoid_: turn, iteration

**Command**:
A shell command line the agent asks to run in the workspace.
_Avoid_: check (for the command itself), script

**Approval**:
The user's yes or no on one command, given before it runs. A command never runs without one.
_Avoid_: confirmation, permission

**Approval policy**:
Who gives approvals in a run: `ask` puts each command to the user; `auto` approves only the commands an eval case lists and rejects the rest.

## Evals

**Case**:
A fixture repository plus its `case.json`: the task, what may change and how the result is graded.
_Avoid_: test case, scenario

**Trial**:
One run of the agent on a fresh copy of a case's fixture.
_Avoid_: attempt, sample

**Batch**:
One invocation of the eval runner: every trial of every selected case, under one id.
_Avoid_: run (for this), eval session
