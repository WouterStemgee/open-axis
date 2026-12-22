# 0037. One finding per configured rule, and one per dependency

- **Status**: Accepted
- **Date**: 2026-12-22

## Context

A review of the architecture model found findings that hid each other and findings that repeated
each other.

- **Rules hid behind components.** An undesirable dependency was identified by its rule ID and its
  pair of top-level components. When two configured rules were broken between the same components
  (always the case when everything is in `src/`), one finding covered both and named one of them.
  Accepting it accepted the other rule too, also for code written later. The change check compared
  the weight per pair, so a change that broke one rule instead of another was "no drift" and passed
  `--fail-on architecture`.
- **One import, several findings.** The change check gives a dependency the first qualification that
  applies. The analysis of a whole system did not: an import against the layering, on a cycle,
  towards a less stable component gave three architecture findings.
- **One package, several findings with one identity.** A vulnerable package in two versions gave two
  findings with the same fingerprint, so one decision covered both while the counts said two.
- **An answer where nothing could be seen.** With one top-level component, no cycle between
  components can show and no module can be exposed. Component independence said 100%, and
  modularity five stars.

## Decision

1. **The configured rule is part of an undesirable dependency's identity.** Its fingerprint is the
   rule ID, the source component, the target component and the configured rule: a JSON array of its
   `from`, `from_role`, `to`, `to_role`, `to_package` and `bidirectional`. A layer rule has the
   patterns of its two layers. The rule's place in the list and its `reason` are not part of it, so
   reordering rules or rewording a reason keeps decisions attached. The change check weighs
   undesirable dependencies per rule as well, and locates every drift finding at a dependency that
   grew, in a file the change touched where there is one.
2. **The rule's `reason` is shown**, quoted and capped like other text from a repository
   (SPEC §16.5): in the message, and next to `configured_rule` in `architecture findings`.
3. **A whole-system analysis uses the change check's precedence**: undesirable, else cyclic, else
   unstable. A cyclic dependency whose target is also markedly less stable says that it is the one
   to break, so the direction that `architecture/unstable-dependency` showed is not lost.
4. **One open-source or vulnerability finding per package and risk**, and per advisory: it names
   every version in use with its fix. Fingerprints stay as they were defined, without a version.
5. **With one top-level component, component independence, component entanglement and modularity are
   `not measured`**, with the settings that look inside the component. Open Axis does not choose a
   depth: which directories are components is the team's decision.
6. **Consistent output fields**, by adding names and keeping the old ones: `references` next to
   `count` and `weight`; `id` and `status` on every row of `architecture findings`; `risks` with
   the same meaning in `open-source` and `opensource_get_risks`. An unknown path is an error in
   every command and tool.

## Consequences

- Decisions on `architecture/undesirable-dependency` findings recorded before this change no longer
  match: `open-axis analyze` records them as `FIXED`, and the findings are `RAW` again. They have to
  be taken again, per rule. Carrying them over would have accepted rules nobody had looked at.
- A maintainability finding stays next to an architecture finding for the same dependency:
  `maintainability/component-entanglement` is the located candidate behind the component
  entanglement rating, which would otherwise have a rating and nothing to improve.
- A system with one top-level component gets a maintainability rating from four sub-characteristics
  instead of five. The model's thresholds do not move: component independence and entanglement were
  calibrated on systems whose components depend on each other.
- `opensource_get_risks` shows an excluded risk at its level, where it was null; `excluded` still
  says that it does not count, and null now only means not measured.

## Alternatives considered

- **The rule's number in the fingerprint**: inserting a rule would detach every decision below it.
- **One finding per module dependency**: a layering added to an existing system would give hundreds
  of findings for one decision; the module dependencies are in `architecture findings`.
- **A default component depth for one top-level component**: right for `src/<feature>/`, wrong for a
  small package, and a guess the ratings would silently rest on.
