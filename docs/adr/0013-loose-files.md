# 0013. Judge loose files like SIG, and by their volume

- **Status**: Accepted
- **Date**: 2026-12-14

## Context

Spokeshave's own package, `src/spokeshave`, grew to 67 modules side by side: 70% of its code in
files directly in one directory, next to four small subpackages. Its architecture model did not
notice. The package rated 4.2 on structure and ranked behind smaller directories, so the
`diagnose` skill, which looks below 3.5, never proposed restructuring it.

Two parts of the model caused this:

1. **Code breakdown counted loose files only next to subcomponents.** The spec gave a leaf
   directory a code breakdown of 0, whatever its number of files. The published architecture
   guidance (SPEC §21) counts the files that sit directly in a component and in none of its
   subcomponents, for every component, and asks components with more than a handful of files to
   introduce subcomponents. With our definition a completely flat package scored perfectly, and
   adding one subpackage made it worse.
2. **Aggregation let subcomponents speak for files they do not hold.** A component's rating is the
   mean of its own rating and an internal rating, the LOC-weighted mean of its children's ratings.
   Loose files belong to no child, so they had no weight in the internal rating. In
   `src/spokeshave`, four tidy subpackages with 30% of the code made the internal rating 5.5 on
   code breakdown, and lifted the package's own 0.5 to 3.0. The guidance describes the internal
   profile as the children's ratings weighted by the share of the parent's volume each makes up,
   and says nothing about the remainder.

## Decision

We will:

1. Measure code breakdown as the number of a component's loose files: production modules
   directly in it, in none of its subcomponents. A leaf directory's loose files are all its files.
   A defined component has no directory structure to judge, so its code breakdown is not measured.
2. Weight a component's own rating by the LOC of its loose files in its internal rating, next to
   each child's rating weighted by the child's LOC. The own rating is the only measurement that
   covers those files. A component without loose files, and a component without subcomponents,
   rate as before.

Both apply to every architecture property, and change ratings, so they are called out in the
changelog. Neither changes a published limit or a model's rating points.

## Consequences

- Flat directories rate low on code breakdown, as the guidance intends; repositories that keep
  many files side by side see lower architecture ratings than before.
- A package cannot hide a mass of loose files behind a few small subpackages.
- The structure rating of `src/spokeshave` falls from 4.2 to 3.6. Its four other graph properties
  are near-perfect because nothing outside the package depends on it, so the rating still does
  not single it out: ratings alone are not enough to tell a person or an agent what to do. A
  finding for components with too many loose files, and a proposal for how to split them, are
  separate decisions.

## Alternatives considered

- **Keep 0 for leaf directories**: rewards flat packages and penalises the first step towards
  structure.
- **Rate loose files as a separate pseudo-component**: more precise for coupling and cohesion, but
  it adds a component that no directory or configuration names, to every view and output.
- **Count loose files only in the system rating**: hides where the problem is, which is what
  drill-down ratings are for.
