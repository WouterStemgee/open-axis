# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html). Until 1.0, minor versions may
contain breaking changes; they are called out under **Changed** or **Removed**.

## [Unreleased]

**Before you upgrade.** `open-axis check`, the git hooks and the stop hook now report new stand-in
code. A CI gate with `--fail-on medium` or `--fail-on low` may fail on it, and a reliability rating may
drop. `--fail-on objectives` does not change.

### Added

- **Code that only pretends to work is reported.** Two reliability rules find stand-in code by what its
  comments admit: `simulated-call` ("Simulate API call", then a wait and a success message) and
  `placeholder-implementation` ("in a real app, this would go to the backend"). Test and demonstration
  code is left alone. Every check covers them, so an agent hears at the end of its turn that a feature
  it called done does not work yet (ADR 0042).
- **A vibe check.** The skill `/open-axis:vibe-check` scores how vibe coded an application feels, from 0
  to 100, with evidence for every point, and names the defects worth fixing. It is the agent's
  judgement: no rating, objective or CI gate uses it.

## [0.15.0] - 2026-12-23

**Before you upgrade.** Ratings move, without a change to your code, because the default model is now
`open-axis-2026.2`. Module coupling moves most: up to half a star lower on the benchmark's systems. An
objective or a CI gate on a rating may fail where it passed. Set `model.name = "open-axis-2026.1"` to
keep the old scale.

### Added

- **A recalibrated model, `open-axis-2026.2`.** The 31 systems of the open benchmark were measured again
  after the corrections of 0.14.0 to units and dependencies. The new tables rate module coupling
  stricter, by up to half a star on the benchmark's systems; overall ratings there move by at most 0.11.
  `open-axis-2026.1` does not change and stays available (ADR 0041).
- **`scripts/compare_models.py`** compares two models: their rating points, and the ratings they give
  the systems of the benchmark. The results behind each model are kept in `benchmark/results/<model>/`.

### Changed

- **The default model is `open-axis-2026.2`**, so ratings change (ADR 0041). Ratings under two models
  cannot be compared; every report names its model.

## [0.14.0] - 2026-12-22

**Before you upgrade.** Ratings move, without a change to your code. TypeScript monorepos, C# and typed
Python gain or lose dependencies that were read wrongly; C#, Kotlin, PHP and Ruby units are measured
right. Decisions in the triage ledger on forbidden dependencies, and on units whose name was wrong,
have to be made again. `open-axis check` covers more by default, so a CI gate may get stricter.

### Security

- **Attributes no longer hide a change.** A `.gitattributes` line that marks a file as binary, or as
  not to be diffed, removed its changed lines, and so its findings and secrets, from the change
  check. An attribute line that git warns about also ended the scan of the change's commits early.
- **Git starts no program that a repository configures.** Hooks (also those defined in the
  configuration, which git 2.54 runs), the file system monitor, content filters, text conversion and
  signature checks are off for every git process, including those Gitleaks starts. This also keeps
  `snapshot --revision` off the network in repositories that use Git LFS.
- **A repository cannot supply or choose a scanner** through another of its worktrees, through
  `snapshot --revision`, or with a link to a program elsewhere.
- **Nothing is written through symbolic links in the repository.** `analyze`, `init` and
  `check --out` followed links that a repository can contain, and could overwrite or add to files
  outside it. Every write into the repository now goes through one check.
- **A linked `.open-axis/profile.md` is ignored**, so a repository cannot put a file from elsewhere
  on the disk into the agent's context.
- **Repository text stays text in reports.** File names with line breaks or Markdown could add
  their own lines, headings and mentions to the report an agent reads or to a pull request comment.
  Line breaks and invisible characters are now shown escaped, and Markdown is escaped.

### Added

- **Finding ids you can type.** `findings` starts every line with a short id, and `triage`,
  `findings --history` and the MCP tools `get_finding` and `update_finding` take it, or any first
  digits that name one finding. `findings` also says how many findings there are, and
  `No findings.` when there are none.
- `doctor` says what each scanner adds, and `--verbose` shows the traceback of an internal error
  (it did nothing before).
- `architecture findings` and `architecture_get_findings` give every row the `id` and triage
  `status` of its finding, and every undesirable dependency the `configured_rule` that forbids it
  and its `reason`. Messages quote the reason too.
- `references` is the name of a reference count in every architecture view and in the graph export;
  `count` and `weight` stay as they were.
- `ratings --format json` and `maintainability_get_ratings` say why a property is not measured
  (`not_measured_reasons`), and `opensource_get_risks` counts dependencies per risk level (`risks`).
- `architecture findings` gives the `destinations` of the files a mixed directory should move.

### Changed

- **The check report is easier to scan.** Every model has a line of its own, and counts read as words
  (`no introduced findings`).
- **A check now covers what the README promises.** `open-axis check`, the git hooks, the MCP tool and
  the stop hook run the security and open-source models next to maintainability, and report new
  cycles between components and dependencies your rules forbid. Before, they ran maintainability
  only and did not say so. `check` notes what it leaves out, and `agent.models` chooses the stop
  hook's models. CI that runs `check --fail-on objectives` without `--models` gets stricter
  (ADR 0040).
- **A failing Gitleaks fails the security gate.** When Gitleaks is installed but fails, the change
  check now says `not run: gitleaks failed`, the security verdict is `unknown` and fails, and
  `--fail-on objectives` or a severity exits with status 1. Before, it read as "no secrets".
  Without Gitleaks installed nothing changes: a note says that secrets were not checked (ADR 0033).
- **Git 2.31 or later is required**, and stated. The change check already failed on older versions
  when there were untracked files.
- `open-axis snapshot --revision` writes the revision from git objects instead of checking it out.
  Files kept in Git LFS are their pointers, as in the change check.
- **`findings` lists what to do next first.** Text output now uses the prioritised order (security,
  then reliability, then the rest by severity); before, a critical secret could come after medium
  maintainability findings. JSON and SARIF keep their order; `--rank` chooses either.
- **`check --out` writes one `<model>.json` per checked model**, as documented. Before, everything
  went into `maintainability.json`, whichever models ran.
- **Values that select nothing are errors.** An empty or unknown value for `check --models`,
  `--sarif-models`, `findings --property`, `--status` or `ratings --component` and `--technology`,
  and a `--max-findings` or `--limit` below 1, exit with status 2 and name the valid values. Before,
  several of them looked like a clean result: `check --models "" --fail-on objectives` passed.
