# 0024. Module coupling counts runtime references; intended hubs are accepted, not exempted

- **Status**: Accepted
- **Date**: 2026-12-21

## Context

On a 95k-LOC TypeScript monorepo, 41 of the 45 high findings left after a refactoring round were
`maintainability/module-coupling` findings on modules that are hubs by design: the database
package's barrel, the drizzle schema files, the zod contracts, the ledger and valuation modules,
the translation function, shared formatters and UI primitives. The team could neither fix them nor
tell which ones measured something real.

Reading the edges behind them showed three counting artefacts in the TypeScript extractor, and one
real effect:

1. **Type references.** A statement that only names a type (`let total: Amount`,
   `interface X extends Base`, `x as Row`, `type R = typeof table`) counted as fan-in. TypeScript
   erases types: such a statement has no runtime dependency on the module, and modules that hold
   only types and inferred schema types (`z.infer<typeof schema>`) collected fan-in from every
   annotation.
2. **Names forwarded from packages.** The database barrel re-exports drizzle's operators
   (`export { eq, and, sql } from "drizzle-orm"`). Re-exports are followed to the defining module,
   but when that module was outside the repository the use fell back to the barrel, which got an
   edge from every query: fan-in 1136 for a 20-line file.
3. **JSX closing tags.** `<Button>…</Button>` across lines counted twice.
4. **Real hubs.** The rest are runtime references: `D()` decimal constructors, `t()` translations,
   table objects in every query, style constants, formatters. A change to any of them reaches all
   its users.

## Decision

1. **Fan-in counts statements that couple at run time.** A TypeScript use as a type or in a type
   query is marked type-only. An edge keeps every statement (its `weight` and lines are unchanged,
   so cycles, entanglement and independence still see type dependencies) and records which ones
   are type-only (`type_only_weight` in the graph export). Fan-in sums the other statements. A
   line with both a type and a value reference counts.
2. **A name forwarded from outside the repository is external.** Its uses give no edge to the
   forwarding module, through `export ... from "pkg"`, an imported package name exported again,
   and `export *` chains.
3. **A JSX closing tag is no reference**; its opening tag is.
4. **No exemption for modules of types and constants.** Type-only modules already reach a fan-in
   of zero by decision 1. A module of constants is runtime coupling: renaming a column or a style
   class reaches every user. The hubs in the evidence also hold functions (table callbacks,
   formatters), so a syntactic "constants only" rule would either hide real coupling or catch
   nothing.
5. **Intended hubs are accepted, visibly.** Accepting a maintainability finding already works as
   for security (`open-axis triage <id> --status ACCEPTED --evidence "path:line sentence"` or
   `update_finding`). Now `analyze` and `ratings` apply triage statuses: `analyze` leaves accepted
   findings out of its candidates and writes their status to its report, `ratings` shows
   `accepted: N` next to each property (and `accepted_findings` in JSON and in
   `maintainability_get_ratings`), and an inline `open-axis: accept maintainability/module-coupling
   -- <reason>` comment may sit on any line of the module. Ratings still count accepted findings:
   accepting records a decision, it does not change the code.

## Consequences

- TypeScript fan-in drops. On the monorepo (same commit, same model): module coupling findings
  134 → 116 (high 41 → 36, medium 50 → 41, low 43 → 39), total fan-in 14 195 → 12 000, the module
  coupling rating 3.21 → 3.29 and maintainability 3.44 → 3.45. The barrel went from 1136 to below
  the threshold, the contracts from 134 to 28, and three UI components from high to medium.
- The 36 remaining high findings are runtime hubs. The team decides per hub: split it, or accept
  it with a reason, which `ratings` then shows.
- Graph exports gain `type_only_weight` per edge; `ratings` JSON gains `accepted_findings`. Both are
  additive.
- Other languages are unchanged. Python annotations under `if TYPE_CHECKING:` are erased too but
  are not marked yet.
- `tests/fixtures/coupling/typescript` holds the expected numbers: fan-in 13 before, 8 after.

## Alternatives considered

- **Drop type-only references from the graph**: cycles of type imports and dependencies on shared
  types between components are real design facts that the architecture properties should keep.
- **Discount type references in every language**: in Java, C# and Kotlin a type reference loads
  the class at run time; changing the calibrated model for them needs its own evidence.
- **A configured list of hub modules**: an unexplained exemption; acceptance with evidence in the
  ledger is reviewed like code and keeps the finding visible.
