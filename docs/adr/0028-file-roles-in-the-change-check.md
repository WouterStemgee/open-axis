# 0028. Report the file-role rules in the change check and the stop hook

- **Status**: Accepted
- **Date**: 2026-12-21

## Context

ADR 0025 gave every file a role and added three rules on roles: `architecture/mixed-roles` (a
directory with view and model files), `maintainability/mixed-role-file` (a module whose exports
span families of roles) and `maintainability/file-name-casing` (a file named in another casing than
its siblings of the same role). Their findings appear in every analysis, but the change check
did not report them. Folders like the one that led to ADR 0025 grow mixed one file at a time
during agent sessions: an agent adding a hook to a component folder heard about it at the next
full analysis, when the folder had several more. ADR 0017 and ADR 0018 solved the same problem
for flat directories.

## Decision

We will report the three rules in the change check, comparing both sides of what the change
touched, as code breakdown does:

1. **`architecture/mixed-roles`**, with the architecture model, for each directory component that
   holds a changed file on either side: `introduced` when the directory mixes roles after the
   change and did not before, `worsened` when it has more files to move than before, `improved`
   when it has fewer, `fixed` when it no longer mixes them. The measure is the files to move
   before and after. A worse finding carries the standing finding's message (the files to move
   and where they go), located at the changed files among those to move, else at the changed
   files with a side; a better one at the changed files among those that had to move.
2. **`maintainability/mixed-role-file`**, with the maintainability model, for each changed
   module: `introduced` when it starts to mix families, `worsened` when its exports span more
   families, or as many with more exports outside its own family; `improved` and `fixed` the
   other way round, deletion included. The measure is the families before and after.
3. **`maintainability/file-name-casing`**, with the maintainability model, for each changed
   file: `introduced` when it breaks its siblings' casing and did not at the base revision;
   `fixed` when it did and no longer does, renamed or deleted, with the fingerprint of the
   finding at its old name. A file the change did not touch is not reported, even when the
   change's new files make it the odd one out.
4. **Findings stay advisory.** None of them changes a verdict. `--fail-on architecture` counts the
   mixed-roles finding like any architecture finding; `--fail-on` with a severity counts none of
   the three, because roles are a heuristic.
5. **The stop hook** runs the maintainability rules with the maintainability model, and the
   mixed-roles rule on its own, like code breakdown, unless `agent.mixed_roles = false`. The
   change check accepts `architecture/mixed-roles` as a check name for that.
6. **Cost.** Roles are read only for the files of the directories a change touched, and for the
   whole working side only when a mixed-roles finding needs the repository's directory names for
   its advice.

## Consequences

- An agent that adds a second hook to a folder of components, exports hooks from a module of
  formatters, or names one component in kebab case among PascalCase ones hears about it at the end
  of its turn, with the standing finding's advice. Like every stop-hook finding it is advisory
  (ADR 0003).
- Existing mixing stays quiet: a change that edits a mixed directory or module without making it
  worse reports nothing.
- A renamed directory that mixes roles is reported as introduced under its new path, as code
  breakdown does for a renamed flat directory.
- Findings on roles never fail CI through a severity; a team that wants a gate on mixed
  directories uses `--fail-on architecture`.
- No rule ID, fingerprint or JSON field changes. The configuration gains `agent.mixed_roles`.

## Alternatives considered

- **Leave them to the full analysis**: the problem ADR 0025 ends with; by the next analysis the
  folder holds several files to move, and the agent that added them has moved on.
- **One setting for all three rules in the stop hook**: the two maintainability rules come with
  the maintainability model, whose findings are not switched off one rule at a time; only the
  architecture rule needs its own switch, as code breakdown has.
- **Report every file a change makes an outlier of its directory's casing**: a change that adds
  files in the directory's majority casing would be told about an older file it never touched.
  The finding goes to the file the change touched, or nowhere.
- **Count role findings in `--fail-on` with a severity**: a heuristic classification would fail
  builds on names and exports a person may have chosen on purpose.
