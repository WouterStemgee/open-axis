# 0015. Measure split proposals against groupings people made

- **Status**: Accepted
- **Date**: 2026-12-14

## Context

ADR 0014 added split proposals with weights chosen on one example, Spokeshave's own package.
Before acting on a proposal we wanted to know how close it comes to what a person would do, and
tuning on one example invites overfitting.

## Decision

We will measure split proposals with a benchmark of groupings people made, and change the
algorithm only when the benchmark says so:

1. **Recovering real subdirectories.** For nine packages of the open benchmark that their authors
   split into subdirectories, every module below the package counts as loose; the proposal is
   compared with the real subdirectories.
2. **Matching groupings made by hand.** Three people grouped Spokeshave's flat package at commit
   `f16fc80` independently, before seeing a proposal. The proposal is compared with each, and the
   people with each other, which sets the bar.
3. **Score.** Pairwise F1 over files put in one group, leaving out pairs of two files that the
   people left at the top. `scripts/split_benchmark.py` writes `benchmark/split/results.json`.

On it, these changes to ADR 0014's algorithm raise the mean F1 from 0.21 to 0.44 and keep
Spokeshave's own package at 0.49:

- A file joins the larger of its first-word and last-word families, the last-word family on a
  tie: Guzzle's `ResponseException` belongs with the other exceptions, not with `ResponseCache`.
  Numbers are not words.
- Similarity adds shared neighbours (weight 0.15) to direct references (0.6) and words (0.25):
  files that the same modules use, or that use the same modules, belong together.
- Front ends count as users of shared files again, and a file is shared from 20% of the
  component's units. The merge threshold drops from 0.05 to 0.035.

We will also let anyone check a grouping (`--check`, MCP `grouping`) and report, for proposals and
checked groupings alike, the dependencies between the groups with what component entanglement would
mark. Each of the three groupings made by hand had cyclic dependencies between its groups, and so
did the proposal; nobody checks this by eye.

## Consequences

- Changes to proposals are measured; a change that helps the benchmark but hurts the groupings made
  by hand, or the other way round, shows up.
- The bar is honest: people agree with each other at 0.77 on Spokeshave's package, proposals at
  0.49. Proposals are a first draft. The useful loop is: propose, regroup by purpose, check, fix
  the cycles.
- The benchmark needs the open benchmark's clones and three hand groupings that only fit commit
  `f16fc80`; new hand groupings need a new case.

## Alternatives considered (all measured on the benchmark)

- **Mixing citations into the words** (`§9.1`, `RFC 7230`): no gain; grouping Spokeshave's modules
  by the section they cite most scores as low as the proposal does.
- **Weighting a file's docstring and name**, **a refinement pass that moves files to the group
  they fit best**, **letting similar families merge**: no gain or a loss.
- **A shared-file threshold of 25%**: better on recovered subdirectories, worse on the hand
  groupings, because those keep core modules at the top.
- **A language model grouping the files**: not deterministic and not local; an agent can regroup
  by purpose on top of the proposal and check the result.
