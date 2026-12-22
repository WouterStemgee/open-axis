# 0033. Use git without trusting the repository, and fail the gate when secrets were not checked

- **Status**: Accepted
- **Date**: 2026-12-22

## Context

Open Axis promises never to run code of the repository it analyses, to stay off the network by
default, and to report what a change made worse. It reads repositories through git, and git acts on
what a repository says:

- Its configuration can name programs that git starts by itself: hooks, a file system monitor,
  content filters, text conversion, a signature checker. A clone does not carry that configuration;
  an archive or a shared folder does.
- Its tracked `.gitattributes` can hide the lines of a file from a diff, and can apply a filter that
  the user has installed. Checking out a revision with Git LFS contacts the host that the repository
  names.
- Gitleaks starts git itself, with the same consequences, and exits with status 0 and an empty
  report when that git prints an error, or even a warning about an attribute.

Switching off hooks for one command, as Open Axis did, covers a small part of this. And when the
secret scanner failed, the check said nothing, so a gate passed that had not looked.

## Decision

We will treat git's configuration and attributes as untrusted input:

- Every git process gets, through its environment, settings that win over every configuration file
  and switch those programs off. Content filters and configured hooks have names, so we list them
  from the configuration first and switch off each one. Filters from the user's own configuration
  are switched off too: they run in the repository's folder and may load its files.
- Diffs show every file as text, and a modified file for which git gives no line numbers counts as
  changed on every line. Git does not look inside submodules, whose configuration we do not list.
- The working tree is compared through a temporary copy of the index.
- `snapshot --revision` writes the files from git objects into a worktree made without a checkout.
- Gitleaks reads history from a temporary bare repository that borrows the objects of the real one
  and has no configuration, attributes, hooks or references.

We will fail closed on secrets. When Gitleaks is installed and enabled but fails, the security
verdict is `unknown` and failed, and `--fail-on` with `objectives` or any severity matches.

We will require git 2.31 (March 2021), the first version that reads settings from
`GIT_CONFIG_COUNT`. Open Axis already used an option that 2.31 introduced.

## Consequences

- New ways in which git starts programs need a new setting here. Git 2.54, for example, also
  runs hooks defined in the configuration, which the older setting for hooks does not cover; the tests run each kind of
  program with plain git first, so they show when one stops working.
- A repository whose content filters change files (Git LFS, git-crypt, notebook cleaners) may show a
  file as modified when only its timestamp changed, since the filter that would show the two are
  equal does not run. Git compares timestamps first, so this is rare. Snapshots of a revision see
  the stored form of such files.
- A CI job in which Gitleaks crashes or times out now fails, where it used to pass. The report says
  why.
- Hooks start as many git processes as before: the settings are read in the call that already
  looked for partial clones.

## Alternatives considered

- **`git --attr-source=<empty tree>`** ignores tracked attributes, but needs git 2.41 and leaves
  `.git/info/attributes`.
- **Switch filters off only when the repository's own configuration names them**: a filter in the
  user's configuration can still load code from the folder it runs in, and Git LFS, usually
  configured there, is the one that uses the network.
- **Show Gitleaks the real repository with `--text`**: it then reads compiled files as text and
  reports strings in them as private keys, and a warning from git still ends its scan.
- **An `unknown` security verdict that does not fail**, as for open-source health: a change could
  then pass the gate by making the scanner fail. A vulnerable dependency that was not measured is
  found by the next analysis; a leaked secret is already public by then.
- **Fail when Gitleaks is not installed**: every project that uses only the built-in rules would
  fail. That is a stable choice, visible in `open-axis doctor` and in a note.
