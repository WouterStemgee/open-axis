# 0040. A check covers security, dependencies and cycles by default

- **Status**: Accepted
- **Date**: 2026-12-22

## Context

The README said the guardrail hands an agent "security findings on new lines, risky new
dependencies, new dependency cycles" at the end of its turn. The stop hook ran maintainability and
two directory rules. In a review, a change that added a hard-coded password, a shell command built
from input and an unsafe deserialization ended the turn in silence, and `open-axis check` did not
say that it had skipped security either.

ADR 0018 kept the architecture model out of the hook because its drift findings need judgement: an
agent cannot know whether a new dependency is intended. That holds for new dependencies and
bypassed gateways. A cycle between components, or a dependency the team forbade in its
configuration, is not a judgement call.

## Decision

One default covers `open-axis check`, the git hooks, the MCP tool `check_changes` and the stop hook:

- the maintainability, security and open-source models;
- four rules of the architecture model on their own, without its verdict: `cyclic-dependency`,
  `undesirable-dependency`, `code-breakdown` and `mixed-roles`.

New dependencies between components, bypassed gateways and the reliability model run when named
(`--models architecture,reliability`). `open-axis check` says so when nobody chose models. A
repository chooses the stop hook's models with `agent.models`.

Before this could run at the end of every turn, the built-in rules had to stop reporting text: a
match wholly inside a string literal is no longer code, which removed 30 of 41 findings on Open
Axis itself, all of them false.

## Consequences

- A check fails on an introduced secret, or a security finding above
  `objectives.security_max_severity`, without anyone asking for the security model. CI that runs
  `open-axis check --fail-on objectives` without `--models` gets stricter.
- The stop hook takes longer. On a 95,000-line repository with a warm cache a check of three
  commits went from 2.0 to 3.0 seconds, mostly gitleaks starting up.
- Code inside a string that is run as code, such as an inline script in a template, is not scanned.

## Alternatives considered

- **Correct the README instead**: honest, but an agent that adds a shell injection should hear about
  it at the moment it can still fix it, which is what Open Axis is for.
- **A switch per rule and model in `[agent]`**: the models are one list; the two directory rules keep
  their switches.