- **Python annotations that never run no longer count as module coupling.** A use of a name imported
  only under `if TYPE_CHECKING:`, or in an annotation of a file with
  `from __future__ import annotations`, is now type-only, like TypeScript's types: it stays in the
  dependency graph (`type_only_weight`), but not in a module's fan-in. Module coupling ratings of
  typed Python code go up (ADR 0035).
- **Source code below `src/` in folders named `out`, `bin` or `target` is measured.** These names were
  excluded as build output at any depth, which silently dropped `src/main/java/.../adapter/out/`
  and Cargo's `src/bin/`. Outside `src/`, and for .NET's `bin/Debug` and `bin/Release`, they are
  still excluded.
- **Documentation that matches the tool.** The README shows real output, says how to read a rating
  and links every guide; a new [configuration page](docs/configuration.md) covers the settings most
  repositories need; the roadmap says what is released. The CI and pre-commit recipes install the
  latest release instead of 0.4 and 0.5, and a test keeps every pinned version current. The
  specification no longer promises a JSON Schema, a performance benchmark job, or KICS and
  Flawfinder adapters, none of which exist.
- The `change-feedback` skill names the models it checks by default, and `setup` no longer expects
  paths from `doctor`.
- **`check` explains every finding.** Security, architecture, component and open-source findings
  now show their message ("A dependency on a cycle between components: component src/hooks on
  src/components, 0 → 1 references") instead of a rule name with a number. Unit properties and
  module coupling keep the value and the guideline. Messages read "has a McCabe complexity of 19"
  and "1 secret introduced".
- **`init` writes a base branch only when it is one of the remote.** Before, `init` in a repository
  without a remote wrote `base = "main"`, which failed in a clone that has only `origin/main`. The
  error for a missing base branch now says what to do.
- **Manual finding titles and triage actors are quoted** in reports, `findings --history` and the
  MCP tools, like remarks and evidence. `ratings --format json` has a new list, `unmeasured_files`,
  and `guardrails_quality_check` a new list, `notes`.
- **A default value is no longer a branch in JavaScript and TypeScript.** `function f(a = 1)` and
  `const { a = 1 } = b` have complexity 1, like the same signature in Python. A React component
  with five defaults and no branch used to report complexity 6 (ADR 0036).
- **C#, Kotlin, PHP, Python and Ruby units now come from the language's grammar** instead of Lizard
  (ADR 0036). Ratings of repositories in C#, Kotlin, PHP and Ruby change, often downwards: long
  functions that were cut off, misnamed or missing are now measured whole. Units with a corrected
  name get a new fingerprint, so a triage decision on one has to be made again. Lines of code
  (except as below), volume, duplication and every number for Java, Go, Swift and Rust stay as they
  were.
- **Architecture rules give one finding per configured rule** (ADR 0037). Two rules broken between
  the same components were one finding that named one of them, and accepting it accepted both. The
  fingerprint of `architecture/undesirable-dependency` now includes the rule, so **earlier decisions
  on these findings have to be recorded again**.
- An analysis reports a dependency once: as undesirable, else as cyclic, else as unstable. A cyclic
  dependency on a less stable component says that it is the one to break.
- With a single top-level component (everything in `src/`), component independence and modularity
  are `not measured` instead of five stars, with the settings that look inside it;
  `architecture findings` and the change check say that cycles between components can't be seen.
- A vulnerable or risky package in several versions is one finding that names each version and its
  fix, instead of several findings with one ID.
- `opensource_get_risks` shows the level of an excluded risk, as `open-source` does, instead of null.
- **Split proposals use the file roles** (ADR 0038). The files `architecture/mixed-roles` moves
  form a group in `architecture split` at the same destination; the finding, its guidance and the
  proposal named different ones. Groups say where they go (`path`), a group named like an existing
  subdirectory goes into it (`existing`), and a `note` says when there is no good split or a group
  rests on wording more than on references.
- A hook that returns JSX, or uses a component of its module, has the role `component`: it was
  counted as model code and gave false `architecture/mixed-roles` findings.
- `maintainability/mixed-role-file` reports a module from three exports of another family that its
  own exports do not use. A query's cache key, parser or mapper is its helper.
- Translation catalogues no longer make a directory flat, in findings and in the code breakdown
  rating.
- `ratings` takes about a third less time on a warm cache: file roles and string literals are cached
  by content, and git reads the history while the rest is analysed.

### Fixed

- **Kotlin:** a lambda with a named parameter (`{ x -> ... }`) no longer erases its function and the
  ones after it; extension functions, functions in interfaces and names in backticks are units; a
  function-typed parameter counts as one; every `when` arm but `else` counts.
- **C#:** generic methods with a `where` clause, property accessors and local functions are units;
  `if` and `foreach` no longer appear as units; a comparison in a setter no longer sets the
  parameters of the methods after it to 0; `foreach` and switch-expression arms count towards
  complexity, `?.` and `string?` do not. A verbatim or raw string that ends in a backslash or holds
  quotes no longer swallows the code after it, which also corrects the file's lines of code.
- **C and C++:** `static_assert(sizeof(int) < 8, "small")` or `vector<vector<int>>` in a signature no
  longer sets the parameters of later functions to 0.
- **PHP:** an abstract or interface method with a return type no longer swallows the next method;
  enum methods are named after their enum; nullable types (`?int`) are not branches, `match` arms,
  `?:`, `and` and `or` are.
- **Ruby:** a method no longer ends at its first `case`, `x = if` or `until`; endless methods end on
  their own line; a `def` in a heredoc is text; setters keep their `=` and their parameter; `unless`
  and `in` arms count towards complexity. An RSpec `it` block is a block, not a unit.
- **Same numbers on every install.** Open Axis now requires exactly the Lizard version it is tested
  with. Before, a fresh install could pick a newer one that counts some code differently.
- **Python:** a `def` on one line is a unit, and no longer erases the function around it; a
  signature with a type such as `-> dict[str, int]` over several lines keeps its body.
- **Pages loaded on demand count as dependencies.** `import("./View")` in TypeScript and JavaScript now
  gives an edge, so a lazily loaded page no longer looks unused.
- **Kotlin files with a guard in a `when` arm, or a modifier's word as a name, keep their
  dependencies.** The grammar lost every declaration of such a file.
- **Edits right after a commit are no longer missed.** With an untracked file in the repository, an edit
  that kept a file's size and was made within a second of the commit was left out of the check.
- **Fewer false security findings.** Text inside a string literal is no longer read as code, and names
  such as `SECRET_RULE = "security/secret"` or `"auth.password.reset"` are not credentials. That
  removed 30 of the 41 built-in findings on Open Axis itself, all false.
- **Faster checks.** Finding duplicated blocks and running the built-in rules take less time on large
  repositories.
- The change check and the stop hook no longer fail on a nested git repository or on thousands of
  untracked files, and no longer skip files whose name is not UTF-8.
- The change check no longer refreshes the repository's index, which could make a git command
  running at the same time fail.
- An interrupted or terminated `snapshot --revision` removes its temporary worktree, and one started
  from a git hook no longer reads the hook's index.
- A failing Bandit is reported as not run instead of as a scan without findings.
- A duplication finding in a change check is located at the copy the change made, and names the
  other copies. Before, it could point at a file the change never touched.
- `report` shows the share of low-risk code (it was always 0), and says which dimensions a partial
  open-source rating leaves out, as `ratings` does. `ratings` names those dimensions once.
- `open-axis findings | head` stops quietly instead of reporting an internal error.
- `architecture graph --format dot` quotes the graph's name, which is not valid DOT without quotes.
- `delta` names an unknown revision without git's own error text.
- **C# inheritance, interfaces and type arguments create dependency edges.** `class A : IClock`,
  `List<Order>`, `services.Add<IRepo, Repo>()` and `x is Order` gave none, so coupling, independence
  and architecture ratings of C# repositories were too high.
- **TypeScript monorepos keep their edges.** Imports of a workspace package through its `exports` in
  `package.json` (`"./*": "./src/*.ts"`) resolve, and so do path aliases that a `tsconfig.json`
  leaves to the projects in its `references`, as Vite's template does. Before, these imports were
  missing from the graph, and such aliases were listed as external packages. Ratings of affected
  repositories go down.
- Python: `from shop import orders` leads to `shop/orders.py` also when `shop/__init__.py` imports it
  itself; the edge went to `__init__.py`.
- Rust: `src/main.rs` keeps the edges of its own `use` declarations when there is a `src/lib.rs`.
- External packages no longer include Node's built-in modules imported without `node:`
  (`require("path")`) or a Python folder without `__init__.py` whose module is imported.
- FastAPI routes with an empty path under a router's prefix (`@router.post("")`) are read.
- Duplication compares the code that `namespace Shop {`, `mod tests {` and C# `using (...) {` open, and
  no longer counts blocks of `const x = require("...")` lines as clones.
- Large TypeScript and JavaScript files, and Ruby repositories with many `require` calls, are read in
  linear time: a file of 8,000 functions took 7.5 s and takes 1.9 s, 4,000 Ruby files took 14 s and
  take 2.2 s.
- **Hooks keep to their time budget whatever the repository holds.** A regular expression in
  `open-axis.toml` that backtracks without end could hang the stop hook and the git hooks. The hooks
  that check code now run in a worker process that ends itself (ADR 0034).
- **One file the unit extractor cannot read no longer stops every check.** A JavaScript file nested
  hundreds of levels deep made `check` and the hooks fail for the whole repository. Now only that
  file goes unmeasured, with the note `not run: file too complex`.
- **The triage ledger survives malformed lines, and recorded decisions take effect.** A line with
  an unknown label or bytes that are not UTF-8 made every command fail. Lines that break a triage
  rule are now skipped (`doctor` counts them). A decision is no longer lost when the ledger's last
  line has no newline, when a remark holds a Unicode line separator, or after an event dated in the
  future, and events are ordered by time across time zones. `.open-axis/findings.jsonl` is read as
  strictly.
- **A configuration file that is not UTF-8** is a configuration error, not an internal error.
- The change check reports a change that breaks one architecture rule instead of another, which
  passed `--fail-on architecture`, and points at the file that adds the dependency instead of an
  existing one.
- A fixed `architecture/code-breakdown`, `architecture/mixed-roles` or
  `architecture/unstable-dependency` finding is recorded as `FIXED`, so an old acceptance no longer
  hides it when it comes back.
- An inline acceptance of a finding on a directory works in any file directly in it; it was lost
  when a file that sorts earlier was added.
- `architecture` commands give the same answer in a subdirectory as in the repository root, and a
  normal error outside a repository. An unknown path is an error in every command and tool, not an
  empty result.
- `propose-layers` prints lines that fit the configuration file: without a second `[architecture]`
  header when the file has one, and with the right header for `pyproject.toml`.
- The notes on transitive dependencies and on unchecked dependency direction agree with what ran.
- `architecture split` checks cycles with the directory's existing subdirectories too, never
  proposes two groups or a group and a subdirectory whose names differ only in case, and makes no
  group of files that never reference each other.

## [0.13.0] - 2026-12-21

### Added

- **Swift dependency resolver.** Swift files now get dependency edges, so module coupling,
  component independence and entanglement and the architecture graph measure them; before,
  `ratings` said `Dependencies: partial for swift`. A file belongs to the target of its Swift
  package (`path:` in `Package.swift`, else `Sources/<name>`) or to the folder of its Xcode
  project, and a name resolves to the one file of its module, or of an imported module of the
  repository, that declares it at the top level. Names declared in several files, or also inside a
  type, give no edge. Imports of modules outside the repository and Apple's SDKs are external
  dependencies. The reader works on tokens with comments and strings blanked: no Swift grammar
  ships as a wheel.
- **Dependency direction without configuration.** Every component now has a stability in
  `architecture internal`, `architecture worst` and their MCP tools: afferent and efferent modules
  and Martin's instability, reported, not rated (abstractness is left out: source text does not
  say soundly which types are abstract). A new advisory rule, `architecture/unstable-dependency`,
  marks a component that depends on a sibling at least 0.4 less stable (Stable Dependencies
  Principle), so a shared UI layer that imports a screen component is found with no rules.
  `open-axis architecture propose-layers [path] [--depth N]` and the new MCP tool
  `architecture_get_layer_proposal` infer a layering from the dependencies and names, print the
  `[architecture] layers = [...]` lines to paste, and list the existing dependencies that would
  break it, lightest first (ADR 0031).
