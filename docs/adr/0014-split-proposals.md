# 0014. Propose how to split a component's loose files

- **Status**: Accepted
- **Date**: 2026-12-14

## Context

Code breakdown now rates a component by its loose files (ADR 0013). A low rating tells a person
or an agent that a directory holds too many files, not what to do about it. Spokeshave's own
package grew to 67 loose modules because each new feature added one more file at the top: the
cheapest place for anyone, and especially for an agent, which sees no structure to follow.

A person who restructures such a directory reads three things: the file names (`cli_agent` and
`cli_reports` belong with `cli`), what each file uses and is used by, and what each file is about.
Software clustering research uses the same signals: naming patterns, dependency structure and the
vocabulary of identifiers, combined. Pure graph clustering (modularity) did poorly on our own
package: it merged unrelated features, followed whatever the command line imports, and moved
whole features into unrelated existing subpackages.

## Decision

We will add a split proposal for a directory component's loose files (SPEC §9.2.8), as a CLI view
(`spokeshave architecture split`) and an MCP tool (`architecture_get_split_proposal`). It:

1. keeps package markers and shared files (used by at least 15% of the component's units) where
   they are;
2. seeds groups from file names: files sharing their first word, or three or more sharing their
   last;
3. ignores the references of front ends, families that only markers and other front ends use,
   because an entry point uses everything;
4. merges the most similar clusters (average linkage over references, discounted for busy files,
   and TF-IDF word vectors), never two families, never beyond the code breakdown limit;
5. proposes only new subdirectories. It never proposes moving files into an existing one: on the
   benchmark that produced odd placements.

The proposal is deterministic advice. It never moves files, and it reads source text only.

## Consequences

- Agents and people get a concrete starting point instead of a low rating: on Spokeshave's own
  package, 67 loose files become 12 groups and 7 files that stay.
- The proposal sees structure and vocabulary, not intent. Files that serve one feature without
  referencing each other or sharing words stay apart, and group names are a hint. On our own
  package about half of the file pairs it puts together match a grouping made by hand beforehand;
  most of its groups would be accepted as they are, a few files would be placed elsewhere. It is a
  proposal to review, which is how the `explore-architecture` skill presents it.
- The weights and thresholds are ours, not published ones. They are constants in one module,
  tested with fixtures, and can change in a minor release before 1.0.
- A new MCP tool name and new JSON field names join the public API (SPEC §18).

## Alternatives considered

- **Modularity clustering on the dependency graph alone**: deterministic and well known, but on
  our package it grouped by what the command line happens to import.
- **Treating merged groups as one unit (centroid linkage)**: large groups attracted everything
  until they reached the size limit.
- **Asking a language model to group the files**: not deterministic, needs a network or a local
  model, and the skills can already do this on top of the proposal.
- **Only reporting the problem**: what we had; it did not change behaviour.
