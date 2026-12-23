---
name: vibe-check
argument-hint: "[directory of the application]"
description: >
  Vibe check: scores how vibe coded an application with a user interface feels, from 0
  (hand-crafted) to 100 (pure prompt soup), with evidence for every point, and names the few
  defects behind the score. Never changes code. Use for "how vibe coded is this", "does this app
  feel AI-generated", "is this a demo or a real product".
---

# Vibe check

A vibe coded application dazzles on the demo path and is thin behind it. This skill measures that
gap from the source and reports a **Vibe Index**. The index is your judgement of how the application
feels, kept apart from Open Axis's ratings, which are measurements. The tier names are a joke about
that feeling: people write vibe coded applications by hand too.

## 1. Find the application

Take the directory from `$ARGUMENTS` or the request. With several applications in the repository and
none named, take the one with the most screens and say so. Without a user interface the rubric does
not apply: say that, point at `diagnose`, and stop.

List its **screens**: the pages and dialogs a user can reach by clicking, or the sections of a
single-page site. A widget that is on every page is one screen.

Then name its **main flows**, the two or three things a user comes to do, and follow each one from the
button through the server code and background jobs to where it ends: stored, sent, handed to another
site, or nowhere. You are done when you can say for each main flow whether it does what it promises.

## 2. Collect evidence

Start with what Open Axis measured. It is a starting point: it finds only the fakes that a comment
admits to.

- `open-axis findings --model reliability --format json --limit 1000`, of which you need three rules:
  `simulated-call` and `placeholder-implementation` (code that stands in for work it does not do) and
  `swallowed-exception` (a failure nobody hears about, unless ignoring it is right there).
- `open-axis ratings`: duplication above 5% points at prompt strata.

Then read the screens, with the hooks, stores and data files behind them. Evidence is a `path:line`
that you read, in the files as they are now, in code that ships. For something that is missing, cite
the place where it belongs. Stories, demonstrations, fixtures and tests are not evidence.

## 3. Score

Give each category the level that describes it best, and the lower one when two fit:

- **None**: you looked and found nothing, or one small slip.
- **Some**: a few places, in an application that mostly does better.
- **Much**: it keeps coming back, and a user would notice it.
- **Full**: it is the rule here. The exception is what you would have to search for.

A main flow that fails in ordinary use, in the way a category describes, makes that category at least
**Much**; when most main flows do, it is **Full**. A refresh and a double click are ordinary use.

| Category | None | Some | Much | Full |
|---|---|---|---|---|
| Polish without depth | 0 | 8 | 16 | 25 |
| Stock look | 0 | 7 | 14 | 20 |
| Happy path only | 0 | 7 | 14 | 20 |
| Prompt strata | 0 | 5 | 10 | 15 |
| Odd priorities | 0 | 4 | 7 | 10 |
| Stock phrases | 0 | 4 | 7 | 10 |

- **Polish without depth.** A finished screen in front of something that does not work: simulated
  calls, invented data shown as real, buttons and settings that do nothing, a success message for
  something that did not happen, a main flow that cannot finish. A feature that says it is not
  available yet is honest and does not count.
- **Stock look.** The default look of a component kit, on screens without an identity of their own.
  Plain defaults are Some. Much and Full need the costume as well: several of indigo-to-purple
  gradients, glass cards, gradient headings and sparkle icons together. Using a kit, an icon library
  or a font is not evidence.
- **Happy path only.** Work lost on refresh, a submit button that can be pressed twice, a failure
  that only reaches the console, no answer to empty or odd input. All of these show in the source.
- **Prompt strata.** Each screen made as if the others did not exist: its own button, card, spacing
  or colours where a shared one exists, the same helper written again, two screens that contradict
  each other on a fact. Compare the same element on three screens. Repeated code that no user can
  see is Some at most.
- **Odd priorities.** Extras that were built (confetti, animations, a chat bubble, themes) next to
  basics of this application that were not. Without a missing basic there is nothing to score; the
  level is how much a user misses it.
- **Stock phrases.** Text that would fit any product or any business in this trade ("Supercharge your
  workflow", "stunning views"), and emoji as labels. A phrase with a meaning of its own here ("next
  level" in a training app) is the domain's. Specific text elsewhere on the screen lowers the level.

Count a fault once, in the category that describes it best. A category that the source cannot answer
is **not judged**: leave its maximum out. The index is the points given ÷ the maximum of the judged
categories × 100, rounded.

| Index | Tier |
|---|---|
| 0–19 | 1 · Hand-Crafted |
| 20–39 | 2 · AI-Assisted |
| 40–59 | 3 · Vibe-Forward |
| 60–79 | 4 · Peak Vibe Coded |
| 80–100 | 5 · Pure Prompt Soup |

You are done when every category above None names its places, and you have opened each place again to
check that it says what you claim.

When the user has the application running and asks you to look at it, try the main flows there too:
refresh halfway, press Back, submit twice, submit nothing. Starting it is up to the user.

## 4. Report

1. **Vibe Index: N/100, tier**, and one sentence that says why in this application's own terms.
2. The table: category, points out of the maximum, evidence (`path:line` and what is there).
3. **Worth fixing**: at most five defects, each with its place and the fix in one sentence. Order them
   by what they do to a user: first a main flow that cannot finish, then a success message for
   something that did not happen, then the rest. Say which ones come from uncommitted changes. A
   real security or privacy problem that you came across goes below the list.
4. **Matters of taste**: the look and the wording, in one or two lines. These need no fix.
5. What was not judged, and that the index is a judgement of how the application feels: not an Open
   Axis rating, and not a claim about who or what wrote the code.

Keep the tone light about the application and kind to its maker. Offer to fix the defects.