- **Rules on external packages and file roles.** An `architecture.rules` entry can now say
  `to_package = "^(react|next|@nestjs/.*)$"` to forbid modules to import an external package, and
  `from_role` / `to_role` to match file roles instead of, or as well as, paths:
  `{ from = "^packages/core/", to_package = "^(react|drizzle-orm)$" }` keeps the domain
  framework-free, `{ from_role = "component", to_role = "adapter" }` keeps I/O out of views.
  Violations are `architecture/undesirable-dependency` findings, in `architecture findings`
  (with `external: true` for a package) and in the change check. Malformed rules and unknown role
  names fail at load, naming the rule (ADR 0030).
- **File roles in the change check.** `open-axis check`, `check_changes` and the stop hook now
  report what a change did to the file-role rules, in the directories and files it touched:
  `architecture/mixed-roles` when it makes a directory mix view and model files, or mix more
  (located at the files it added there, with the advice on where they go);
  `maintainability/mixed-role-file` when a changed module's exports spread over more families;
  and `maintainability/file-name-casing` when a changed file breaks its siblings' casing. Changes
  that sort them out are reported as `improved` or `fixed`. Before, an agent adding a hook to a
  folder of components heard about it at the next full analysis. The findings never fail a
  check through `--fail-on` with a severity; switch the mixed-roles warning off in the stop hook
  with `[agent] mixed_roles = false` (ADR 0028).
