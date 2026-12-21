# 0032. Scan transitive dependencies for vulnerabilities by default

- **Status**: Accepted
- **Date**: 2026-12-21

## Context

Open-source health scanned only direct production dependencies unless `open_source.transitive` was
on. In a TypeScript monorepo that meant 19 packages were checked for known vulnerabilities while
the pnpm lockfile held over a hundred more that ship with the application. Field feedback called it
the biggest gap against `pnpm audit` and osv-scanner: a vulnerable package two levels down is as
exploitable as a direct one.

Turning `open_source.transitive` on by default would also count every transitive license, and the
license rating's step table (at most one or three dependencies at a risk) was made for the
dependencies a team chooses, not the ones its dependencies choose.

## Decision

A new setting, `open_source.transitive_vulnerabilities`, defaults to true: transitive dependencies
from lockfiles and SBOMs count for vulnerability risk. `open_source.transitive` keeps its meaning
and default (false); when on, transitive dependencies also count for license risk. Neither setting
makes them count for freshness, activity, stability or management. Registry data (licenses,
withdrawn versions, release history) is looked up only for the dependencies whose license,
stability or history counts, so the default adds OSV queries, not registry calls.

## Consequences

- Vulnerability findings and the vulnerability rating cover the whole production dependency tree.
  Repositories with vulnerable transitive dependencies see new findings and may see a lower
  rating; the change is called out in the changelog.
- Inventories, `open-axis open-source` and the dependency count in `ratings` include transitive
  dependencies.
- `transitive_vulnerabilities = false` restores the old behaviour.

## Alternatives considered

- **Turn `open_source.transitive` on by default**: also moves license ratings, for dependencies the
  team did not choose.
- **A separate "transitive vulnerabilities" rating**: splits one risk over two numbers.
