# 0027. `core` is not a utility by default

- **Status**: Accepted
- **Date**: 2026-12-21

## Context

The default `architecture.utility` pattern gave the utility role to any path segment named
`common`, `core`, `shared`, `util`, `lib`, `helper` or `framework`, and their plurals. Edges to a
utility component do not count towards other components' coupling or adjacency, and the utility
component itself is not rated on them (SPEC §9.2.2).

`core` names two different things. In Open Axis's own package, `core/` is the shared base that
every subpackage uses (ADR 0016). In clean and hexagonal architecture, and in a TypeScript
monorepo whose field feedback prompted this decision, `core` is the domain: the inner layer that
holds the ledger, the tax rules and the analytics. Making a domain a utility hides real coupling to
it, and nothing said so until `ratings` started naming the utility components (#142).

## Decision

The default pattern no longer matches `core`. A project whose `core` is a shared base adds it back:

```toml
[architecture]
utility = ['(^|/)(common|core|shared|utils?|libs?|helpers?|framework)(/|$)']
```

The other names stay: they name shared helpers in every convention we know of.

## Consequences

- Repositories with a `core` directory may see small rating changes: its incoming edges now count
  as coupling, and it is rated on coupling and adjacency itself. In the monorepo above, the
  architecture rating went from 4.1 to 4.2 and `packages` from 3.4 to 3.6.
- Open Axis's `core/` no longer has the utility role, which ADR 0016 relied on its name for. Its
  architecture rating goes from 4.33 to 4.30 (shown as 4.3 and 4.2, since ratings are truncated to
  one decimal). Open Axis keeps the default: every subpackage does depend on `core`, and that
  coupling is real.
- A wrong guess costs one configuration line, and `ratings` shows which components have the role.

## Alternatives considered

- **Keep `core`**: right for shared bases, but it hides coupling to a domain, the more costly
  mistake.
- **Decide from the graph** (high fan-in and no imports of sibling domain code): possible later,
  but it makes the role depend on the code's current shape, so it can change with every edit.