- **Mixed-role advice follows the layout.** In a repository that keeps hooks or model code in
  role directories beside its views (`src/hooks` next to `src/components`), and nests none in its
  features, `architecture/mixed-roles` says to move the files there (`src/hooks/taxes/` when the
  role directory has subdirectories), instead of into a new subdirectory of the mixed directory.
- **File roles.** Every file now has a role: `component`, `hook`, `style`, `logic`, `adapter`
  (I/O), `types`, `test`, `story` or `i18n`, read from JavaScript and TypeScript source text and
  from paths, plus roles a project defines in `[roles]`. Three new rules read them:
  `architecture/mixed-roles` for a directory with view files (components, styles) next to model
  files (hooks, logic, adapters), naming the files to move and a subdirectory name the repository
  already uses; `maintainability/mixed-role-file` for a module that exports React code, pure logic
  and I/O together; and `maintainability/file-name-casing` for a file named in another casing than
  its siblings of the same role. `open-axis architecture roles [path]` shows each file's role, and
  `architecture findings` and `architecture_get_findings` add `mixed_roles`. Before, a folder of
  components, hooks, formatters and an API write side by side rated well and drew no finding
  (ADR 0025).
- **Accepted findings are visible.** `ratings` shows `accepted: N` next to each maintainability
  property (and `; accepted: N` after the open security and reliability findings), and its JSON,
  `maintainability_get_ratings` and snapshots give `accepted_findings` per model and property.
  `analyze` applies triage statuses and inline acceptances: accepted findings leave its refactoring
  candidates and carry their status in `latest.json`. An `open-axis: accept
  maintainability/module-coupling -- <reason>` comment may now sit on any line of the module, not
  only its first (ADR 0024).
- **Seed a split proposal.** `open-axis architecture split <dir> --seed groups.toml` (MCP:
  `seed`) starts the proposal from the groups you name, in the `--check` format; the proposal keeps
  their names and places the other files around them, and `top` lists files that stay (ADR 0026).
- **Snapshot an earlier commit.** `open-axis snapshot --revision REV` analyses a commit in a
  temporary worktree, with the current configuration and without running git hooks, and writes
  its snapshot next to the others, so `report` can show progress from a baseline that nobody
  snapshotted at the time.
- **What the architecture rating takes for granted.** `ratings` names the components with the
  utility role, whose incoming edges do not count as coupling, and says when no
  `architecture.rules` or `architecture.layers` check dependency direction. `architecture findings`
  and `architecture_get_findings` add `rules` and a `note`, and `architecture worst` marks utility
  components. Before, zero architecture findings looked like a clean layering when none was checked.
- **Flat directories in every analysis.** `findings`, reports and the MCP finding tools now
  report `architecture/code-breakdown` for every directory with more than 10 loose files, not only
  in the change check, weighted by the LOC of its loose files. `architecture worst`,
  `architecture findings` and their MCP tools list these directories (`flat`), and `ratings` names
  the five flattest under the architecture rating. A flat package could rate 4★ higher up and stay
  out of `worst`, whose structure rating its coupling and cohesion lifted (ADR 0022).

### Changed

- **Transitive dependencies are scanned for vulnerabilities by default.** A new setting,
  `open_source.transitive_vulnerabilities` (default true), makes the vulnerability check cover the
  lockfile's transitive production dependencies, as `pnpm audit` does. Their licenses still count
  only with `open_source.transitive = true`, and no other dimension counts them. Repositories with
  vulnerable transitive dependencies get new findings (ADR 0032).
- **Unit size in TSX and JSX counts logic, not markup: TSX and JSX unit size ratings change.** A
  line of a `.tsx` or `.jsx` unit that holds only JSX markup (tags, attributes with string values
  or bare names, element text, `{name}` or `{a.b}` containers) no longer counts towards the
  unit's size; a line with a call, an operator, a ternary, `&&`, an arrow function or `.map(` in
  it still does. Before, a component of 50 lines of markup rated like 50 lines of branching code.
  File LOC, volume, duplication, complexity and parameters do not change, and a unit's weight in
  risk profiles and findings stays its LOC. A unit-size finding's message says how many lines of
  markup it left out. On a 95k-LOC monorepo unit size went from 2.4 (high 23.5%, very high 7.0%)
  to 3.5 (high 20.4%, very high 2.7%) and maintainability from 3.4 to 3.6 (ADR 0029).
- **`core` no longer gets the utility role by default.** The default `architecture.utility`
  pattern dropped `core`, which names a project's domain as often as its shared base. Edges into a
  `core` directory now count as coupling, so ratings of repositories with one may change a little.
  Add `core` back in `architecture.utility` where it is a shared base (ADR 0027).
- **Module coupling counts runtime references (TypeScript).** A statement that only uses
  TypeScript types (annotations, `extends` of an interface, `implements`, `as`, type arguments,
  `typeof x` in a type) no longer adds fan-in; graph exports keep the statement and give
  `type_only_weight` per edge. Names a barrel forwards from a package (`export { eq } from
  "drizzle-orm"`) no longer give the barrel an edge from every use, and a JSX closing tag no
  longer counts as a second reference. On a 95k-LOC monorepo module coupling findings went from 134
  to 116 (high 41 to 36) and the module coupling rating from 3.21 to 3.29; the high ones left are
  runtime hubs, to split or accept with a reason (ADR 0024).
- **Split proposals add no cycles and follow roles.** A merge that would put two proposed groups
  on a cycle is skipped, and when name families depend on each other from the start the proposal
  warns before its groups (JSON: `cycle_free`). A family whose files never reference each other no
  longer forms a group (`block/` with 0 references inside), and a file that nothing in the
  directory uses and that uses nothing there stays. In a user-interface directory, logic and hooks
  go to a `model` group and styles and widely used views to a `ui` group, named as the repository
  already names such folders, and the other views group by the views they render. On the split
  benchmark, cycles between proposed groups fall from 24 to 3 and groups without references from
  12 to 2, for a mean F1 of 0.427 instead of 0.437 (ADR 0026).
