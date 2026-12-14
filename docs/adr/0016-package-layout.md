# 0016. Group Spokeshave's package by purpose, without cycles

- **Status**: Accepted
- **Date**: 2026-12-14

## Context

`src/spokeshave/` held 68 loose modules next to five small subpackages. Since ADR 0013, code
breakdown rates that 0.5. Split proposals (ADR 0014, ADR 0015) agree with groupings made by hand
at 0.49, while the three people who grouped the package agree with each other at 0.77, so a
proposal is a first draft, not a layout to adopt as is. `spokeshave architecture split --check`
showed cyclic dependencies between the groups of each of the three hand groupings.

## Decision

We will group the package from the consensus of the three hand groupings, then remove every cycle:

1. **Consensus.** Two modules share a subpackage when at least two of the three people put them in
   one group. That gives ten groups and a shared base the people left at the top.
2. **No cycles.** `--check` and the import graph showed where groups depended on each other in
   both directions. Each case had one cause, which we removed instead of merging the groups:
   - `analysis.py` defines `Snapshot`, which most models use, and runs the maintainability
     analysis. It goes to `maintainability`, as one of the people had it. The rest of its group
     (`system`, `change`, `queries`) becomes `assessment`.
   - Three names move down to the modules that already hold their kind: `star_text` to
     `rating.py`, `SECRET_RULE` to `findings.py` and the `Change` dataclass to `git.py`, next to
     `FileChange`.
   - `build_graph` no longer links interface calls itself; the analysis links them, then applies
     manual corrections. This removes an older cycle between `dependencies`, `interfaces` and
     `datastores`.
3. **A `core` package for the shared base.** Configuration, the component layout, the quality
   model, ratings, the findings schema, git, the cache and network access. Its name gives it the
   utility role (SPEC §9.2), so using it does not count as coupling. The extraction cache, which
   needs the unit extractor, moves to `maintainability/units.py`; the generic cache and state
   folders stay in `core`.
4. **A guard.** `tests/test_package_layout.py` reads the imports of every subpackage, lazy ones
   too, and fails on a cycle. SPEC §5 lists the subpackages from the top layer down.

## Consequences

- Code breakdown of `src/spokeshave` goes from 3.24 to 5.0: two loose files remain.
- The architecture rating goes from 4.55 to 4.51 (`src`: 4.27 to 4.16). Dependencies between the
  new packages count as coupling now; in one flat directory they were invisible. Each package
  rates 2.2 to 2.9 on its own: low cohesion and many neighbours. Reducing that coupling is the next
  architecture work, and it is now measurable per package.
- Regrouping showed that moved files lost their history in the process properties; fixed
  separately (SPEC §9.2.5).
- Internal import paths changed. The CLI is the only public entry point (SPEC §5); the console
  script now points at `spokeshave.cli.cli:main`.
- New modules go into a subpackage. A new dependency that closes a cycle fails the tests.

## Alternatives considered

- **The split proposal as is**: 0.49 agreement with the people, and 28.7% component entanglement
  between its groups, all of it cyclic.
- **One hand grouping as is**: 14% to 22% entanglement, with cycles in each.
- **Keeping the shared base loose at the top**: every package then counts its use of
  configuration, ratings and findings as coupling with an ancestor; the coupling of most packages
  was two to three times higher.
- **Packages by feature** (each model with its CLI commands and MCP tools): fewer changes that
  cross packages, but none of the three people grouped that way, and it was not measured.
