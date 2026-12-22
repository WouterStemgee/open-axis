# Open Axis

**Open, local-first code quality guardrails for coding agents.**

[![CI](https://github.com/WouterStemgee/open-axis/actions/workflows/ci.yml/badge.svg)](https://github.com/WouterStemgee/open-axis/actions/workflows/ci.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/WouterStemgee/open-axis/badge)](https://scorecard.dev/viewer/?uri=github.com/WouterStemgee/open-axis)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

Coding agents write code that works and passes its tests, and quietly leave behind long functions,
copy-pasted blocks, tangled dependencies and risky packages. Open Axis measures that, locally, and
tells the agent exactly what *its own change* made worse, at the moment it can still fix it.

> **Status: pre-alpha.** The [specification](docs/SPEC.md) is a complete first draft. The
> implementation is being built milestone by milestone; see the [roadmap](docs/ROADMAP.md). Nothing
> is released to PyPI yet.

## What it does

- **Change guardrail.** When your agent finishes a turn, Open Axis compares the changed code with
  the base revision and hands the agent a short, prioritised list of what got worse: secrets and
  security findings on new lines, units that grew too long or too complex, new duplication, new
  dependency cycles, risky new packages. The agent fixes them or says why not. Commits and pushes
  are never blocked, and the agent is handed findings at most once per prompt.
- **An open quality model.** Maintainability ratings for unit size, unit complexity, unit
  interfacing, duplication, module coupling, component independence and component entanglement,
  architecture ratings per directory, and findings-based models for security, reliability and
  open-source health. Every definition and threshold is
  documented in the [spec](docs/SPEC.md#9-quality-models).
- **Diagnose, fix, triage.** Agent skills find the single most valuable refactoring, carry it out
  safely on a branch with verification, and triage security and dependency findings into a
  committed, reviewable ledger.
- **Architecture awareness.** A local dependency graph lets agents explore structure and catch
  architecture drift in a change.
- **Works where your agent works.** A Claude Code, Cowork and Codex plugin (hooks, skills, agents),
  a Claude Desktop extension, an MCP server for any MCP-capable agent or chat app (including the
  ChatGPT desktop app), a CLI, git hooks and SARIF for CI.
- **Private by design.** No account, no telemetry, no network unless you turn it on, and it never
  executes the code it analyses.

## Quick start

Open Axis needs git 2.31 or later and is not on PyPI yet. With [uv](https://docs.astral.sh/uv/) you can run it straight from
this repository:

```bash
uv tool install git+https://github.com/WouterStemgee/open-axis@v0.13.0
```

Then, in any git repository:

```bash
open-axis check       # what did my change make worse, compared with the base branch?
open-axis ratings     # maintainability ratings of the whole system
open-axis findings    # refactoring candidates, highest impact first
open-axis init        # write open-axis.toml with the defaults
```

`open-axis check --format markdown|json|sarif|junit|github` produces reports for pull requests and
CI, and `--fail-on objectives` turns the verdict into an exit code. `open-axis delta`, `snapshot` and `report` add delta
quality between revisions, trends and multi-repository overviews
([docs/reports.md](docs/reports.md)).

For your agent, install the plugin (Claude Code shown; see [docs/agents.md](docs/agents.md) for
Codex, Cowork, Claude Desktop, the ChatGPT desktop app and other agents):

```text
/plugin marketplace add WouterStemgee/open-axis
/plugin install open-axis@open-axis
```

Open Axis measures maintainability, architecture, security, reliability and open-source health.

Open-source health reads about 30 manifest and lockfile formats offline. From them it gives
license, stability and management risks, an SBOM, and an AI technology inventory. With your
consent (`--network`), or with an offline OSV database, it adds known vulnerabilities, freshness
and activity ([docs/open-source.md](docs/open-source.md)).

## How it works

```mermaid
sequenceDiagram
  participant U as You
  participant A as Coding agent
  participant S as Open Axis (local)
  U->>A: "Add discount codes to checkout"
  A->>A: edits code
  A-->>S: Stop hook: about to report done
  S->>S: measure changed files vs base revision
  S-->>A: 2 findings: apply_discount complexity 6 → 14, new clone of 9 lines
  A->>A: extracts validation, reuses the existing helper
  A-->>S: Stop hook again
  S-->>A: clean
  A->>U: "Done. Quality check clean."
```

## Documentation

- [Specification](docs/SPEC.md): what Open Axis measures and how it behaves.
- [Architecture](docs/architecture.md): shaping the component tree with configuration.
- [Open benchmark](docs/benchmark.md): how the rating tables are calibrated.
- [Architecture decision records](docs/adr/README.md): why.
- [Roadmap](docs/ROADMAP.md): in which order it gets built.
- [Prior art](docs/prior-art.md): how Open Axis relates to other tools.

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
