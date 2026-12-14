# 0018. The stop hook warns about files added to flat directories

- **Status**: Accepted
- **Date**: 2026-12-14

## Context

ADR 0017 added `architecture/code-breakdown` to the change check: a change that adds a file to a
directory with more than 10 loose files. It runs with the architecture model, which the agent hooks
do not run: its dependency drift findings (new dependency, bypassed gateway) need a person's
judgement more often than an agent's. Directories become flat during agent sessions, one file at a
time, which is when a warning helps and when nobody runs the architecture model.

## Decision

We will let the stop hook run the code-breakdown rule on its own, next to maintainability, unless
`agent.code_breakdown = false`. The change check accepts `architecture/code-breakdown` as a check
name: alone it reports its findings without an architecture verdict, and with the architecture
model it is part of that model. Reports show the finding's message, which names the directory and
the `open-axis architecture split` command, instead of only its numbers.

## Consequences

- An agent that adds a file to a flat directory hears about it at the end of its turn, with the
  command that proposes subdirectories. Like every stop-hook finding it is advisory (ADR 0003).
- A directory that is flat on purpose, such as database migrations, warns on every added file
  until it is excluded from the scope, declared as a component, or the setting is switched off.
- The other architecture findings stay out of the hooks.

## Alternatives considered

- **Running the whole architecture model in the stop hook**: drift findings would reach agents
  that cannot judge whether a new dependency is intended.
- **A separate hook event for new files**: the stop hook already sees the whole change, and a
  second event would need its own budget and state.
