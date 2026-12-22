# 0034. Hooks check code in a worker process

- **Status**: Accepted
- **Date**: 2026-12-22

## Context

A hook promises to stop at `agent.budget_seconds` (SPEC §12.1). It ran the check in a thread and
stopped waiting when the time was up. Python lets only one thread run at a time, and a regular
expression match does not give up its turn: a pattern from the repository's `open-axis.toml` that
backtracks for hours kept the waiting thread from ever waking, so the hook hung until the agent
killed it. The same holds for any single long call in C code.

The budget has to hold on Windows, macOS and Linux, a hook has to exit 0 with a one-line notice when
it gives up, and starting Open Axis takes about half a second, so it cannot happen twice.

## Decision

The hooks that check code (`post-edit`, `stop`, `pre-commit`, `pre-push`) run in a worker process.
The process the agent started imports only the standard library, starts the worker, waits for it
and passes its output on.

Once the worker has read the configuration, it announces the output to print if it does not finish,
and starts `faulthandler`'s timer half a second beyond the budget. That timer is a thread outside
the interpreter, so nothing the check does can hold it up; it ends the process. The waiting process
then prints the announced notice and exits 0. The existing thread still ends an ordinary slow check
at the budget itself, with the session state saved.

`prompt` and `session-start` match no patterns from the repository and stay in one process.

## Consequences

- No hook outlives its budget by more than about half a second, whatever the repository holds.
- A worker that crashes no longer fails the hook: the notice says how the check ended.
- A hook that checks code starts a second, almost empty Python process: about 50 ms on a laptop.
- The worker ends itself, so it cannot stay behind when the agent kills the waiting process.
- `open-axis check` and the MCP server have no time budget, so there a pathological pattern still
  runs until it is interrupted.

## Alternatives considered

- **A linear-time regular expression engine for configured patterns**: a new binary dependency that
  does not support lookaheads, and it leaves every other long call unbounded.
- **Rejecting patterns that may backtrack**: a heuristic, wrong in both directions.
- **An alarm signal in the main thread**: interrupts a match on macOS and Linux, not on Windows.
- **The timer without a second process**: it can only end the process with status 1, which makes a
  git hook stop the commit, and it cannot print the notice.
- **A full second process that is killed from outside**: loads Open Axis twice.
