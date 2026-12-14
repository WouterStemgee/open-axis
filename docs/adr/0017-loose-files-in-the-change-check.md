# 0017. Report loose files in the change check

- **Status**: Accepted
- **Date**: 2026-12-14

## Context

Open Axis's own package grew to 68 loose files before anyone noticed: agents added one module at a
time, and no single change looked wrong. Code breakdown (ADR 0013) rates a flat directory low and
split proposals (ADR 0014, ADR 0015) show how to group it, but both are read on demand. The change
check, which judges each change, said nothing about it.

## Decision

The change check reports a new rule, `architecture/code-breakdown`, for each directory component
to which a change added loose files, when the directory ends above the code-breakdown limit of the
model (10) and above its count at the base revision:

- `introduced` when the directory was at or under the limit, `worsened` when it was already over;
- located at the first file the change added there, with the other added files as related
  locations and the loose-file counts before and after as its measure;
- `low` while the directory still rates 3 stars or more, `medium` below;
- its message names `open-axis architecture split <directory>`.

Moving loose files out of a directory over the limit is reported as `improved`, or `fixed` once it
is at or under the limit. Defined components are not measured, as for code breakdown itself. The
finding is advisory like every architecture finding: it never fails the check unless `--fail-on`
names `architecture`.

The fingerprint is the rule and the directory, so the finding keeps one identity per directory
whichever file a change adds.

## Consequences

- Wherever the change check runs the architecture model (`open-axis check --models architecture`,
  the MCP `check` tool, the `architecture-drift` skill, CI with `architecture` among its models),
  a change that makes a directory flatter is reported at the file that did it, with the command
  that proposes subdirectories.
- The agent hooks run the maintainability model only, as before, so they do not report it. Whether
  the stop hook should run this one architecture check is a separate decision (ADR 0018).
- Changes to a directory that is already flat but that add no file report nothing, so existing
  debt stays quiet until someone adds to it.
- Rule IDs are public API: this adds one.

## Alternatives considered

- **A system-wide finding for every directory over the limit**: code breakdown already rates them,
  and a finding per directory without a change to attach it to would repeat the rating.
- **Failing the check**: a flat directory is a design question; the person decides, the check
  informs.
