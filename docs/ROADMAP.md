# Roadmap

Milestones M0 to M7 are released. The [specification](SPEC.md) defines the behaviour, its
[capability matrix](SPEC.md#appendix-a-capability-matrix) says which milestone delivered what, and
the [changelog](../CHANGELOG.md) says what every release changed.

| Milestone | Released in | Scope |
|---|---|---|
| **M0 Foundation** | 0.1.0 | specification, decision records, CI, package |
| **M1 Maintainability engine** | 0.1.0 | unit measurements, duplication, ratings, the change check and the command line |
| **M2 Agent loop** | 0.2.0 | hooks, the Claude Code and Codex plugin, the MCP server, the triage ledger, git hooks |
| **M3 Architecture** | 0.3.0 | the dependency graph, coupling and component ratings, rules and drift |
| **M4 Security and reliability** | 0.4.0 | built-in rules, scanner adapters, SARIF import, security and reliability ratings |
| **M5 Open-source health** | 0.5.0 | dependency inventory, risks, SBOMs, the AI technology inventory; the GitHub Action |
| **M6 Reports and trends** | 0.6.0 | delta quality, snapshots, reports, the multi-repository overview |
| **Architecture model completed** | 0.7.0 | defined components, data stores, interface calls |
| **M7 Open benchmark** | 0.8.0 | the benchmark and the first calibrated model |

Releases since 0.8.0 build on these: split proposals, team security models, chat apps, file roles,
proposed layers and more language resolvers.

## Toward 1.0

- **A stable public API** ([SPEC §18](SPEC.md#18-compatibility-and-versioning)): options, output,
  rule IDs and tool names change only in a major version.
- **A documentation site.**
- **PyPI**, so that installing no longer needs a git URL ([RELEASING.md](../RELEASING.md#pypi)).

Open work is in the [issues](https://github.com/WouterStemgee/open-axis/issues).
