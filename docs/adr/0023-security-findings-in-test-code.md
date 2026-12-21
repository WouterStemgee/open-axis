# 0023. Security findings in test code, test vectors, and when the deadline clock starts

- **Status**: Accepted
- **Date**: 2026-12-21

## Context

The first analysis of a 96k-LOC TypeScript monorepo reported two `critical` secrets and five `high`
hardcoded credentials, every one in a `*.test.ts` file: the RFC 6238 TOTP seed, a made-up token in
a test of redaction, and placeholder passwords in test fixtures. Each was already "past the
remediation deadline", because the deadline counted from the commit that introduced the line,
months before anyone ran Open Axis. The team triaged all of them as false positives, and the
first thing the security model taught them was to distrust it.

Three rules caused this:

1. Secrets were always `critical` and failed every change check, wherever they were.
2. Nothing knew the published test vectors that tests copy verbatim.
3. First detection was the introducing commit (git blame), so a repository that adopted Open Axis
   inherited every old finding as overdue.

## Decision

1. **Test code is at most `low`.** A security finding in a file categorised as test code
   (SPEC §6.2) is lowered to `low`, after the CWE benchmark score. The exception is a secret that
   matches one provider's token format (gitleaks rules other than `generic-api-key`,
   `private-key`, `jwt`, `jwt-base64`, `curl-auth-header` and `curl-auth-user`): a real AWS or
   GitHub token in a test is still a live credential. Triage labels still set the severity
   afterwards. A secret that is `low` does not fail the change check on its own.
2. **Published test vectors are not secrets.** Gitleaks runs with an allowlist, and the built-in
   `hardcoded-credential` rule skips the same values: the HOTP and TOTP seeds of RFC 4226 and
   RFC 6238 (20, 32 and 64 bytes) as text, hex and base32. Gitleaks already ignores the example
   keys of cloud providers' documentation.
3. **The clock starts when Open Axis was adopted.** First detection is the later of the
   introducing commit and the first commit in `HEAD`'s history that added `open-axis.toml` or a
   file under `.open-axis/`. Without one, a finding is detected at `HEAD`. Deadlines stay
   deterministic: they depend only on the history.

## Consequences

- Repositories with secrets or credentials in test fixtures see `low` findings instead of
  `critical` and `high`, and their security rating rises.
- A team that adopts Open Axis gets the remediation periods to act on old findings, counted from
  the commit that brought Open Axis in. A repository that never commits an Open Axis file is never
  past a deadline; `open-axis init` writes `open-axis.toml`, which starts the clock.
- A real secret that a generic rule matches in a test file is `low`. Rotating credentials remains
  the team's call; the finding still shows the rule, file and line.

## Alternatives considered

- **Leave test code out of the security scan**: hides a provider token committed in a fixture,
  the one case that matters.
- **Record first detection in a state file**: either written during analysis, which Open Axis does
  not do to the repository, or kept outside it, which makes output depend on the machine.
- **An allowlist of values in configuration**: possible later; the built-in list covers the values
  every project copies from the RFCs.
