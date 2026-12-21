# 0025. Give every file a role, and report directories and modules that mix roles

- **Status**: Accepted
- **Date**: 2026-12-21

## Context

After three days of refactoring a 96k-LOC TypeScript monorepo with Open Axis (maintainability 3.0
to 3.5, architecture 4★, no architecture findings), its owner opened
`apps/web/src/components/taxes` and found 15 React components, a `model.ts` that exported hooks,
an API write and pure formatters, two modules of pure logic, a CSS module and a class-name helper,
two tests, and one component named in kebab case (`tob-declaration.tsx`) among PascalCase ones.
The folder looked unfinished, and Open Axis had said nothing.

Open Axis had no idea what a file *is*. Its directory measures count files (code breakdown) and
references (coupling, cohesion), so a folder of 19 code files that mostly reference each other
rated well apart from its size, and the split proposal grouped files by references and name
tokens: it put the pure `declaration.ts` next to three components. In the same app, 17 of the 28
folders with six or more code files held components next to hooks or logic, while the project had
already chosen a split where it made one (`plan/model` for logic and hooks, `plan/ui` for shared
views).

Rule IDs, JSON fields and configuration keys are public API, so the design is settled here before
it is built.

## Decision

We will give every file a **role**, read from its path, its category and, for JavaScript and
TypeScript, its source text, without type checking or running anything. We will report three new
rules on roles, all advisory.

1. **Roles.** `component`, `hook`, `style`, `logic` (pure logic), `adapter` (I/O), `types`,
   `test`, `story` and `i18n` (a message catalogue), plus the roles a project defines. Tests and
   stories come from the file category and name; then the project's own roles
   (`roles.define`, gitignore-style globs, first match); then stylesheets and catalogues by path;
   then a script's role from its exports. Each exported top-level declaration gets the first that
   applies: types (a type, interface, enum, or constant data: a literal without functions
   in it, or a value named in upper case), hook (named `use…`), component (renders JSX or
   `createElement`, is a class component, or wraps one), style (uses a name imported from a
   stylesheet or a CSS-in-JS library), component again (in a `.tsx`/`.jsx` file, named in
   PascalCase, and not a context), hook again (calls a `use…` function or uses a React import:
   contexts, higher-order components), adapter (calls `fetch` or a browser connection, or
   uses a name imported from an I/O module), else logic. A declaration counts what the module's
   own declarations it uses do. A module's role is the first of component, hook, adapter, style
   and logic that one of its exports has, `types` when it exports nothing else, and none for a
   barrel that only forwards. I/O modules are `roles.io_modules`, regular expressions over import
   specifiers: Node's file system and network, HTTP clients, database drivers, cloud SDKs, and a
   module whose last segment is `api`, `http` or `db`. ORMs whose imports mostly declare a schema
   are left out: a table definition is not I/O.
2. **Sides.** `component` and `style` are the **view** side; `hook`, `logic` and `adapter` the
   **model** side; `types`, `test`, `story` and `i18n` are neutral (`roles.neutral`). A defined
   role says its side, or is a side of its own.
3. **`architecture/mixed-roles`**, per directory component: when it holds at least
   `roles.min_files` (6) code files directly and at least two sides hold `roles.min_minority` (2)
   files or more each. One model file next to a screen's components, and one stylesheet next to
   its logic, are common layouts and pass; colocated tests never count. The largest side stays
   (view on a tie); the finding lists the files of the others, and suggests a subdirectory named
   as the repository already names a directory that holds only that side (`model/`, `ui/`), with
   an example. A repository that keeps a side in role directories beside its views (`src/hooks`
   next to `src/components`) and nests it in no feature is role first: the files go into that
   directory instead (amended after #146). Severity `low`, `medium` when the directory also holds more code files than the
   code-breakdown limit. Weight: the LOC of the files to move ÷ system LOC.
4. **`maintainability/mixed-role-file`**, per module: when it exports at least two declarations
   outside the family of its own role. The families are React code (component, hook, style), pure
   logic and I/O; types and constants belong to none. One helper exported next to a component is
   common and passes. Severity `low`, `medium` when the exports span all three families. Weight:
   module LOC ÷ system LOC, as for module coupling.
5. **`maintainability/file-name-casing`**, per file: within one directory and one role, when at
   least three files share a casing (PascalCase, camelCase, kebab-case, snake_case) and they are
   three quarters or more of the files whose name has a clear casing, each file in another casing
   is an outlier. A single lower-case word fits several casings and counts for none; Next.js file
   names (`not-found`, `global-error`) are skipped; tests, stories and catalogues are not compared.
   Severity `low`, no weight.
6. **Where they appear.** The three rules are standing findings in every analysis (`analyze`,
   `findings`, reports, the MCP finding tools). `architecture findings` and
   `architecture_get_findings` add `mixed_roles`. `open-axis architecture roles [path]` shows each
   file's role and its exports' roles by directory. The change check does not report them yet
   (amended: ADR 0028 reports them in the change check and the stop hook).
7. **Fingerprints.** Rule and directory for `mixed-roles`; rule and path for the other two.

## Consequences

- On the monorepo above, Open Axis reports `taxes` as mixed (`medium`: 19 code files; 17 view, 3
  model files to move, with `plan/model` as the example name), `model.ts` as a module spanning all
  three families (`medium`), and `tob-declaration.tsx` as a kebab-case component among 14
  PascalCase ones. Across the repository: 9 mixed directories, 60 mixed-role modules (half of
  them back-end modules that export pure parsing next to database access) and 1 casing outlier.
- Roles are a heuristic. A function named in PascalCase in a `.tsx` file is taken for a
  component; a module that reaches I/O through a name the patterns do not know is taken for pure
  logic. `open-axis architecture roles` shows what was decided, and `roles.define` and
  `roles.io_modules` correct it.
- Only JavaScript and TypeScript get roles from their text. Other languages get `test`, `style`
  and `i18n` from their paths and roles a project defines, and no findings otherwise.
- Every analysis parses each script once more, about 2 seconds on the 96k-LOC repository.
- An agent can add a hook to a component folder without hearing of it until the next analysis.
  Reporting these rules in the change check, and making split proposals role-aware, are left for
  later.

## Alternatives considered

- **Count distinct roles instead of sides** ("more than N non-test roles"): a model folder with
  hooks, logic and adapters would be mixed, though that is the layout the project chose
  (`plan/model`). Sides say what a reader of a folder notices: screens next to state.
- **Flag every directory with both sides**: 15 of 24 directories in the monorepo, including
  feature folders with a single `model.ts`, a common and readable layout. A minimum of two files
  per side halves that and keeps the folders the owner pointed at.
- **Flag every module with exports of two families**: one exported helper next to a component
  (`buttonClass` in `Button.tsx`) is common. Requiring two keeps `model.ts` and modules of
  helpers, and leaves single helpers alone.
- **Classify modules by the role most exports have**: `model.ts` exports more formatters than
  hooks, and a page exports more configuration than components. The first role present in a fixed
  order (component, hook, adapter, style, logic) says what the module needs to run.
- **Use type information** (does a function return `JSX.Element`?): it needs the project's
  dependencies installed and a type checker, which Open Axis does not run (ADR 0004).
