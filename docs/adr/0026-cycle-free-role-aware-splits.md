# 0026. Propose splits without new cycles, by role, and from the user's seeds

- **Status**: Accepted
- **Date**: 2026-12-21

## Context

Split proposals (ADR 0014, ADR 0015) were used on a TypeScript monorepo, and the field feedback had
four complaints:

- **Cycles.** For `packages/core/src` (72 loose files) the proposal reported six cycles between its
  own groups (`index -> analytics`, `positions -> analytics`, `positions -> index`, …). A person
  who follows it creates subdirectories that depend on each other.
- **Groups made of a name.** For a 19-file React directory it proposed `block/` for
  `DividendBlock`, `GainsBlock` and `TobBlock`, which share the word Block but never reference
  each other (0 references inside), and that group made a cycle with `overview/`. In the core
  package, `devices.ts` and `plans.ts`, which no file of the package uses or is used by, joined
  `tax/` on their wording.
- **Roles.** The same React directory kept `model.ts` and `styles.ts` at the top because much of
  the directory uses them. The repository's own hand-made split of a sibling directory has
  `plan/model/` for logic and hooks, `plan/ui/` for styles and small shared views, and a folder
  per part for the other views.
- **No way to say what is known.** A user who knows two groups cannot ask for the rest.

On the split benchmark (ADR 0015) the proposals put 24 cycles between their groups in all and
made 12 groups without a reference inside. The real subdirectories of seven of the nine open
packages have no cycle between them; the three hand groupings of Open Axis's package have 14, 7
and 8. When Open Axis's maintainers did split that package (#103), they did so without cycles.

The benchmark's commit for Open Axis's own package, `f16fc80`, no longer exists after the
history was rewritten for the public release; the same tree is commit `f83cd1a`.

## Decision

We will change split proposals (SPEC §9.2.8) as follows:

1. **No new cycles.** A merge is skipped when it would put two groups on a cycle that were on none
   together before. Families and seeds can depend on each other from the start; then the proposal
   says so before its groups (`cycle_free: false` and a warning line in the text view).
2. **Names weigh, but do not make groups alone.** A family whose files never reference each other
   dissolves, and a file that references no other loose file and that no loose file references
   joins no group. Words still weigh in the similarity of the files they are in.
3. **Seeds.** `--seed GROUPING` (MCP: `seed`) starts the proposal from the user's groups, which
   keep their names and grow like families; `top` lists files that stay.
4. **Role groups.** Where roles are obvious (every file a script of a user interface, at least two
   views and two others), logic and hooks form a `model` group and styles and widely used views a
   `ui` group, each holding only what can close no cycle with the views. They take the folder name
   the repository uses most among `model`, `models`, `logic`, `domain` and `ui`, `views`, `view`.
   Other files no longer stay for being shared there, and views merge only along references, so
   each part's views end up together.
5. **Names.** A group named after a file drops a generic last word (`OverviewParts` names
   `overview`), and a name is written as the repository writes a directory of that name (`report`
   becomes `reports` where only `reports/` exists).

The benchmark script also reports, per case and in all, the cycles between the proposal's groups
and its groups without a reference inside, and pins Open Axis's package at `f83cd1a`.

## Consequences

Measured with `scripts/split_benchmark.py` (pairwise F1; cycles and indirect cycles between the
proposal's groups; groups without a reference inside):

| | Mean F1 | Open Axis vs hand | Cycles | Groups without references |
|---|---|---|---|---|
| ADR 0015 | 0.437 | 0.49 | 24 | 12 |
| This ADR | 0.427 | 0.42 | 3 | 2 |

| Case | F1 before | F1 after |
|---|---|---|
| open-axis (hand) | 0.486 | 0.419 |
| gson | 0.387 | 0.391 |
| guzzle | 0.484 | 0.521 |
| httpx | 0.222 | 0.222 |
| ky | 0.463 | 0.498 |
| spring-petclinic | 0.436 | 0.472 |
| zustand | 0.712 | 0.712 |
| flask | 0.174 | 0.091 |
| chi | 0.204 | 0.145 |
| sinatra | 0.800 | 0.800 |

- Cycles between proposed groups fall from 24 to 3 (all three between families that depend on
  each other from the start, and now announced first). The recovered subdirectories of guzzle, ky
  and spring-petclinic are matched better.
- Mean F1 drops by 0.01. Most of the drop is Open Axis against groupings that themselves hold 7 to
  14 cycles each: a cycle-free proposal cannot agree with them there. Flask and chi lose pairs
  that the old proposal found by words alone. We accept this: a proposal that a person follows
  should not create subdirectories that depend on each other, and should not group files that do
  not use each other.
- On the field directories: `packages/core/src` gets ten groups with no cycle between them, and
  `devices.ts` and `plans.ts` stay at the top; the React directory splits into `overview/`
  (Overview, its parts, the three blocks, the deadlines), `report/` (three reports and their
  parts), `model/` and `ui/`, with no cycle. A fixture copies that directory
  (`tests/fixtures/split/web`); the previous algorithm gives it `block/` with 0 references inside,
  leaves `model.ts`, `styles.ts`, `Tip.tsx` and `Exemptions.tsx` at the top, and a cycle between
  `block/` and `overview/`.
- The benchmark has no user-interface case: role groups are measured on the field directory and
  the fixture only. Their rules read file names and extensions, so other UI conventions (Angular's
  `.component.ts`, Svelte stores) are not recognised and the proposal behaves as before.
- Each skipped merge costs one search for strongly connected components; on the largest benchmark
  case (77 files) a proposal still takes well under a second.
- New public names: the CLI option `--seed`, the MCP argument `seed`, the JSON field `cycle_free`.

## Alternatives considered (measured on the benchmark)

- **A penalty instead of skipping** (re-queue a merge that adds a cycle at a fraction of its
  similarity): at 0.5, mean F1 0.441 with 9 cycles; at 0.75, 0.442 with 14. Better agreement with
  the hand groupings, but cycles remain that nobody asked for.
- **Dissolving only last-word families without references** (`Block`, `Report`): mean F1 0.434,
  but 11 groups without references, and first-word families such as `overview` stay together on a
  name alone.
- **Dropping every final group without a reference inside**: mean F1 0.404; httpx falls to 0,
  because its transports belong together without referencing each other.
- **Merging only clusters that reference each other, everywhere**: mean F1 0.33; zustand falls
  from 0.71 to 0.08. Kept only for views in a directory with role groups.
- **A separate similarity for shared words in file names** (weights 0.05 to 0.2): no gain on the
  benchmark and no change on the field directories.
