# 0022. Report flat directories in every analysis

- **Status**: Accepted
- **Date**: 2026-12-21

## Context

Code breakdown rates a directory with many loose files low (ADR 0013), split proposals show how to
group them (ADR 0014), and the change check warns when a change adds to one (ADR 0017). None of
these reached what people and agents read first.

In a 96k-LOC TypeScript monorepo, `architecture split packages/core/src` reported 72 loose files
and a code breakdown of 0.5 (1★), and `apps/web/src/ui` 38 files at 0.8 (1★). Yet:

- `findings` had no entry for either: code breakdown was a finding only in the change check, and
  the files had been added long before.
- `architecture worst` ranks by structure rating, the geometric mean of five graph properties.
  The package's good coupling and cohesion lifted its structure rating to 2.7, behind 20 smaller
  components at 1.2 to 1.6. `worst` returns at most 20, so `--count 200` showed none of them and did
  not say it had stopped at 20.
- The system's architecture rating read 4.1 (4★). Ratings aggregate by LOC up the tree, and one
  directory above, `packages/core`, held a 2-LOC configuration file next to `src`, so it was not a
  pass-through (ADR 0021) and averaged in its own perfect code breakdown.

The team found the flat directories by eye, after an agent had reported the refactoring done.

## Decision

1. **A finding per flat directory.** Every analysis (`analyze`, `findings`, reports, the MCP
   finding tools) reports `architecture/code-breakdown` for each directory component with more
   loose files than the model's limit. The rule ID and fingerprint are the change check's, so a
   triage decision holds for both. The finding is located at the directory's first loose file
   with the next ones as related locations, and its weight is the LOC of its loose files divided
   by the system's LOC, as for maintainability findings: it ranks among them by how much code it
   covers.
2. **Severity by stars, in both places.** `low` while the directory rates three stars or more
   (11–15 loose files with the default model), `medium` at two stars (16–22), `high` at one star.
   ADR 0017 stopped at `medium`; a directory at one star is as far from the guideline as a very
   high risk unit.
3. **Flat directories next to the rankings.** `architecture worst` and
   `architecture_get_worst_dirs` keep ranking by structure rating, and add `flat`: the directories
   over the limit at or below the path, most loose files first. `architecture findings` and
   `architecture_get_findings` add the same list with severities. `ratings` lists the five flattest
   directories under the architecture rating, and its JSON lists all of them. The text of `worst`
   says when it shows fewer components than there are, and the limit of 20.

The ratings themselves do not change.

## Consequences

- A repository's findings now include one per flat directory. Flat directories with many lines of
  code rank near the top of the default finding order.
- The change check reports `high` instead of `medium` for a change that adds to a directory at
  one star.
- Agents that read `findings`, `ratings` or `worst` see flat directories without asking for a
  split proposal first.
- A 2-LOC file next to a package still stops a directory from being a pass-through. That is a
  rating question left open here; the flat directory below it is now visible either way.

## Alternatives considered

- **Rank `worst` by the lowest of structure and code breakdown**: mixes two orders in one list and
  changes the meaning of a ranking agents already use.
- **Lower the system rating for flat directories**: changes ratings that the published model
  defines, to fix what is a visibility problem.
- **Report only in `ratings`**: findings are what agents work through and triage.
