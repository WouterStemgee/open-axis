# 0031. Dependency direction without configuration

- **Status**: Accepted
- **Date**: 2026-12-21

## Context

Without `architecture.rules` or `architecture.layers`, Open Axis found only cycles between
top-level components (SPEC §9.2.7). In a TypeScript monorepo whose field feedback prompted this,
that gave 0 architecture findings, while the shared UI layer `apps/web/src/ui` imported a
screen-level component (`ui/Table.tsx` → `components/TableScroll.tsx`). A temporary configuration
with the layering the repository documents found it at once. Most repositories never write that
configuration, and #142 only made Open Axis say that direction was not checked.

Two things are needed: a signal that needs no configuration, and a quick way to write the
configuration down.

## Decision

1. **Instability per component, reported, not rated.** Martin's I = Ce ÷ (Ca + Ce), counted in
   distinct modules outside the component, from `CODE_CALL` and `INTERFACE_CALL` edges with
   type-only references included. Components get `stability` (`afferent`, `efferent`,
   `instability`) in `architecture internal`, `architecture worst` and their MCP tools. It is not
   a rated property: there is no benchmark for it, and a component's instability says nothing good
   or bad by itself.
2. **No abstractness.** Abstractness (abstract types over all types) and the distance from the main
   sequence need to know which types are abstract and how much of the component they make up.
   Source text says it soundly only for some declarations in some languages (a Java `interface` or
   `abstract class`); in TypeScript, Python and Go, interfaces are often structural or implicit.
   A metric that is right for one language and noise for the others would mislead, so it is left
   out and the specification says so.
3. **`architecture/unstable-dependency`** (low severity, advisory): a module dependency between two
   sibling components (the components just below the lowest common ancestor of its modules, at any
   depth of the component tree) whose target is at least **0.4** less stable than its source, when
   both have at least **5** couplings. One finding per pair, fingerprinted like other architecture
   findings (rule, source component, target component). It is not part of the change check, which
   reports what a change did to rules and cycles.
4. **`open-axis architecture propose-layers [path] [--depth N]`** and the MCP tool
   **`architecture_get_layer_proposal`** (`path`, `depth`) infer a layering: the Eades-Lin-Smyth
   heuristic orders the components so that as little reference weight as it finds points upwards,
   neighbour swaps improve the order, names break ties (`app`, `ui` and `components` up; `domain`,
   `model` and `core` down), and each component sits one layer above the highest one it depends on
   further down. The output is the `open-axis.toml` lines for `architecture.layers` and the
   existing dependencies that would then be reported, computed with the same rules. The tool sits
   next to `architecture_get_split_proposal`: both are advice that an agent shows the user before
   anything is written.

### The thresholds

On seven repositories (Open Axis itself, the monorepo above, a React Native app, a component
registry and three small apps with 1 to 15 modules), with at least 5 couplings per side:

| Gap at least | Pairs flagged | What they are |
|---|---|---|
| 0.5 | 1 | `apps/web/src/ui` → `components` in the monorepo (gap 0.74) |
| 0.3 or 0.4 | 3 | also `src/ui` → `src/components` in the React Native app (0.48) and `lib` → `components` in the registry's starter template (0.43) |
| 0.25 | 8 | also the routes on the screens (0.25, 41 references), a feature on a sibling feature (0.29, one reference), components on screens (0.27), figures on components (0.30) and `lib` on `data` (0.30) |
| 0.2 | 9 | also routines on billing (0.20) |

The pairs at 0.43 and above are each a shared, stable layer that imports a screen or feature
layer, the dependency the principle is about; the next ones, at 0.25 to 0.30, are judgement calls.
0.4 sits in the empty band between them, far enough from both that one or two imports, which move
a component of this size by a few hundredths, do not switch a finding on or off. Fewer than 5
couplings let a single import move I by 0.2 or more, so such components are not judged. Open Axis
itself gets none.

## Consequences

- With no configuration, the Table.tsx dependency is found, and `propose-layers apps/web/src`
  shows it among the dependencies that break the proposed order, first because it is the lightest.
- The proposal follows the code, including where the code disagrees with the intended design: in
  the monorepo, `components` imports more from `app` (62 references) than `app` from `components`
  (41), so `components` is proposed above `app`. The user decides; the proposal says which edges
  it had to break and which components are on a cycle.
- `stability` and `unstable` are new JSON fields, and `architecture_get_layer_proposal` is a new
  tool name: all public API from now on.
- Instability is computed from the dependency graph, so it inherits its gaps: references the graph
  cannot resolve are missing, and a component may look more stable than it is.

## Alternatives considered

- **Rate instability or distance from the main sequence**: no calibration data, and without
  abstractness the main sequence is undefined.
- **Only top-level components**: misses the motivating case, which is four levels deep.
- **Strict SDP (any positive gap)**: 13 pairs in the monorepo, most within a feature folder and
  differing by a few imports.
- **Layers from names alone**: names disagree across conventions (`app` is the top in Next.js and
  the application layer in clean architecture); the graph is the evidence, names only break ties.
- **Merge each cycle into one layer**: then nothing breaks the layering, and the Table.tsx edge,
  which closes the cycle between `ui` and `components`, would not be shown.