- **Severe candidates first.** `analyze` heads its candidates with the open findings per severity
  (`Top refactoring candidates: 45 high, 820 medium, 3076 low (3941 in all)`) and lists them most
  severe first; triaged findings no longer count. `maintainability_get_findings` lists the most
  severe first and adds `by_severity`. Splitting a unit adds smaller findings, so the total rose
  while the severe ones fell: 2971 to 3941 findings as high ones went from 353 to 45.
- **Code-breakdown severity.** A directory at one star (24 or more loose files with the default
  model) is now `high`, in the change check too; two stars stay `medium`, three `low`.
- **`architecture worst` says when it stops.** Its text ends with how many components it showed
  of how many, and the limit of 20.
- **Security findings in test code are `low`.** A secret, hardcoded credential or other security
  finding in a test file is now at most `low`, and a `low` secret does not fail the change check.
  A secret in a provider's token format (AWS, GitHub, Stripe, …) stays `critical` anywhere
  (ADR 0023).
- **Remediation deadlines count from adoption.** First detection is the later of the commit that
  introduced the line and the first commit that added `open-axis.toml` or `.open-axis/`. Before,
  a repository's first analysis showed old findings as already past their deadline.

### Fixed

- **TSX and JSX files are read as TSX and JSX.** Since 0.1, the analysis read every `.tsx` file
  with the TypeScript reader and every `.jsx` file with the JavaScript one. JSX was misread:
  element text counted as code, units were cut short (a 29-line component counted 7 lines), arrow
  functions in attributes were missed, and the quote fix of 0.13 never applied outside the
  fixtures. Unit size also subtracted markup counted by the JSX reader from lines counted by the
  other. TSX and JSX volume, unit size and complexity change: on a 95k-LOC monorepo, volume fell
  by 2.8% and unit size went from 3.54 to 3.29, most of it components that had been undercounted.
- **Published test vectors are not secrets.** The HOTP and TOTP seeds of RFC 4226 and RFC 6238 no
  longer raise `security/secret` or `hardcoded-credential`.
- **Deliberate empty catches.** `reliability/open-axis/swallowed-exception` no longer reports a
  `catch {}` or `except …: pass` that a comment explains on the line above it or above its `try`,
  or after it on its line (before, only Python's same-line comment counted), nor one inside a
  string, such as an inline script in a template literal.
- **Open-source health no longer shows stars it has not earned.** Without network access only
  management and sometimes license are measured, yet the rating read `5.5 (5★)`; with `--network`
  the same repository rated 4.2. A rating that leaves out a rated dimension is now partial: text
  shows `5.5 (partial: vulnerability, license, freshness, activity not measured)`, and JSON adds
  `partial` and `not_measured`.
- **Stability is shown as not rated.** `dimensions.stability` was `null`, which read as not
  measured while dependencies carried stability risks. Text now says `not rated` with the
  dependencies per risk level, and every output adds `risks`: dependencies per dimension and risk.
- **Unscanned transitive dependencies are named.** With `open_source.transitive` off, a note says
  how many transitive dependencies the lockfiles hold that were not scanned, and how to scan them.
- **TSX and JSX unit measurements.** A quote in element text (`<p>don't</p>`) no longer opens a
  string. Lizard read it as one, ending at the next quote, possibly lines or elements later; with
  an odd number of them a closing tag fell inside the string, the element never closed, and the
  rest of the file became one unit with every branch after it. Open Axis now reads TSX and JSX
  with its own reader, which treats a quote in element text as text. TSX and JSX unit size,
  complexity and the ratings built on them change for files with quotes in element text.

## [0.12.0] - 2026-12-19

### Changed

- **Architecture ratings change for deep package paths.** A directory with no files of its own and
  a single subdirectory, such as `src/main/java` or `com/acme` above a Java or Kotlin package, now
  takes its subdirectory's ratings. Before, each such directory averaged in a perfect rating for
  having no loose files, so a chain of them hid a flat package: one with 92 loose files rated 0.6
  on code breakdown but 5.2 six directories up (SPEC §9.2.6, ADR 0021).
- **Gradle Kotlin build scripts are no longer production code.** `build.gradle.kts`,
  `settings.gradle.kts` and other `*.gradle.kts` files are now non-code, like the Groovy
  `build.gradle` they stand in for. They no longer count towards ratings or give the directories
  that hold them loose files of their own; their dependencies are still read (SPEC §6.2).

### Fixed

- **Improved findings show the value after the change.** In `check` and `check_changes`, an
  `improved` unit or module coupling finding reported the base value as both `value` and
  `base_value`. It now reports the value after the change, with its risk and location in the
  working tree; `fixed` findings still describe what was fixed.
- **Kotlin unit measurements.** A function with an expression body (`fun name() = …`) no longer
  takes in the code after it. Followed by a `companion object`, an `override` or another modifier,
  an annotation, or a statement after a local function, it took in those lines and branches up to
  the end of the class or function, and the functions in a companion object were not measured at
  all. It now ends where Kotlin ends it: at a line break after a complete expression. Kotlin unit
  size, complexity and the ratings built on them change.
- **Stale measurements in development builds.** The unit and syntax caches were keyed on the
  version, which every development build shares, so a build with a fixed extractor read back what
  the code before the fix had measured: the Kotlin fix above showed no change until the cache was
  emptied. The keys now also hold a hash of the extractor's own source (SPEC §17).
- `open-axis doctor` no longer says that architecture, security, reliability and open-source
  "arrive in a later release": all five models are available. For security and reliability it
  lists which scanners run, which are not installed, and which are installed but have no rule
  files to run.

## [0.11.1] - 2026-12-18

### Fixed

- The Claude Desktop extension no longer fails to start with "No executable file at
  ${HOME}/.local/bin/open-axis": Claude Desktop does not expand variables in a setting's default,
  so the engine setting has no default and you pick the installed `open-axis` when you install
  the extension.

## [0.11.0] - 2026-12-18

### Added

- Workspace mode for the MCP server, for chat apps that start one server for every conversation:
  `open-axis mcp --roots DIR [DIR ...]` serves every git repository below the given folders. Tools
  then take a `repository` argument, and the new tool `list_repositories` lists the choices.
  Started outside a git repository, the server serves the folder it was started in (not the home
  directory). `--print-config codex|json` prints a client configuration with the engine's absolute
  path (SPEC §12.6, ADR 0020).
- A Claude Desktop extension (`open-axis-<version>.mcpb`, attached to each release) that runs the
  installed engine in workspace mode with the folders you pick, and setup instructions for Cowork
  and the ChatGPT desktop app (docs/agents.md).
- Team security models: `security.model_file` names a team's own CWE-to-category file in the
  repository, for standards with no published CWE mapping such as PCI DSS 4.0.1 or OWASP ASVS 5.0.
  CWEs it does not list inherit along the Research Concepts view, as in the shipped models; its
  source and category titles appear only quoted (SPEC §9.3.2, ADR 0019).

### Removed

- The planned security models `pci-dss-4`, `owasp-asvs-5` and `owasp-lcnc-top10` are no longer
  in the specification: none has a published CWE mapping to build it from. Use a team model
  instead (ADR 0019).

## [0.10.0] - 2026-12-14

### Added

- The agents' stop hook warns about a file the session added to a directory with more than 10
  loose files, and names the `open-axis architecture split` command for it. It runs the
  architecture model's code-breakdown rule on its own; `[agent] code_breakdown = false` switches it
  off (SPEC §12.2, ADR 0018). Reports now show the directory for these findings, not only the numbers.
- The change check reports `architecture/code-breakdown` when a change adds a file directly to a
  directory over the code-breakdown limit (10 loose files), or takes one over it, and names
  `open-axis architecture split <directory>` to group its files. Moving loose files into
  subdirectories is reported as improved or fixed. Advisory, like other architecture findings
  (SPEC §10.2, §11.3, ADR 0017).
- `open-axis architecture split --check GROUPING` and the MCP argument `grouping` check a
  grouping someone made. Proposals and checked groupings now list the dependencies between the
  groups and what component entanglement would mark among them, such as cycles (SPEC §9.2.8).
- The split benchmark (`benchmark/split.toml`, `scripts/split_benchmark.py`): how well split
  proposals recover real subdirectories of open-source packages and groupings made by hand
  (ADR 0015).
- `open-axis architecture split [directory]` and the MCP tool `architecture_get_split_proposal`
  propose how to group a directory's loose files into subdirectories: by file names, by the
  references between files (leaving out front ends such as a command line), by the neighbours they
  share and by the words they use. Package markers and widely used files stay. Advice only;
  nothing is moved (SPEC §9.2.8, ADR 0014, ADR 0015).

### Changed

- Open Axis's own modules are grouped into subpackages (`cli`, `agents`, `reports`,
  `assessment`, `security`, `triage`, `architecture`, `open_source`, `maintainability`, `core`,
  `sources`) that never import each other in a cycle; a test keeps it that way. Internal import
  paths changed; the command line is the only public entry point (SPEC §5, ADR 0016).
