# Shaping the component tree

Open Axis's architecture model treats every directory below a source root as a component, and the
maintainability model takes its top-level components from the same tree
([SPEC §4](SPEC.md#4-concepts-and-definitions), [§9.2.2](SPEC.md#922-components-and-roles)). That works
well when the directory layout mirrors the design. When it doesn't, three settings in
`[architecture]` reshape the tree. Each is a list of tables or patterns in `open-axis.toml` (or
`[tool.open-axis.architecture]` in `pyproject.toml`); the patterns are gitignore-style globs
matched against repository-relative paths.

## Flatten directories that add no structure

Build conventions often put code several directories deep, with nothing in between:

```text
src/main/java/orders/...
src/main/java/billing/...
src/main/java/shared/...
```

Every directory on the way down is a component, and each one rates well on its own (it has no
files and no external edges), which pulls the ratings above it up. Flatten them:

```toml
[architecture]
flatten = ["src", "src/main", "src/main/java"]
```

A flattened directory is not a component. Its files move to the nearest ancestor that is one, and
its subdirectories become that ancestor's children, so `src/main/java/orders`,
`src/main/java/billing` and `src/main/java/shared` are now the repository's top-level components. A pattern names a directory itself, not what is below it:
`src/main` does not flatten `src/main/java`. A pattern without a slash names directories at any
depth (`flatten = ["main"]` flattens every directory called `main`). Source roots are never
flattened.

`maintainability.component_depth` counts only the directories that remain. When the layout is the
same throughout, `project.source_roots = ["src/main/java"]` does the same job with one setting.

## Define components

When components don't follow directories (a module per technology, or a feature spread over a few
directories), define them:

```toml
[architecture]
components = [
  { name = "web", include = ["frontend/", "src/api/"] },
  { name = "orders", include = ["src/orders/", "src/checkout/"], exclude = ["**/legacy/"] },
  { name = "shared", include = ["src/common/"] },
]
```

Each file belongs to the first component, in this order, whose `include` patterns match it and
whose `exclude` patterns don't. Files that no component includes form the component `(other)`.

Defined components replace the directories in both models:

- The architecture tree has one root, the repository (`.`), whose children are the defined
  components. A defined component has no subcomponents or directory structure of its own, so its
  code breakdown is not measured.
- They are the maintainability model's top-level components: component independence and
  entanglement, `open-axis ratings --component <name>`, cyclic dependencies and drift all use
  them.
- The utility role is matched against the component's name: with the default
  `architecture.utility`, a component called `shared` is a utility.

Names are unique, and `.`, `(root)` and `(other)` are reserved.

## Group components

Groups add a level between a source root and its top-level components, for example to see the
front end and the back end as two blocks:

```toml
[architecture]
groups = [
  { name = "frontend", include = ["web/", "mobile/"] },
  { name = "backend", include = ["orders/", "billing/"] },
]
```

A group includes top-level components by their path (by their name, for defined components). A
component belongs to the first group that includes it; components that no group includes stay
directly below the root. A group is a component like the others: it is measured, rated and
listed by `open-axis architecture internal` and `worst`, and edges between two groups count
between the groups. Groups don't change the maintainability model.

A group's name may not be the path of a component, and all its components must be below the same
source root. Open Axis stops with a configuration error otherwise.

## Data stores

Open Axis finds data entities in ORM declarations (JPA, Django, SQLAlchemy, SQLModel, Entity
Framework, TypeORM, Prisma) and `.sql` files, and SQL statements in string literals
([SPEC §9.2.3](SPEC.md#923-data-stores)). Each entity belongs to a data store: its schema or ORM
context, else `default`. Data coupling is the average number of top-level components that access
each entity: 1 means every entity is used by one component.

When two detected stores are really one database, merge them:

```toml
[architecture]
merge_data_stores = [{ name = "main", stores = ["default", "ShopContext"] }]
```

`open-axis ratings` lists each store with its entities and data coupling, and
`open-axis architecture graph` exports the entities and the `DATA_ACCESS` edges from modules to
them.

## Split a directory with many loose files

Code breakdown counts the files directly in a directory, its loose files. A directory with more
than 10 rates below 4 stars. Directories grow flat one file at a time, so the architecture model of
the change check (`open-axis check --models architecture`) reports `architecture/code-breakdown` at
a file a change adds to a directory over the limit, or that takes a directory over it. The finding
names the directory and its loose files before and after. Every analysis also reports one
`architecture/code-breakdown` finding per directory over the limit, and `open-axis ratings` and
`open-axis architecture worst` list the flattest directories: a directory's good coupling can lift
its structure rating out of `worst`'s ranking, and ratings higher up the tree can hide it.
A directory that is flat on purpose is accepted with a comment in any of its files:
`open-axis: accept architecture/code-breakdown -- <reason>`.
`open-axis architecture split [directory]` proposes how to group them into subdirectories; without
a directory, it picks the one with the most loose files:

```text
$ open-axis architecture split src/app
src/app: 13 loose files, code breakdown 2.9 (3★); after this split 3, 4.9 (5★)

orders/  4 files, 5 references inside, 4 with the rest
  invoice.py, order_store.py, orders.py, shipping.py

cli/  3 files, 2 references inside, 5 with the rest
  cli.py, cli_orders.py, cli_users.py

users/  3 files, 3 references inside, 3 with the rest
  passwords.py, user_store.py, users.py

stay (3)
  __init__.py, clock.py, config.py

between the groups: entanglement 0.0%
```

Files whose names share a first word, or three or more a last word (`TimeoutError`,
`ParseError`), go together when they reference each other; the rest join the files they
reference, share neighbours with and resemble in wording. A shared name alone makes no group, and
a file that nothing in the directory references and that references nothing there stays. Package
markers and files that much of the directory uses stay where they are. No merge puts two groups
on a new cycle; when families depend on each other from the start, a warning says so before the
groups. The last lines show what component entanglement would mark between the new
subdirectories: cycles and transitive dependencies.

In a directory that mixes views and model code, the proposal starts from the file roles below: the
files the `architecture/mixed-roles` finding moves form a group at the same destination, and the
styles and the views most of the directory uses a `ui` group, named as the repository already names
such folders. The other views form a group per part, along the views that render each other.

A group named like a subdirectory that exists goes into it, and existing subdirectories count when
cycles are checked. When files hardly reference each other the proposal says so: there may be no
good split, and a directory that is a plain list can be accepted as it is. Translation catalogues
are such lists and never make a directory flat.

To keep groups you already know, seed the proposal with them; it places the other files around
them:

```text
$ cat seed.toml
top = ["config"]
store = ["order_store", "user_store"]
$ open-axis architecture split src/app --seed seed.toml
```

Treat the result as a first draft. The proposal sees references and words, not intent: on the
split benchmark (`benchmark/split.toml`), its agreement with groupings of this repository made by
hand is about 0.5, where the people agree with each other at about 0.77. Regroup by purpose, then
check your grouping the same way:

```text
$ cat grouping.toml
top = ["config"]
sales = ["orders", "invoice", "shipping", "order_store"]
accounts = ["users", "user_store", "passwords"]
$ open-axis architecture split src/app --check grouping.toml
```

Name files by path, file name or stem; files you don't name stay. Fix the cycles it reports before
you move files, and keep import paths that others rely on. The MCP tool
`architecture_get_split_proposal` does all three for agents (pass `grouping` to check, `seed` to
seed). SPEC §9.2.8 has the details.

## Keep views and model code apart

Open Axis gives every file a role. In JavaScript and TypeScript it reads them from the exports: a
component renders JSX (also a hook that returns a screen), a hook is named `use…` or uses React, an adapter does I/O (`fetch`, an API
client, a database driver), logic is the rest. Stylesheets, tests, stories and message catalogues
come from their paths. See what it decided:

```text
$ open-axis architecture roles apps/web/src/components/taxes
apps/web/src/components/taxes  mixed roles
  component  CapitalGainsReport.tsx
  ...
  style      Taxes.module.css
  test       declaration.test.ts
  logic      declaration.ts
  hook       model.ts  (adapter 1, hook 3, logic 14)
  style      styles.ts
  component  tob-declaration.tsx
```

Components and styles are the view side; hooks, logic and adapters the model side; types, tests,
stories and catalogues are neutral. A directory with at least 6 code files and at least 2 files on
each of two sides gets an `architecture/mixed-roles` finding, which names the files to move and
where they go. It follows your layout: grouped by feature (`components/plan/model`), it suggests a
subdirectory named as you already name them; grouped by role (`src/hooks` beside
`src/components`), it points to that role directory. A module that exports three or more
declarations of another family than its own (React code, pure logic, I/O) that its own exports do
not use gets `maintainability/mixed-role-file` (a query's cache key and parser are its helpers);
a file named in another casing than three or more siblings of the same role gets
`maintainability/file-name-casing`. The change check reports all three where a change made them
worse (a directory that now mixes roles, or has more files to move; a changed module that mixes
more families; a changed file that breaks its siblings' casing), at the files it touched, and the
stop hook tells the agent at the end of its turn.

Teach Open Axis your own conventions in `open-axis.toml`:

```toml
[roles]
min_files = 6                                    # smaller directories are not checked
min_minority = 2                                 # one model file next to the views is fine
neutral = ["types", "test", "story", "i18n"]     # remove "test" to keep tests apart too
io_modules = ["^@acme/http$", "(^|/)api$"]       # replaces the defaults (SPEC §9.2.9)
define = [
  { name = "page", include = ["app/**/page.tsx"], side = "view" },
  { name = "model", include = ["**/model/**"], side = "model" },
]
```

A defined role wins over what the source text says. SPEC §9.2.9 has the full rules.

## Check dependency direction

Without rules, Open Axis finds cycles between top-level components and dependencies on a markedly
less stable component, and `ratings` and `architecture findings` say that direction is not checked
against a layering. With one top-level component (everything in `src/`, or one Python package) it
cannot see cycles either: component independence and modularity are then `not measured`, and the
output names the settings that look inside it, `project.source_roots` and
`maintainability.component_depth`. Every component has a **stability** in `architecture internal` and
`architecture worst`: how many modules outside depend on it (Ca, afferent), how many outside it
depends on (Ce, efferent), and its instability Ce ÷ (Ca + Ce), from 0 (only depended on) to 1
(only depending). A shared layer should be stable; when a stable component depends on a sibling
that is at least 0.4 less stable, `architecture/unstable-dependency` says so:

```text
$ open-axis findings --model architecture
3f0c9a71d2 low      RAW            apps/web/src/ui/Table.tsx:43 Component apps/web/src/ui
     (instability 0.03, Ca 155, Ce 4) depends on apps/web/src/components (instability 0.76, Ca 21, Ce 68), which is less stable ...
```

Let Open Axis propose a layering from the dependencies, and paste it:

```text
$ open-axis architecture propose-layers apps/web/src
Proposed layers for apps/web/src, top first:
  1  apps/web/src/components
  2  apps/web/src/app
  3  apps/web/src/ui
  4  apps/web/src/lib
  5  apps/web/src/content, apps/web/src/i18n
  on a cycle: apps/web/src/app, apps/web/src/components, apps/web/src/lib, apps/web/src/ui

To set them, at the end of open-axis.toml:
[architecture]
layers = [
  '^apps/web/src/components/',
  ...
]

34 existing module dependencies break it (25 shown):
  apps/web/src/lib/workspace/routes.ts:16 -> apps/web/src/ui/Icon.tsx  (layer 4 may not depend on layer 3)
  apps/web/src/ui/Table.tsx:43 -> apps/web/src/components/TableScroll.tsx  (layer 3 may not depend on layer 1)
  ...
```

It orders the components so that as few references as possible point upwards, and uses names
(`app`, `ui` and `components` up, `domain`, `model` and `core` down) only to break ties, so read it
before you paste it: here `components` imports more from `app` than the other way round, so it is
proposed on top. `--depth 2` layers a monorepo's `apps/*` and `packages/*` instead of `apps` and
`packages`. The dependencies that break it are listed lightest first: those are usually the
mistakes. `architecture.layers` is one list; to keep a second layering, write it as rules.

Or write the direction down yourself in `open-axis.toml`:

```toml
[architecture]
layers = ["^apps/", "^packages/server/", "^packages/db/", "^packages/core/"]   # top first
rules = [
  { from = "^apps/web/", to = "^packages/(server|db)/", reason = "the web app talks to the API" },
  { from = "^packages/core/", to_package = "^(react|next|@nestjs/.*|drizzle-orm|postgres)$", reason = "the domain stays framework-free" },
  { from_role = "logic", to_package = "^react$", reason = "logic stays out of React" },
  { from_role = "component", to_role = "adapter", reason = "views don't do I/O" },
]
```

`from` and `to` match module paths, `to_package` the name of an imported external package
(`react`, `@nestjs/common`), and `from_role` and `to_role` the file roles above. Each dependency a
rule forbids is an `architecture/undesirable-dependency` finding, one per rule and pair of
components, whose message names the rule and quotes its `reason`; `open-axis architecture findings`
lists the dependencies with their lines, and the change check reports the ones a change adds, at
the file that adds them. Accepting a finding accepts that rule between those components, not other
rules. An import that breaks a rule is not also reported as cyclic or unstable. SPEC §9.2.7 has the
details.

## Seeing the result

`open-axis architecture internal` lists the top-level components, and
`open-axis architecture internal <name>` the children of a group. Each row has a `kind`:
`directory`, `defined` or `group`. `open-axis architecture deps <name>` and
`open-axis architecture worst --path <name>` accept a defined component or a group as well as a
directory. The MCP tools `architecture_get_internal`, `architecture_get_external_deps` and
`architecture_get_worst_dirs` take the same paths. Paths are relative to the repository root,
wherever you run the command, and a path that names nothing is an error.
