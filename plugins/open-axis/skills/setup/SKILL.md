---
name: setup
description: >
  Sets up Open Axis for this repository: writes open-axis.toml (scope, base branch, objectives)
  and, when the user states preferences, .open-axis/profile.md with behaviour guidance for agents.
  Use when Open Axis is first used in a repository, when another Open Axis skill reports missing
  configuration, or for "set up open-axis", "configure the quality checks", "our base branch is …".
---

# Setup

Configure Open Axis for the repository at `git rev-parse --show-toplevel`. Never change project
code.

## Steps

0. **Engine.** Run `open-axis --version`. If the command is missing or older than the plugin,
   show the user the install command from the plugin's README
   (`uv tool install git+https://github.com/WouterStemgee/open-axis@v<plugin version>`) and run it
   only when the user agrees: installing downloads the engine, and Open Axis never uses the
   network without consent.
1. **Look before writing.** If `open-axis.toml` (or `[tool.open-axis]` in `pyproject.toml`) or
   `.open-axis/profile.md` exists, this is an update: show what is set and ask what to change.
   Never overwrite a populated value without the user's say-so.
2. **Initialise.** Run `open-axis init`. It writes `open-axis.toml` with the detected base branch,
   adds Open Axis's local folders to `.gitignore`, and marks the triage ledger `merge=union` in
   `.gitattributes`. It never overwrites an existing configuration.
3. **Inspect.** Run `open-axis doctor` and read the number of files per category and language. It
   prints counts, not paths: find the files behind a surprising count with `git ls-files`, for
   example `git ls-files '*.py'`. Look for obvious mistakes:
   generated code counted as production (add a `scope.generated` pattern), fixtures or examples
   counted as production (`scope.test` or `scope.exclude`), a monorepo that needs `project.source_roots`.
   Propose each change with the evidence (the path and why), and apply it only when the user agrees.
4. **Objectives.** Ask once whether the defaults suit the team: maintainability and new-and-changed
   code at 3.5. Record different targets under `[objectives]`.
5. **Behaviour guidance.** Ask, lightly, whether agents should follow team rules (for example
   "never touch `generated/`", branch naming such as `fix/<area>`, commit conventions). Write only
   what the user states to `.open-axis/profile.md`:

   ```markdown
   # Open Axis profile

   - **Branch naming**: fix/<area>

   ## Behaviour guidance

   - Never touch `generated/`.
   ```

6. **Report.** Show what was written and where each value came from, run `open-axis ratings`
   once so the user sees the starting point, and say that `open-axis.toml` and
   `.open-axis/profile.md` should be committed.

## Rules

- Do not guess values the repository does not show; ask.
- Keep `open-axis.toml` minimal: only values that differ from the defaults, plus the base branch.
