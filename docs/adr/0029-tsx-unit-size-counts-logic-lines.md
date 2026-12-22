# 0029. Unit size in TSX and JSX counts logic lines, not markup

- **Status**: Accepted
- **Date**: 2026-12-21

## Context

Unit size is a unit's lines of code (SPEC §8, §9.1.2). In a React component, most of those lines
can be JSX markup: tags, attributes and text, one per line, with no decision in them. A component
of 50 lines of markup and 5 of logic rated like a function of 55 lines of branching code.

Field feedback from a TypeScript monorepo showed the effect after a refactoring: very-high-risk
unit size fell from 28.5% to 0.3% of the code, but high risk rose from 15.4% to 28.6%, and most of
that was components whose markup counted line for line. The way out the rating pointed to, split
the markup into ever smaller components, is the arbitrary splitting that SPEC §9.1.10 warns
against.

Analysis reads a `.tsx` file with the reference extractor's TypeScript reader and a `.jsx` file
with its JavaScript reader (`source.ts`, `source.js`). Those count every line of markup as a line
of code, element text included. The TSX reader (`tsx_reader`) knows where markup is, but counts
lines differently. Unit LOC is also the unit's weight: in all three unit risk profiles and in a
finding's weight (unit LOC ÷ system LOC, SPEC §10.2).

## Decision

We will measure unit size in `.tsx` and `.jsx` files as the unit's lines of code without the lines
that hold only JSX markup: tags, attributes whose values are string literals or bare names,
element text, and expression containers that hold only a bare name, a member access, a spread of
one, a literal or a comment. A line with any other token counts, so a line with a call, an
operator, a ternary, `&&`, an arrow function or `.map(` in a container counts, and so does the
`))}` that closes one.

Lizard's own JSX tokenizer, run through `tsx_reader`, decides which tokens are markup, whichever
reader counted the file's lines. Each unit records the number of its own lines of code that hold
only markup (`Unit.markup`); unit size is `loc - markup`.

`Unit.loc` does not change. File LOC, volume, duplication, McCabe complexity and parameters stay
the reference extractor's. A unit's weight stays its LOC in every unit risk profile and in its
findings, so the markup counts as code of the unit, in the category its logic puts it in. A
finding's `measure` keeps the metric name `loc`, with the unit size as its value, and its message
says how many lines of markup it left out.

## Consequences

- TSX and JSX unit size ratings change; nothing else does. On the monorepo above, at its current
  revision, unit size went from 2.4 (moderate 22.5%, high 23.5%, very high 7.0%) to 3.5 (moderate
  24.0%, high 20.4%, very high 2.7%), and the maintainability rating from 3.4 to 3.6. The units
  that moved most were privacy, credits and specimen pages of prose and markup. Components with
  state, effects and conditional rendering kept most of their size, and none of their complexity.
- The risk profiles still add up to the same LOC across the three unit properties, because the
  weight is unchanged: a component of mostly markup now puts all its LOC in the low category.
- A pinned model's numbers change for TSX and JSX. The extractor fingerprint is part of the cache
  key, so cached facts are read again.
- Markup is read twice for these files: once by the reader that counts lines, once by the TSX
  tokenizer. The cost is small and the results are cached.
- Unit size now depends on what the JSX tokenizer sees as markup. Where it gives up on a tag (for
  example a generic arrow function `<T,>(x: T) => x`), the line counts, which errs towards the
  old measure.

## Alternatives considered

- **Change `Unit.loc` itself.** Then the markup lines would also leave the weight of unit
  complexity and unit interfacing, and the refactoring-candidate weight. A complex component would
  look smaller in every property, which hides complexity the decision did not mean to touch, and
  the three unit profiles would no longer cover the same code.
- **Leave markup out of file LOC and volume too.** Markup is code to read and change, and volume,
  duplication and the test code ratio would shift for every TSX file. The problem was only that a
  unit's markup made it look like long logic.
- **Count markup at a reduced rate (for example one in three lines).** Any rate is arbitrary and
  still penalises a page of prose. A line with logic in it counts in full under this decision.
- **Raise the unit size thresholds for TSX.** The thresholds are calibrated for all languages
  together (SPEC §9.6.5), and a component with 40 lines of logic is as hard to follow as a function
  with 40 lines.
