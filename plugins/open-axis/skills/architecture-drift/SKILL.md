---
name: architecture-drift
description: >
  Checks what the current change does to the dependencies between components before it is pushed
  or proposed: forbidden dependencies, new cycles, calls that bypass a component's entry modules,
  and dependencies between components that had none. Fixes drift or explains why a new dependency
  is intended. Use before pushing, before opening a pull request, or for "does my change respect
  the architecture".
---

# Architecture drift

Judge the change's dependencies against the base branch and act on what it introduced.

## Steps

1. Run `open-axis check --models architecture --format json`. Add `--base <branch>` when the
   change targets a branch other than the default.
2. For every finding with `change` `introduced` or `worsened`, by rule:
   - `architecture/undesirable-dependency`: a rule in `open-axis.toml` forbids it. Go through
     the component the rule allows, or move the code to the right side of the boundary. When the
     message names a package, the module may not import it (`to_package`): move the code that
     needs the package to an outer layer behind an interface. When the rule names roles
     (`from_role`, `to_role`), move the call into a file of the allowed role, such as a hook
     between a component and an adapter. Change a rule only when the user says the rule is out of
     date.
   - `architecture/cyclic-dependency`: the change closes a cycle between components. Remove the
     lightest dependency in the cycle: move what it needs, or invert it through an interface owned
     by the depending component.
   - `architecture/bypassed-gateway`: the change reaches past the entry modules other components
     use. Call the entry modules; extend them if they lack what is needed.
   - `architecture/new-dependency`: two components that were independent now depend on each
     other. Keep it only if it is intended, and say so in the change description with one
     sentence on why.
   - `architecture/code-breakdown`: the change added a file directly to a directory that has
     more than 10 loose files. Put the file in the subdirectory it belongs to, creating one if
     several files share its purpose. If the directory as a whole needs regrouping, run
     `open-axis architecture split <directory>` and show the user the proposal instead of moving
     many files unasked.
   - `architecture/mixed-roles`: the change put view files (components, styles) and model files
     (hooks, logic, adapters) side by side in one directory, or added to a directory that already
     mixed them. Put the files the change added where the message says that side lives (a
     `model/` subdirectory, or the repository's `hooks/` directory). Moving files the change did
     not add is the user's call: name them instead. `open-axis architecture roles <directory>`
     shows each file's role; if a role is wrong, fix it in `[roles]` rather than moving code.
3. Run the check again until only intended new dependencies remain.

## Report

List what you fixed and how, and each dependency you kept with the reason. Architecture findings
never fail the check unless CI runs it with `--fail-on architecture`.
