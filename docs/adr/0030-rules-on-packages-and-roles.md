# 0030. Architecture rules on external packages and file roles

- **Status**: Accepted
- **Date**: 2026-12-21

## Context

`architecture.rules` matched module paths only (SPEC §9.2.7). Two kinds of boundary that clean
and hexagonal architecture care about most could not be written down:

- **The domain doesn't know the framework.** "`packages/core` must not import `react`, `next`,
  `@nestjs/*`, `drizzle-orm` or `postgres`" is about external packages, which are not modules in
  the graph. The dependency graph already records each module's external packages (SPEC §9.2.1),
  but no rule read them.
- **Views don't do I/O.** "A component must not call an adapter" is about what a file is, not
  where it lives. In a feature-grouped React app the two sit side by side, so no path pattern
  separates them. File roles (ADR 0025) say what each file is.

In a TypeScript monorepo whose field feedback prompted this, 15 model and state files imported
React and 10 of them called the API; whether that is wrong is the project's choice, but it could not
even be expressed.

## Decision

A rule gets three optional keys next to `from` and `to`:

- `to_package`: a regular expression on the name of an external package that a module imports.
  It replaces `to` and `to_role`; such a rule goes one way.
- `from_role` and `to_role`: a file role (built in, or from `roles.define`) that the module at that
  end must have. With a path pattern on the same end, both must hold.

A violation is an `architecture/undesirable-dependency` finding, the existing rule ID: a forbidden
import is an undesirable dependency like any other. Its pair is the importing component and the
package name, so its fingerprint is (rule, component, package). It points at the first line that
imports the package, and weighs one reference per importing module, because the graph records
which packages a module imports, not how often it uses them. In `architecture findings` and
`architecture_get_findings`, each dependency gets `external` (true for a package import), and a
package import has the package name as `target` and `target_component`.

In the change check, rules are read with the file roles of each version, so a file whose role
changes is judged by what it is now. A package import that a rule forbids is drift like a module
dependency: an import added by the change is `introduced`.

The configuration is checked at load: a rule needs `from` or `from_role`, and exactly one kind of
end (`to`/`to_role`, or `to_package`); role names must exist; errors name the rule's index.

## Consequences

- "The domain stays framework-free" and "views don't do I/O" become checkable, with no new
  finding type to learn and no new MCP tool.
- Rules on roles cost the role classification of the files they ask about (ADR 0025), which is
  computed once per analysis and only when a rule names a role.
- `external` is a new field in the findings view. A package name can coincide with a component
  name; their fingerprints then share a target, which is harmless because the rule and source
  component differ in practice, and the message says "package".
- A package used through a re-export of another module of the repository is charged to that
  module only; the graph has no transitive package imports.

## Alternatives considered

- **A new rule ID for package imports**: two rule IDs for one idea (a forbidden dependency), and
  every tool reading `undesirable-dependency` would miss them.
- **Package names as pseudo-modules in the graph**: they would count towards coupling, cycles and
  ratings, which measure the repository's own structure.
- **Roles as path patterns** (`from = "\\.hooks\\.ts$"`): works only where file names follow
  a convention; roles exist for the repositories where they don't.
