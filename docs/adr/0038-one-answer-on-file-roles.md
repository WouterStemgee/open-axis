# 0038. One answer on file roles for findings and split proposals

- **Status**: Accepted
- **Date**: 2026-12-22

## Context

A review compared what Open Axis says about one directory in different places, on a TypeScript
monorepo of about 630 modules with exports.

- **Three answers.** The `architecture/mixed-roles` finding read roles from what modules export
  and named one destination, its guidance named another, and `architecture split` read roles from
  file names and used a list of folder names of its own. For the same files they said
  `src/hooks/taxes/`, "a subdirectory of their own" and `model/`.
- **Views taken for logic.** Export roles tested the name `use…` before JSX. Screens written as
  hooks (`useMoneyStep()` returning `{ body: <div>…</div> }`) counted as model files: 8 files, and
  one of the 9 mixed-roles findings existed because of one.
- **Proposals that could not be followed.** Cycles were checked between the proposed groups only,
  not with the subdirectories already there; a group could be named `Steps/` next to `steps/`; and
  a group could consist of files that never reference each other.
- **A noisy rule.** `maintainability/mixed-role-file` fired on 60 modules, 35 of them server
  modules that keep a query's cache key, parser or mapper beside it.

## Decision

1. **Split proposals use the file roles.** The classifier by file name is gone. When a directory
   mixes roles, the files the finding would move are the role groups, at the destination the finding
   names. One table holds the folder names of each side, and one function works out a
   destination. The rule's guidance no longer names a place.
2. **A hook that renders is a view.** JSX is tested before the name, also in the module's own
   declarations that a hook uses. Its file is still compared with hooks for file name casing. A
   model file that depends on a view beside it counts on neither side.
3. **Proposals see the directory as it is.** Existing subdirectories take part in the cycle check.
   A group named like one, whatever its case, goes into it, and no two groups share a name.
4. **Wording alone makes no group.** A group whose files never reference each other dissolves,
   unless it is a role group or a seed. A note says when there is no good split, which groups rest
   on wording more than on references, and that too many files stay.
5. **Translation catalogues are not loose files.** A file per part of the application is a list.
   Code breakdown leaves them out, in the finding and in the rating.
6. **Helpers do not make a module mixed.** An export of another family that the module's own
   exports use is a helper. A module is mixed from three exports of another family that are not.

## Consequences

On the monorepo:

| | Before | After |
|---|---|---|
| Mixed-roles findings | 9 | 8 |
| Mixed-role-file findings | 60 | 17 (7 of them server modules, was 35) |
| Code-breakdown findings | 15 | 14 (`i18n/nl`) |
| Architecture rating | 4.2107 | 4.2113 |
| Files a mixed-roles finding moves that the split sends elsewhere | at least 4 | 0 |

The architecture rating moves because `i18n/nl` is no longer flat; no maintainability rating moves.

On the split benchmark (ADR 0015), measured with `scripts/split_benchmark.py`:

| | Mean F1 | Cycles | Groups without references |
|---|---|---|---|
| ADR 0026 | 0.427 | 3 | 2 |
| This ADR | 0.404 | 3 | 0 |

The drop is one group of httpx (0.22 to 0) that no reference held together, and one of
spring-petclinic (0.47 to 0.46). Requiring a reference for every merge would cost far more (0.333):
zustand's `middleware/` is a group people made whose files hardly use each other. So a weak group
is proposed and marked, and only a group without any reference is not.

- `architecture split` has new JSON fields: `path`, `existing` and `linked_files` per group, and
  `note`. `architecture findings` has `destinations` per mixed directory.
- `roles.define` and `roles.min_minority` now also shape split proposals.
- Dynamic imports (`import("./View")`) are not in the dependency graph, so a file that only loads
  views that way still counts as model code.

## Alternatives considered

- **Make the finding follow the split**: the split's classifier read names and suffixes only, which
  ADR 0025 already rejected for the finding.
- **Leave I/O modules out of the mixed-role-file rule**: it would also hide a tax calculation that
  lives in a query module, which is worth moving.
- **Exempt every directory of data files from code breakdown**: only catalogues are recognised by
  path without guessing.
