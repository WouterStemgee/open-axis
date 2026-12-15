# 0019. Team security models instead of the planned ones

- **Status**: Accepted
- **Date**: 2026-12-15

## Context

The specification listed three planned security models: `pci-dss-4`, `owasp-asvs-5` and
`owasp-lcnc-top10`. Open Axis ships a model only when it can be built reproducibly from a published
CWE mapping (issue #35). We looked for one again in December 2026:

- **OWASP ASVS 5.0** dropped the CWEs that ASVS 4.0.3 listed per requirement.
- **OpenCRE**, which links standards through common requirements, holds ASVS 4.0.3 only (277
  requirements, no 5.0). It holds PCI DSS 4.0, but links requirement 6.2.4, the secure-coding
  topics, only to a process requirement that no CWE links to. A mapping through shared common
  requirements would give requirement 6.5.3 (least privilege) 59 CWEs and the coding topics none.
- **PCI DSS** publishes no CWE mapping; scanner vendors publish their own for their products.
- **The OWASP Low-Code/No-Code Top 10** names no CWEs, and its project has moved on to a Citizen
  Development Top 10.

Teams that must report against these standards often hold a mapping already, from a vendor or an
audit.

## Decision

We will not ship these three models. Instead, `security.model_file` names a team's own
CWE-to-category file in the repository, which replaces `security.model`:

1. **The format** is that of the shipped data files: `model`, `source`, `categories`, `cwe`, and
   optionally `license`.
2. **The file is repository content:** at most 1 MB, inside the repository, with identifiers
   checked against strict patterns. Its source and category titles reach output only quoted and
   capped, as SPEC §16 requires for repository text.
3. **Unlisted CWEs inherit** along the Research Concepts view, as in the shipped models. The view's
   ChildOf relations ship as a data file built by `scripts/build_security_models.py` from the same
   CWE catalog as the models. The script and the run-time loader share one implementation of the
   inheritance (`open_axis.security.cwe_ancestry`).

## Consequences

- Teams can categorise findings by PCI DSS, ASVS 5.0 or any other scheme they have a mapping for,
  and Open Axis distributes no mapping that nobody published, and no licensed content it may not
  redistribute.
- The rating and reports name the team model and its quoted source, so a reader can see where the
  categories come from.
- Rebuilding the data files from CWE 5.0 reproduces the shipped models byte for byte, with the
  shared inheritance.
- If a standard publishes a CWE mapping later, it can become a shipped model as before.

## Alternatives considered

- **Deriving PCI DSS from OpenCRE**: the links are too coarse for requirement 6 (see above).
- **Writing our own PCI DSS mapping**: it would look authoritative without being so.
- **Exact matching for team models, without inheritance**: scanners report specific CWEs (such as
  CWE-564 for Hibernate injection) that a team mapping rarely lists.
