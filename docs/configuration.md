# Configuration

Open Axis works without configuration. To change something, put an `open-axis.toml` in the
repository root (`open-axis init` writes one) or a `[tool.open-axis]` table in `pyproject.toml`.
Write only what differs from the defaults. An unknown key or a wrong value is an error that names
the key.

This page covers what most repositories need. [SPEC §14](SPEC.md#14-configuration) lists every
setting with its default.

## The base branch

A change is compared with the base branch: `origin`'s default branch, else `main` or `master`. Set
it when yours is another one:

```toml
[project]
base = "origin/develop"
```

## What counts as production code

Only production code is rated. Open Axis recognises common test, generated and vendored files;
`open-axis doctor` shows how many files it put in each category. Add what it misses, as
gitignore-style globs:

```toml
[scope]
exclude = ["examples/", "db/migrations/"]  # left out entirely
test = ["**/testing/**"]                   # test code, besides the usual names
generated = ["*.pb.go", "src/api/client/"]
```

## Where the components start

Component ratings, cycles and architecture findings compare *top-level components*: the directories
directly below a source root, which is the repository root by default. When all code is in one folder,
such as `src/`, there is only one component and nothing to compare. Name the folder that holds the
components:

```toml
[project]
source_roots = ["src"]
```

`open-axis architecture internal` lists the components. [Shaping the component
tree](architecture.md) covers other layouts, and rules on which component may use which.

## Objectives

An objective is a target. A change to code that is below it fails when it makes that code worse.
Ratings run from 0.5 to 5.5; 3.5 is the lowest 4-star rating.

```toml
[objectives]
maintainability = 3.5              # the default
new_and_changed_code = 4.0         # stricter for what a change touches
unit_complexity = 3.0              # one property, besides the overall rating
security_max_severity = "medium"   # high and critical findings fail; the default is "high"
```

## The agent hooks

```toml
[agent]
mode = "notify"            # report with your next prompt, not during the turn; or "off"
max_findings = 5           # in one report; the default is 10
nudges = { guardrails = false }
```

[Turning things off](agents.md#turning-things-off) lists the other switches.

## Security, reliability and dependencies

```toml
[security]
disabled_rules = ["security/open-axis/weak-hash"]
exclude = ["tools/"]

[open_source]
exclude = [
  { purl = "pkg:npm/left-pad", dimension = "activity", reason = "small and finished" },
]

[network]
enabled = true  # look up vulnerabilities, licenses and releases; off by default
```

See [security and reliability](security.md) and [open-source health](open-source.md).

## Sharing and overriding

`extends = "../standards/open-axis.toml"` starts from another local file
([shared configuration](reports.md#shared-configuration)). An environment variable overrides any
setting for one run, with a TOML value:

```bash
OPEN_AXIS__AGENT__MAX_FINDINGS=5 open-axis check
```
