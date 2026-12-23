# Security and reliability

Security and reliability are findings-based models ([SPEC §9.3](SPEC.md#93-security),
[§9.4](SPEC.md#94-reliability)): lists of findings to triage, with a rating derived from the open ones.
This page describes where the findings come from in this version.

## Sources

| Source | Model | Runs when |
|---|---|---|
| Built-in rules | security, reliability | always, in-process |
| [Gitleaks](https://github.com/gitleaks/gitleaks) | security (`security/secret`) | installed |
| [Bandit](https://github.com/PyCQA/bandit) | security | installed |
| [Opengrep](https://github.com/opengrep/opengrep) or Semgrep CE | security, reliability | installed and `security.rules` / `reliability.rules` name rule files |
| [Ruff](https://github.com/astral-sh/ruff) (bugbear and pylint error rules, repository configuration ignored) | reliability | installed |
| SARIF files | security, reliability | imported with `open-axis import-sarif`, or placed in `.open-axis/sarif/` |

**How scanners run:**

- Only scanners that read source text run: none of them loads code or plugins from the repository.
- A scanner is found on `PATH`, or at a path in the environment
  (`OPEN_AXIS__TOOLS__GITLEAKS=/opt/bin/gitleaks`). Repository configuration cannot name one, and a
  program inside the repository, or inside another worktree of it, runs only from a location git
  ignores, such as `.venv/`. The same goes for a link inside the repository to a program elsewhere.
- A scanner that fails is reported as `not run: gitleaks failed`. In the change check, a Gitleaks
  that is installed but fails makes the security verdict `unknown`, which fails: with `--fail-on`,
  `objectives` and every severity exit with status 1. Without Gitleaks, a note says that secrets
  were not checked, and the verdict rests on the other rules.
- Scanners read a temporary tree of the files in scope, so dependencies, build output and files
  outside the scope are skipped. Gitleaks reads every file git knows.
- Scanners use Open Axis's settings, not the repository's: `.gitleaks.toml`, `.gitleaksignore`,
  `.semgrepignore`, `.bandit` and Ruff's configuration are ignored, and so are inline
  suppressions (`# nosec`, `# noqa`, `nosemgrep`, `gitleaks:allow`). Accept a finding with
  `open-axis triage`, which records why.
- Opengrep and Semgrep run with metrics off and only the local rule files you list; when Opengrep
  is installed and enabled, it runs instead of Semgrep. Rule IDs do not depend on where the rule
  files are.
- Ruff reports every result as an error; Open Axis rates them `low`, and `medium` for pylint
  errors, a `return` in `finally` and a closure over a loop variable.

Tools that would execute repository code (ESLint, Clippy, golangci-lint plugins, RuboCop plugins,
SpotBugs) are import-only: run them in your own build and import their SARIF.

`open-axis ratings` lists the scanners that ran and the ones that are missing. Choose scanners with
`security.scanners` and `reliability.scanners`.

**Imported SARIF:**

- Results that are not failures (`kind` other than `fail`, `baselineState` `absent`) are skipped.
- Relative paths whose base is a CI checkout directory are read as relative to the repository root.
- Results outside the repository and malformed parts of a file are skipped with a note.
- Gitleaks results become `security/secret` findings.
- `open-axis import-sarif` stores only what Open Axis reads: no messages, snippets, code flows
  or fixes, so no source code or secret is kept.

`findings --format sarif` and the `report.sarif` of `check --out <dir>` write one run per tool, with CWE tags and
`security-severity` on security rules, for code scanning.

## Built-in rules

The built-in rules favour precision over recall. They match single lines of code, skipping comments
and blank lines.
Text inside a string literal is not code, so only the credential rule looks there. The two rules on
[stand-in code](#stand-in-code) read comments instead.

| Rule | CWE | Severity | Languages |
|---|---|---|---|
| `security/open-axis/hardcoded-credential` | 798 | high | all |
| `security/open-axis/weak-hash` | 328 | medium | Python, JavaScript, TypeScript, Java, Kotlin, Go, C# |
| `security/open-axis/tls-verification-disabled` | 295 | high | Python, JavaScript, TypeScript, Go, Java, Kotlin, C# |
| `security/open-axis/command-injection` | 78 | high | Python, JavaScript, TypeScript, Go |
| `security/open-axis/code-injection` | 95 | high | Python, JavaScript, TypeScript |
| `security/open-axis/sql-injection` | 89 | high | Python, JavaScript, TypeScript, Java, Kotlin, Go |
| `security/open-axis/unsafe-deserialization` | 502 | high | Python, Java, Kotlin |
| `security/open-axis/debug-enabled` | 489 | medium | Python |
| `reliability/open-axis/bare-except` | 396 | low | Python |
| `reliability/open-axis/mutable-default-argument` | 665 | low | Python |
| `reliability/open-axis/swallowed-exception` | 390 | low | Python, JavaScript, TypeScript |
| `reliability/open-axis/simulated-call` | 670 | medium | all |
| `reliability/open-axis/placeholder-implementation` | 670 | low | all |

`open-axis explain <rule>` shows a rule's definition and how to fix it.

The severities above are the rules' own. Security findings get the severity of their CWE benchmark
score instead (see below); reliability findings keep them.

A hard-coded credential is flagged only when all of these hold:

- the value is assigned to a name like `password`, `secret`, `api_key` or `token`, also with a
  type (`password: str = …`) or a `$` or `@` sigil;
- the name does not end in a word for where or how a credential is used (`_url`, `_path`,
  `_file`, `_name`, `_header`, `_pattern`, `_template`, `_arn`, `_id` and similar);
- the value is at least 8 characters, without spaces (a value with spaces is far more often a
  sentence than a credential);
- the value is not a placeholder, a path, a URL, a pattern or a template;
- the value contains a digit, or a symbol other than `-` and `_`.

A swallowed exception (`except KeyError: pass`, `catch {}`) is not flagged when a comment says why:
after it on its line, on the line above it, or on the line above the `try` it closes. Nor is an
empty catch inside a string on its line, such as an inline script a page writes into its HTML.

### Stand-in code

Stand-in code looks finished but does not do its work. It usually says so in a comment, and that is
what these rules read:

```ts
const submit = async () => {
  // Simulate API call                                    ← simulated-call
  await new Promise((resolve) => setTimeout(resolve, 2000));
  alert("Booking submitted!");
};

localStorage.setItem("settings", json); // in a real app, this goes to the backend
//                                         ↑ placeholder-implementation
```

Every check reports new stand-ins, also at the end of an agent's turn, without the rest of the
reliability model. The fix is to do the work, or to tell the user that the feature does not work yet.
Deleting the comment hides the finding and fixes nothing.

Test code and demonstration code (directories such as `examples/`, `demo/` and `mocks/`, and
`*.stories.*` files) may simulate. When simulating is what your program does, switch the rule off:

```toml
[reliability]
disabled_rules = ["reliability/open-axis/simulated-call"]
```

## Scope

Findings come from production and test code, plus the files matching `security.include` (or
`reliability.include`), minus those matching `security.exclude`. Imported results may also point
at other files git knows, such as Dockerfiles and infrastructure code. Secrets are reported in
every file git knows, minus `security.exclude`.

Disable rules with `security.disabled_rules`. List rules in `security.enabled_rules` to keep only
those. An entry ending in `/` names every rule under it: `security/open-axis-open-source/` for
every known vulnerability of a dependency. Rules are filtered before findings of different tools are merged, so disabling one tool's
rule never hides another tool's finding. Only findings of different tools merge; when one of them
is a secret, the merged finding is `security/secret`.

## In the change check

Without `--models`, a check covers security and, of reliability, only [stand-in code](#stand-in-code).
`open-axis check --models security,reliability` does three things:

- It runs the built-in rules on both versions of the changed files.
- It reports findings on changed lines as `introduced`, unless the base version has the same
  finding on an identical line; and base findings as `fixed` only when no identical line still has
  them.
- It looks for secrets on the changed lines of the version it judges (the working tree, the index
  with `--staged`, or the pushed commit in the pre-push hook) and in the change's commits.

The verdict fails when an introduced finding is more severe than `objectives.security_max_severity`
(or `reliability_max_severity`), and always fails when a secret is introduced. Secrets are never
shown, only the rule that matched and where.

## Categories and severity

Findings are categorised by the model in `security.model` (and `reliability.model`) through their
CWEs. The mappings are built by `scripts/build_security_models.py` from views that MITRE publishes
in the CWE catalog. A CWE that a view does not list takes the categories of its nearest listed
ancestors.

| Model | Source |
|---|---|
| `owasp-top10-2021` (default) | CWE view 1344 |
| `owasp-top10-2025` | CWE view 1450 (release candidate 1) |
| `cwe-top25` | CWE view 1435 (2025); each weakness is its own category |
| `owasp-asvs-4` | OWASP ASVS 4.0.3: the chapters V1–V14, with the CWEs its requirements list; licensed CC BY-SA 4.0 |
| `iso-5055-security` | CWE view 1305, CISQ security measures; each weakness is its own category |
| `reliability-top10` (default for reliability) | Open Axis's own categories, mapped from CWE |
| `iso-5055-reliability` | CWE view 1305, CISQ reliability measures |

Open Axis ships no model for PCI DSS 4.0.1, OWASP ASVS 5.0 or the OWASP Low-Code/No-Code Top 10:
none of them has a published CWE mapping to build one from ([ADR 0019](adr/0019-team-security-models.md)).
If your team holds one, for example from your scanner vendor, put it in the repository and point
`security.model_file` at it:

```json
{
  "model": "pci-dss-4-team",
  "source": "Our scanner vendor's PCI DSS 4.0.1 mapping, 2026 edition",
  "categories": {
    "6.2.4-injection": "Injection attacks",
    "6.2.4-crypto": "Attacks on cryptography usage"
  },
  "cwe": { "89": ["6.2.4-injection"], "78": ["6.2.4-injection"], "327": ["6.2.4-crypto"] }
}
```

```toml
[security]
model_file = "compliance/pci-dss-4.json"
```

A CWE that the file does not list takes the categories of its nearest listed ancestor, as in the
shipped models, so CWE-564 (SQL injection through Hibernate) counts as injection here. A file with a
problem stops the run with an error that says what is wrong. Its source and category titles appear
in reports and agent output quoted, as text from the repository.

The `owasp-asvs-4` data file is derived from OWASP ASVS, which is licensed
CC BY-SA 4.0, and is distributed under that licence (NOTICE, `LICENSES/CC-BY-SA-4.0.txt`); the
rest of Open Axis stays Apache-2.0.

Before triage, a security finding's severity comes from the **CWE benchmark**: the average CVSS base
score of the CVEs published in the five years before the model's release that carry the finding's
CWE and the attack vector of `project.deployment`. With fewer than 20 such CVEs, the CVEs of the
CWE's nearest ancestors count instead; when no ancestor has enough, the next more exposed attack
vector's score is used, so less exposure never means a higher severity. Every CWE in the catalog
has a score. `scripts/build_cwe_benchmark.py` builds it from every yearly NVD feed: 159,768 CVEs
published from 2021 to 2025 for `open-axis-2026`, recorded with the feeds' timestamps in the data
file. Findings show the score as their measure (`cwe_benchmark_cvss`).

- Secrets are `critical`, also after triage.
- Findings in test code are at most `low`, except a secret in a provider's token format (AWS,
  GitHub, Stripe, …), which stays `critical`. Published test vectors (the RFC 4226 and RFC 6238
  seeds) are not reported at all ([ADR 0023](adr/0023-security-findings-in-test-code.md)).
- A tool's `information` result keeps that severity.
- Reliability findings keep their rule's or tool's severity.
- After triage, the Impact and Exploitability labels decide, and the measure is dropped.

## Rating

The rating looks at the highest severity of open findings (`RAW`, `REFINED`, `WILL_FIX`, after
triage) per category of the security model ([SPEC §9.3.4](SPEC.md#934-security-rating)). Findings
without a category count as one more category.

## Triage and remediation deadlines

`/open-axis:triage-findings security` (or `reliability`) goes through the open findings with the
agent. It decides each as a false positive, an accepted risk, a decision for a person (`REFINED`)
or something to fix, and scores its Impact and Exploitability. False positives and accepted risks
need file-and-line evidence and the user's confirmation. The decisions are recorded in
`.open-axis/triage.jsonl`. `open-axis triage` records the same decisions from the command line.

An open security finding is due `security.sla_days` days after it was first detected: by default
14 days for critical, 30 for high, 60 for medium and 90 for low. First detection is the later of
the commit that introduced the flagged line (git blame) and the first commit that added
`open-axis.toml` or `.open-axis/`, when the repository adopted Open Axis; without such a commit,
`HEAD`. Deadlines are measured to the committer date of `HEAD`. `open-axis ratings` reports the findings past their deadline per severity, and the JSON
output lists the most overdue ones. `security_get_findings` gives each finding its due date.

```toml
[security]
sla_days = { critical = 7, high = 30, medium = 90, low = 180 }
```

## Manual findings

A reviewer records what no tool found with `open-axis findings add`:

```bash
open-axis findings add --model security --path app/search.py --line 42 \
  --title "SQL built from the search parameter" --impact HIGH --exploitability HIGH \
  --cwe 89 --remark "reached from the public search form"
```

Manual findings are kept in `.open-axis/findings.jsonl` (commit it with the triage ledger) and
listed with the tools' findings under the rule `security/manual` (or `reliability/manual`), with
tool `manual`. Their severity comes from the Impact and Exploitability labels and they start as
`REFINED`; the labels, the author (the git identity) and the remark are recorded in the ledger. A
manual finding follows its first line when lines move, and stays where it was when that line
changes. It is resolved by triage, or when its file is removed.

## Activity and grouping

Each finding has an activity: `new`, `recurring` (open again after it was fixed) or `resolved`.
The JSON output of `open-axis findings` carries it. `open-axis findings --group-by` groups
findings by `activity`, `tool`, `severity`, `status`, `cwe`, `location` (file) or `model`, as text
or JSON. A finding with several CWEs appears under each of them.
