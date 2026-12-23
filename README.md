# Open Axis

**Open, local-first code quality guardrails for coding agents.**

[![CI](https://github.com/WouterStemgee/open-axis/actions/workflows/ci.yml/badge.svg)](https://github.com/WouterStemgee/open-axis/actions/workflows/ci.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/WouterStemgee/open-axis/badge)](https://scorecard.dev/viewer/?uri=github.com/WouterStemgee/open-axis)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

Coding agents write code that works and passes its tests, and quietly leave behind long functions,
copy-pasted blocks, tangled dependencies and risky packages. Open Axis measures that, locally, and
tells the agent exactly what *its own change* made worse, at the moment it can still fix it.

> **Status: beta.** Every planned model and integration up to the open benchmark is released
> ([roadmap](docs/ROADMAP.md)). Until 1.0, minor versions may change ratings, options and output;
> the [changelog](CHANGELOG.md) says so when they do.

## What it does

- **Change guardrail.** When your agent finishes a turn, Open Axis compares the changed code with
  the base revision and hands the agent a short, prioritised list of what got worse: secrets and
  security findings on new lines, calls that are only simulated, units that grew too long or too
  complex, new duplication, new dependency cycles, risky new packages. The agent fixes them or says
  why not. Commits and pushes
  are never blocked, and the agent is handed findings at most once per prompt.
- **An open quality model.** Ratings for maintainability and architecture, and findings for
  security, reliability and open-source health. Every definition and threshold is in the
  [spec](docs/SPEC.md#9-quality-models); the maintainability ratings are calibrated on an
  [open benchmark](docs/benchmark.md).
- **Diagnose, fix, triage.** Agent skills find the most valuable refactoring, carry it out on a
  branch, and triage security and dependency findings into a committed, reviewable ledger.
- **Architecture awareness.** A dependency graph lets agents explore the structure, and shows
  which dependencies between components a change adds.
- **Private by design.** No account, no telemetry, no network unless you turn it on, and it never
  executes the code it analyses.

## Quick start

Install the command with [uv](https://docs.astral.sh/uv/) (Open Axis is not on PyPI yet). It needs
git 2.31 or later:

```bash
uv tool install git+https://github.com/WouterStemgee/open-axis@v0.15.0
```

Then, in any git repository:

```bash
open-axis check       # what did my change make worse, compared with the base branch?
open-axis ratings     # ratings of the whole system
open-axis findings    # what to fix, most important first
open-axis init        # write open-axis.toml, only needed to change the defaults
```

`check`, after a change took a function's complexity from 2 to 16:

```text
open-axis: failed (base main, model open-axis-2026.2)
  maintainability  worsened: changed code 5.5 → 1.7, objective 3.5
  security         achieved: no introduced findings
  open-source      achieved: no added or upgraded packages

1. shop/checkout.py:4 apply_discount
   unit complexity 16 (was 2), guideline ≤ 5 [worsened, medium]
   Extract branches into well-named units, return early, or replace conditionals with a lookup or polymorphism.
2. shop/checkout.py:4 apply_discount
   unit interfacing 3 (was 2), guideline ≤ 2 [worsened, low]
   Group parameters that belong together into an object, or split the unit so each part needs fewer inputs.
3. shop/checkout.py:4 apply_discount
   unit size 18 (was 4), guideline ≤ 15 [worsened, low]
   Split the unit into smaller units that each do one thing, named after what they do.

not run: cycles between components (only one top-level component: shop; set project.source_roots or maintainability.component_depth to look inside it)
not checked: reliability beyond stand-in code, and new dependencies between components (name them: --models reliability,architecture)

Fix the cause. Do not split code arbitrarily, suppress rules, or change tests to make findings disappear. If you leave a finding, say why.
```

**Reading a rating.** Ratings run from 0.5 (worst) to 5.5 (best) and round to 1 to 5 stars, so 3.5
is the lowest 4-star rating. That is the default objective. A change fails on maintainability only
when its code is below the objective *and* worse than it was. `not measured` never means "good".

## Connect your agent

For Claude Code, install the plugin, with hooks, an MCP server, skills and agents:

```text
/plugin marketplace add WouterStemgee/open-axis
/plugin install open-axis@open-axis
```

[Using Open Axis with coding agents](docs/agents.md) covers Codex, Cowork, Claude Desktop, the
ChatGPT desktop app, Cursor and other MCP clients, and git hooks. For pull requests, see
[continuous integration](docs/ci.md).

## Documentation

| Guide | About |
|---|---|
| [Agents](docs/agents.md) | the plugin, the MCP server and git hooks |
| [CI](docs/ci.md) | GitHub Actions, GitLab CI, Azure Pipelines |
| [Configuration](docs/configuration.md) | the settings most repositories need |
| [Architecture](docs/architecture.md) | components, rules, layers and splitting directories |
| [Dependency resolution](docs/dependencies.md) | what the dependency graph sees, per language |
| [Security and reliability](docs/security.md) | built-in rules, scanners, SARIF and triage |
| [Open-source health](docs/open-source.md) | dependencies, licenses, vulnerabilities and SBOMs |
| [Reports](docs/reports.md) | delta quality, trends and multi-repository overviews |
| [Open benchmark](docs/benchmark.md) | how the ratings are calibrated |

The [specification](docs/SPEC.md) defines all behaviour, and the
[decision records](docs/adr/README.md) say why. [Prior art](docs/prior-art.md) compares Open Axis
with other tools.

## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) and the
[Code of Conduct](CODE_OF_CONDUCT.md). Issues labelled
[good first issue](https://github.com/WouterStemgee/open-axis/labels/good%20first%20issue) are a
good place to start. Report security issues privately as described in [SECURITY.md](SECURITY.md).

## License

[Apache License 2.0](LICENSE), except the OWASP ASVS 4.0 security model's data file, which is
derived from OWASP ASVS and licensed [CC BY-SA 4.0](LICENSES/CC-BY-SA-4.0.txt); see
[NOTICE](NOTICE) for every third-party source. Open Axis is an independent open-source project. It is not
affiliated with, endorsed by, or compatible by certification with any commercial code-quality
product. Product names mentioned in the documentation are trademarks of their owners.
