# The worker runs inside the CLI, one per run

`agent` starts its own Temporal worker in the same process, on a task queue unique to the run (`agent-<workflow id>`), and stops it when the run ends. The workspace is the folder `agent` was started in, and commands inherit the user's shell environment, so the agent works in any project with no setup. The usual Temporal shape, one long-running shared worker, would run every command in the worker's folder and environment, or need the CLI's environment copied into workflow history, where secrets would be stored.

## Consequences

- A run makes progress only while its terminal is open. Approvals need an open terminal anyway.
- Temporal still gives durability: after a crash, starting `agent` again in the same folder resumes the run from history.
- The harness's `.env` is read with `dotenv_values()` and never put in `os.environ`, so commands never see `LITELLM_API_KEY`.
- `invoke worker` stays only for evals, which run unattended.
