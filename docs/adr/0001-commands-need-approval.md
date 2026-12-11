# Commands run through a shell, gated by approval, never retried

`run_command` passes the model's command line to PowerShell (`powershell -NoProfile -Command`) in the workspace. Nothing runs without an approval: from the user at the CLI (`ask` policy), or, in evals, from the case's exact list of allowed commands (`auto` policy). We chose approval over an allowlist or a container because a human can judge any command, and a shell because models write shell syntax (pipes, `&&`) and an argument list would break it. The activity has `maximum_attempts=1`: a command may not be safe to repeat, so after a worker crash the model is told it did not finish and decides itself.

## Consequences

- Approval is the only boundary. The command runs with the user's rights on the host, so `auto` must stay an exact-match list, never "approve all".
- The command inherits the user's shell environment. The harness's own `.env` secrets never enter it ([ADR 0002](0002-worker-runs-inside-the-cli.md)).
- A container sandbox is still open as later work; it would add a boundary, not replace approval.
