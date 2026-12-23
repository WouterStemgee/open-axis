# Architecture decision records

We record decisions that shape Open Axis as short Architecture Decision Records (ADRs), following
[Michael Nygard's format](https://cognitect.com/blog/2011/11/15/documenting-architecture-decisions).
[GOVERNANCE.md](../../GOVERNANCE.md) says which changes need one.

## Process

1. Copy [`0000-template.md`](0000-template.md) to the next free number with a short, kebab-case
   title.
2. Fill it in with status `Proposed` and open a pull request containing the ADR (and, ideally, the
   change it decides).
3. When the pull request is merged, the status becomes `Accepted`. A later ADR that replaces it sets
   the old one to `Superseded by NNNN` and links both ways.

ADRs are never deleted. They are the project's memory of *why*.

## Index

| ADR | Title | Status |
|---|---|---|
| [0001](0001-record-architecture-decisions.md) | Record architecture decisions | Accepted |
| [0002](0002-python-engine-with-lizard-and-tree-sitter.md) | Python engine with Lizard and tree-sitter | Accepted |
| [0003](0003-advisory-by-default.md) | Advisory by default, one continuation per change | Accepted |
| [0004](0004-local-first.md) | Local-first: no network by default, no telemetry, never execute analysed code | Accepted |
| [0005](0005-judge-changes-against-the-base-revision.md) | Judge changes against the base revision, not a stored baseline | Accepted |
| [0006](0006-open-quality-model.md) | An open, documented quality model and an open benchmark | Accepted |
| [0007](0007-one-hook-contract-thin-integrations.md) | One hook contract, thin agent integrations | Accepted |
| [0008](0008-external-scanners-via-sarif.md) | External scanners as optional adapters, SARIF as interchange | Accepted |
| [0009](0009-committed-triage-ledger.md) | Findings triage in a committed ledger | Accepted |
| [0010](0010-apache-2-no-cla.md) | Apache-2.0, no CLA | Accepted |
| [0011](0011-mcp-server-without-sdk.md) | Implement the MCP server without the SDK | Accepted |
| [0012](0012-first-calibrated-model.md) | The first calibrated model: open-axis-2026.1 | Accepted |
| [0013](0013-loose-files.md) | Judge loose files like SIG, and by their volume | Accepted |
| [0014](0014-split-proposals.md) | Propose how to split a component's loose files | Accepted |
| [0015](0015-split-benchmark.md) | Measure split proposals against groupings people made | Accepted |
| [0016](0016-package-layout.md) | Group Open Axis's package by purpose, without cycles | Accepted |
| [0017](0017-loose-files-in-the-change-check.md) | Report loose files in the change check | Accepted |
| [0018](0018-code-breakdown-in-the-stop-hook.md) | The stop hook warns about files added to flat directories | Accepted |
| [0019](0019-team-security-models.md) | Team security models instead of the planned ones | Accepted |
| [0020](0020-one-mcp-server-for-several-repositories.md) | Serve several repositories from one MCP server | Accepted |
| [0021](0021-pass-through-components.md) | A pass-through directory takes its subdirectory's ratings | Accepted |
| [0022](0022-flat-directories-in-every-analysis.md) | Report flat directories in every analysis | Accepted |
| [0023](0023-security-findings-in-test-code.md) | Security findings in test code, test vectors, and the deadline clock | Accepted |
| [0024](0024-runtime-references-in-module-coupling.md) | Module coupling counts runtime references; intended hubs are accepted | Accepted |
| [0025](0025-file-roles.md) | Give every file a role, and report directories and modules that mix roles | Accepted |
| [0026](0026-cycle-free-role-aware-splits.md) | Propose splits without new cycles, by role, and from the user's seeds | Accepted |
| [0027](0027-core-is-not-a-utility-by-default.md) | `core` is not a utility by default | Accepted |
| [0028](0028-file-roles-in-the-change-check.md) | Report the file-role rules in the change check and the stop hook | Accepted |
| [0029](0029-tsx-unit-size-counts-logic-lines.md) | Unit size in TSX and JSX counts logic lines, not markup | Accepted |
| [0030](0030-rules-on-packages-and-roles.md) | Architecture rules on external packages and file roles | Accepted |
| [0031](0031-direction-without-configuration.md) | Dependency direction without configuration: instability, unstable dependencies and proposed layers | Accepted |
| [0032](0032-transitive-vulnerabilities-by-default.md) | Scan transitive dependencies for vulnerabilities by default | Accepted |
| [0033](0033-git-without-trusting-the-repository.md) | Use git without trusting the repository, and fail the gate when secrets were not checked | Accepted |
| [0034](0034-hooks-check-in-a-worker-process.md) | Hooks check code in a worker process | Accepted |
| [0035](0035-python-annotations-that-never-run.md) | Python annotations that never run are type-only references | Accepted |
| [0036](0036-units-from-the-grammar.md) | Read units from the grammar where Lizard misreads ordinary code | Accepted |
| [0037](0037-one-finding-per-rule-and-dependency.md) | One finding per configured rule, and one per dependency | Accepted |
| [0038](0038-one-answer-on-file-roles.md) | One answer on file roles for findings and split proposals | Accepted |
| [0040](0040-what-a-check-covers-by-default.md) | A check covers security, dependencies and cycles by default | Accepted |
| [0041](0041-recalibrated-model.md) | Recalibrate the maintainability tables: open-axis-2026.2 | Accepted |
| [0042](0042-stand-in-code.md) | Report code that stands in for work it does not do | Accepted |