- Code breakdown counts a component's loose files (the files directly in it) whether or not it has
  subcomponents, as the published architecture guidance defines it. A flat directory of 50 files
  rated 5.5 because it had no subdirectory; now it rates 0.5. Defined components are not measured.
  Architecture ratings of repositories with flat directories go down (ADR 0013).
- A component's internal rating weighs its own rating by the LOC of its loose files, next to its
  subcomponents by theirs. Small subpackages no longer lift a package whose code mostly sits in
  loose files next to them (ADR 0013).

### Fixed

- The change check recognises units moved to another file. A function moved to a new module was
  reported as introduced, and its old copy as fixed; now it is compared with its old copy, so only
  what the move changed counts. Units are paired across files by similar bodies, the same name
  first; a unit renamed as it moved is paired when the change is small enough (SPEC §11.2).
- Moved files keep their history. Bounded evolution, knowledge distribution and component
  freshness counted the commits before a move for the old path, which no longer exists, so moving
  files into a new directory left it looking unchanged and unowned for the whole history period.
  A commit now counts only the lines it changed: a pure move touches no component (SPEC §9.2.5).
- The GitHub Action no longer fetches the base branch again when a full clone (`fetch-depth: 0`)
  already has it. In private repositories checked out with `persist-credentials: false`, as
  `docs/ci.md` recommends, that fetch failed for lack of credentials.
- The GitHub Action installs Open Axis in the job's temporary folder and runs it from there, so
  it works on self-hosted runners that share a home folder or lack `~/.local/bin` on the `PATH`.

## [0.9.0] - 2026-12-12

### Added

- Snapshots record the system's structure: top-level components with LOC, maintainability and
  open findings, their files with the most findings, and the dependency lines between them. The
  repository report lists them, and the HTML report draws a code map (treemap) and a component
  graph as static SVG.
