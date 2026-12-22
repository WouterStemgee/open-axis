# 0021. A pass-through directory takes its subdirectory's ratings

- **Status**: Accepted
- **Date**: 2026-12-18

## Context

A component's rating per architecture property is the mean of its own rating and its internal
rating (SPEC §9.2.6, ADR 0013). For a directory with no files of its own and a single
subdirectory, the own rating judges a directory that adds nothing: it has no loose files, so its
code breakdown is perfect, and its other graph properties are measured on exactly the code of its
subdirectory. Averaging that perfect code breakdown in halves the distance to 5.5 on every such
level.

Java and Kotlin projects nest their code in such directories by convention:
`android/app/src/main/java/be/acme/app/`. In one Android app, a package with 92 loose files rated
0.6 on code breakdown. Six pass-through directories above it lifted that to 5.2 at the top-level
component, and its architecture rating from 3.5 to 4.7. The system reported a near-perfect
architecture for code its own split proposal called a 1-star flat package.

## Decision

A component with no files of its own and exactly one subcomponent is a **pass-through**
component. It takes its subcomponent's ratings per property as they are, instead of the mean of
its own and its internal rating. Its own measured values and own ratings are still reported.

A component with no files and two or more subcomponents is unchanged: its own rating says the code
is broken down into parts, which is what code breakdown measures.

## Consequences

- Directory chains above a package no longer dilute its ratings. In the Android app above, the
  top-level component falls from 4.7 to 4.6 and the source root `src/main/java` from 4.2 to 4.1;
  `be/acme` and `be` now rate as the package itself (3.5).
- Repositories laid out with deep package paths see lower architecture ratings; flat or shallow
  layouts are unaffected. The change is called out in the changelog.
- `architecture.flatten` is no longer needed to undo this dilution; it remains for changing which
  directories count as components.
- A directory one level up that holds a single build script next to the chain is not a
  pass-through and still takes in its own rating. Whether build scripts count as production code is
  a scope question (SPEC §6), not decided here.

## Alternatives considered

- **Flatten pass-through directories in the layout**: removes them from every view and from
  `maintainability.component_depth`, which changes which directories are top-level components and
  the maintainability component properties with them.
- **Drop the mean of own and internal rating altogether**: departs from the published model, which
  rates every component as a whole and by its parts.