- The security model `owasp-asvs-4`: findings categorised by OWASP ASVS 4.0 chapters (V1–V14),
  from the CWEs that ASVS 4.0.3 lists per requirement (part of #35). Its data file is derived from
  ASVS and licensed CC BY-SA 4.0 (NOTICE); the package's licence expression is now
  `Apache-2.0 AND CC-BY-SA-4.0`.

## [0.8.0] - 2026-12-12

### Added

- The open benchmark (milestone M7, closes #17): 31 open-source repositories in 10 languages at
  pinned commits, their measurements, and scripts to fetch, measure and calibrate
  (`scripts/benchmark.py`, `scripts/calibrate.py`). See `docs/benchmark.md`.
- The calibrated model `open-axis-2026.1`, whose 5-, 3- and 2-star points come from the benchmark
  (ADR 0012). Model files can hold calibrated points (`[scales]`).

### Changed

- The default model is `open-axis-2026.1`, so ratings change. Set `model.name = "open-axis-2026"`
  to keep the uncalibrated model.
- More test code is recognised: C# test projects (`*.Tests/`, `*.UnitTests/`, `UnitTests/`,
  `IntegrationTests/`, `*.Specs/` and similar), Java and Kotlin Gradle test source sets
  (`src/jvmTest/`, `src/integrationTest/`), PHP `Tests/` and Swift `Tests/`. Files headed "Auto
  generated" or "auto-generated by" are generated code.
- A model with `model.thresholds` overrides is reported as `custom (uncalibrated)`.

## [0.7.0] - 2026-12-12

### Added

- Explicit components, groups and flattening (`architecture.components`, `architecture.groups`,
  `architecture.flatten`). Defined components replace the directories in both the architecture
  and the maintainability model, and files that none includes form the component `(other)`.
  Groups nest between a source root and its top-level components and are rated like any
  component. Flattened directories are not components, and `component_depth` skips them.
  Architecture views report each component's `kind`. See `docs/architecture.md`.
- Data stores and data coupling (closes #27). Entities are detected from JPA, Django,
  SQLAlchemy, SQLModel, Entity Framework, TypeORM and Prisma declarations, `.sql` files and SQL
  statements in string literals. Modules that use them get `DATA_ACCESS` edges, and data coupling
  is rated per store and per component on its own scale. Stores can be merged with
  `architecture.merge_data_stores`. The graph export includes the entities.
- Interface calls between services (closes #28): an HTTP call whose URL matches a route declared
  elsewhere in the repository becomes an `INTERFACE_CALL` edge. Routes come from Spring, Flask,
  FastAPI, Express, NestJS, ASP.NET Core and Go (net/http, gin, echo). Calls come from requests,
  httpx, fetch, axios, Angular HttpClient, RestTemplate, WebClient, Feign, C# HttpClient and Go
  net/http. A call that two modules could serve gives no edge.

### Changed

- Globs in `[scope]`, `security.include`/`exclude` and `reliability.include`/`exclude` are
  compiled when the configuration loads: an invalid glob is a configuration error that names its
  key, instead of an internal error later.
- Configuration errors raised by an MCP tool come back as tool errors, not internal errors.
- The model file `open-axis-2026` rates data coupling with its own points (rating kind
  `points`).

## [0.6.0] - 2026-12-12

### Added

- Reports and trends (milestone M6):
  - delta quality between two revisions (`open-axis delta`): new, changed, new and changed, and
    removed code, with file ratings and risk changes;
  - snapshots (`open-axis snapshot`) with ratings, objective statuses, finding counts, open
    findings, time to resolve and change activity;
  - static HTML and Markdown reports (`open-axis report`) with trends, objective progress and
    process signals, and a multi-repository overview with a library inventory;
  - prioritised findings across models (`findings --rank prioritized`);
  - Open Axis never lets git download missing objects of a partial clone.
  See `docs/reports.md`.

## [0.5.0] - 2026-12-12

### Added

- Open-source health, offline part (milestone M5, part 1):
  - a dependency inventory from about 30 manifest and lockfile formats across npm, pnpm, Yarn,
    Bower, LibMan, Python, Maven, Gradle, Ivy, sbt, Go, Cargo, Composer, RubyGems, NuGet, SwiftPM,
    pub and Hex. Only production dependencies count, and transitive ones are found by walking the
    lockfile's graph from the direct ones;
  - unmanaged dependencies: `.jar` and `.dll` files and JavaScript libraries copied into the
    repository;
  - license, stability and management risks with ratings; license policies
    (`open_source.license_policy`) and exclusions with reasons (`open_source.exclude`);
  - `open-axis open-source`, `findings --model open-source`, and the MCP tool
    `opensource_get_risks`;
  - SBOM export (`open-axis sbom`, CycloneDX 1.6 or SPDX 2.3 JSON, with risk and rating
    properties) and import (`.open-axis/sbom/`, `open_source.sbom`, `open_source.source`);
  - the AI technology inventory.
  See `docs/open-source.md`.
- Open-source health, network part (milestone M5, part 2):
  - vulnerabilities from OSV, online or from an offline OSV database (`open_source.osv_database`),
    with fixed, next and latest versions; they also appear among the security findings
    (`security/open-axis-open-source/<advisory>`);
  - freshness and activity from deps.dev and the Packagist, pub and Hex registries, measured to
    the committer date of `HEAD`, with their ratings; licenses from the registries;
  - network access only with consent (`--network`, `network.enabled`), to a fixed list of hosts,
    with a 24-hour cache, never for packages matching `open_source.blocklist`;
  - a CVSS 3.x and 4.0 base-score calculator, matching every score in NVD's 2020 to 2025 feeds;
  - open-source health in the change check: fails on fixable violations of the objectives;
  - the MCP tool `opensource_get_vulnerabilities`, the `dependency-researcher` agent, and the
    open-source part of `triage-findings`;
  - SBOM export with vulnerabilities, release dates and next and latest versions.
- Manual security and reliability findings (`open-axis findings add`), kept in
  `.open-axis/findings.jsonl` with the reviewer's Impact and Exploitability labels.
- Finding activity (`new`, `recurring`, `resolved`) in the JSON output of `open-axis findings`,
  and `findings --group-by activity|tool|severity|status|cwe|location|model`.
- `open-axis ratings --component <path>` and `--technology <language>`.
- `open-axis architecture worst --show-authors`: who changed each component, on request only.
- A Kotlin dependency resolver, sharing Java's index so mixed Java and Kotlin repositories resolve
  across both (refs #29). Kotlin modules now count for module coupling, component independence,
  component entanglement and the architecture model.
- A C# dependency resolver: namespaces (also enclosing ones), `using` aliases, `using static`
  and `global using` (refs #29).
- A Rust dependency resolver: crates from `Cargo.toml`, modules from the file layout, `use`
  declarations, `crate::`/`self::`/`super::` paths, workspace crates and re-exports (refs #29).
- A PHP dependency resolver: namespaces, `use` imports of classes and functions, qualified and
  fully qualified names, resolved as PHP resolves them (refs #29).
- A Ruby dependency resolver: constants by lexical scope (`module Shop; class Orders`),
  `A::B` paths, superclasses, `require_relative` and `require` of repository files (closes #29).
- A GitHub Action (`action.yml`) that runs the change check on pull requests, uploads SARIF to
  code scanning and keeps one pull request comment up to date. The engine is installed from the
  action's own source. CI recipes for GitHub, GitLab and Azure Pipelines are in `docs/ci.md`.
  Only security, reliability and open-source findings become code scanning alerts by default
  (`code-scanning-models`, and `check --sarif-models`).
- Normative unit fixtures for Kotlin, PHP, Ruby, C, C++, Swift, Scala and Dart, so every supported
  language is covered; deviations from Lizard are documented in the fixtures.

### Changed

- `security.enabled_rules` and `disabled_rules` entries ending in `/` name every rule under them,
  for example `security/open-axis-open-source/`; the lists also apply to dependency
  vulnerabilities.

### Fixed

- PHP units: a parameter with a default value no longer swallows the next one; the declared
  parameters are counted (Lizard counted `$a, $b = 1` as one).
- Scala units end at their own closing brace. Lizard ended them on the next definition's line,
  adding a line to every method and making neighbouring methods overlap.
- `open-axis triage` reports an invalid decision before it asks for a git identity.

## [0.4.0] - 2026-12-12

### Added

- Security and reliability (milestone M4, part 1):
  - built-in rules for hard-coded credentials, weak hashes, disabled TLS verification, command,
    code and SQL injection, unsafe deserialization, debug mode, and three reliability defects;
  - scanner adapters for Gitleaks (secrets), Bandit, Opengrep or Semgrep (your rule files) and
    Ruff;
  - SARIF import (`open-axis import-sarif`, `.open-axis/sarif/`) with CWE classification and
    suppressions;
  - cross-tool deduplication and the security and reliability ratings;
  - `findings --model`;
  - security and reliability verdicts in the change check (a secret always fails it);
  - the MCP tools `security_get_findings` and `reliability_get_findings`, and security findings
    in `guardrails_quality_check`.
  See `docs/security.md`.
- Security models and severity (milestone M4, part 2):
  - categories from MITRE's CWE views: OWASP Top 10 2021 and 2025 (release candidate), CWE Top 25
    and ISO/IEC 5055 security and reliability, plus Open Axis's reliability top 10;
  - the CWE benchmark: severities before triage from the CVSS scores of 159,768 CVEs published from
    2021 to 2025, per CWE and attack vector, following `project.deployment`;
  - CWE references in findings;
  - reproducible build scripts in `scripts/`.

- Triage and process (milestone M4):
  - the `triage-findings` skill with a scoring guide for Impact and Exploitability;
  - remediation deadlines for open security findings (`security.sla_days`): findings past their
    deadline in `ratings`, and due dates in `security_get_findings`.

### Changed

- **Breaking:** `[tools]` can no longer be set in repository configuration; give scanner paths in
  the environment (`OPEN_AXIS__TOOLS__<NAME>`). A repository can no longer choose which program
  Open Axis runs.

## [0.3.0] - 2026-12-12

### Added

- Dependency graph (milestone M3, part 1):
  - tree-sitter extraction and resolvers for Python, TypeScript, JavaScript, Java and Go, which
    under-report and never over-report (`docs/dependencies.md`);
  - external dependencies per module, and manual corrections (`architecture.add_dependencies`,
    `architecture.remove_dependencies`);
  - `open-axis architecture graph` as JSON, CSV or DOT, per module or per component.
- Maintainability properties that need the graph:
  - module coupling (fan-in risk profile), component independence and component entanglement,
    with their findings and ratings;
  - module coupling in the change check (`introduced`, `worsened`, `improved`, `fixed`).
  Languages without a resolver are reported as `partial`.
- Architecture model (milestone M3, part 2):
  - every directory with production modules is a component, with utility components
    (`architecture.utility`);
  - the graph properties: code breakdown, component coupling, adjacency, cohesion and
    communication centralization;
  - the process properties from git history: bounded evolution, knowledge distribution and
    component freshness. Authors stay opaque; `architecture.process_metrics = false` turns them off;
  - sub-characteristic, architecture and structure ratings per component, and the system's
    architecture rating;
  - `architecture.rules` and `architecture.layers`, with undesirable-dependency and
    cyclic-dependency findings;
  - `open-axis architecture internal|deps|worst|findings`, architecture ratings in
    `open-axis ratings`, and the MCP tools `architecture_get_internal`,
    `architecture_get_external_deps`, `architecture_get_worst_dirs` and
    `architecture_get_findings`.
- Architecture drift in the change check (`--models architecture`): undesirable, cyclic,
  bypassed-gateway and new dependencies between components, `introduced`, `worsened`, `improved`
  or `fixed`. It never fails the check unless `--fail-on architecture` is given.
- Plugin: the `architecture-explorer` agent (Claude Code), the `explore-architecture` and
  `architecture-drift` skills, and the `architecture_explorer` nudge, now on by default.

### Changed

- The maintainability verdict compares a change with the system on the code-level properties
  (unit properties, duplication and module coupling), so both sides are rated like with like.

## [0.2.0] - 2026-12-12

### Added

- Agent loop (milestone M2): the hook contract (`open-axis hook`) for Claude Code, Codex, git and
  generic runtimes, with prompt nudges, the end-of-turn change check (`continue-once`, `notify`,
  `off`), session state and fail-open behaviour; a Claude Code and Codex plugin with the skills
  `setup`, `change-feedback`, `diagnose` and `autofix`; the MCP server (`open-axis mcp`) with
  `guardrails_quality_check`, `check_changes`, `maintainability_get_ratings`,
  `maintainability_get_findings`, `get_finding` and `update_finding`; the committed triage ledger
  (`open-axis triage`, `findings --status`, `findings --history`, inline acceptance); advisory git
  hooks and a pre-commit hook; `open-axis init --agents-md`; setup guides for other agents.

## [0.1.0] - 2026-12-11

### Added

- Maintainability engine (milestone M1): file categories and source roots, unit extraction with
  Lizard for 15 languages, lines of code, duplication, risk profiles, ratings, sub-characteristics
  and the overall maintainability rating of the `open-axis-2026` model, and refactoring candidates.
- Change check: base-revision detection, unit matching, `introduced`, `worsened`, `improved` and
  `fixed` findings, and the maintainability verdict against objectives.
- Commands `check`, `analyze`, `ratings`, `findings`, `explain`, `init` and `doctor`, with text,
  JSON, Markdown, SARIF, JUnit and GitHub annotation output.
- Configuration in `open-axis.toml` or `pyproject.toml`, environment overrides and `extends`.
- Release workflow: tag-triggered build, provenance attestations, GitHub release, and PyPI trusted
  publishing once enabled (see `RELEASING.md`).
- Project foundation: specification (`docs/SPEC.md`), architecture decision records, roadmap,
  community health files, CI, and the `open-axis` package skeleton with a `--version` command.

[Unreleased]: https://github.com/WouterStemgee/open-axis/compare/v0.15.0...HEAD
[0.15.0]: https://github.com/WouterStemgee/open-axis/compare/v0.14.0...v0.15.0
[0.14.0]: https://github.com/WouterStemgee/open-axis/compare/v0.13.0...v0.14.0
[0.13.0]: https://github.com/WouterStemgee/open-axis/compare/v0.12.0...v0.13.0
[0.12.0]: https://github.com/WouterStemgee/open-axis/compare/v0.11.1...v0.12.0
[0.11.1]: https://github.com/WouterStemgee/open-axis/compare/v0.11.0...v0.11.1
[0.11.0]: https://github.com/WouterStemgee/open-axis/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/WouterStemgee/open-axis/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/WouterStemgee/open-axis/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/WouterStemgee/open-axis/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/WouterStemgee/open-axis/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/WouterStemgee/open-axis/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/WouterStemgee/open-axis/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/WouterStemgee/open-axis/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/WouterStemgee/open-axis/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/WouterStemgee/open-axis/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/WouterStemgee/open-axis/releases/tag/v0.1.0
