# 0042. Report code that stands in for work it does not do

- **Status**: Accepted
- **Date**: 2026-12-23

## Context

A coding agent that cannot finish a feature often writes something that looks finished: a form that
waits two seconds and then says the booking was submitted, or a purchase that sends a made-up
payment ID. The code is short, simple and tested on its happy path, so no rating sees it. One
application with six such places rates 3.9 for maintainability.

The idea came from a "vibe code" rubric that scores how much an application is a façade. Most of its
signs say something about style (gradients, icons, marketing phrases), or need the running
application. Open Axis measures neither. What is left is code that pretends.

We tried candidate patterns on 80 repositories: 49 projects of all kinds, and the 31 systems of the
open benchmark.

| Candidate | Matches | Outcome |
|---|---|---|
| a comment that says a call is simulated, faked or mocked | 3 | all real |
| a comment, or an `alert`, that says what "a real application" would do | 11 | 10 real, 1 in an example |
| the same words in any other string | 4 | none real: text on demonstration pages |
| a button whose handler does nothing (`onClick={() => {}}`) | 2 | none real: both on a page that shows components |
| a `catch` that only logs | 16 | many recover right after it |
| "for now" in a comment | 51 | nearly all ordinary notes |
| "simulate", "fake" or "mock" anywhere in a comment | 93 | nearly all ordinary words |

## Decision

1. **Two reliability rules read comments.** Whoever writes a stand-in usually says so in a comment.
   - `reliability/open-axis/simulated-call` (`medium`): a comment opens by saying that a call to a
     service, or the wait for one, is simulated, faked, mocked or pretended.
   - `reliability/open-axis/placeholder-implementation` (`low`): a comment says what "a real
     application" (implementation, project, system, …) would do, or an `alert` says so to the user.

   Both carry CWE-670, always-incorrect control flow, which `reliability-top10` places under logic
   and data flow.
2. **Test and demonstration code is left alone.** Simulating a service is its purpose. A directory
   named for examples, demos, samples, tutorials, playgrounds, showcases, stories, mocks or
   fixtures is demonstration code, and so is a `*.stories.*` file.
3. **Every check reports them.** The two rules join the default of
   [ADR 0040](0040-what-a-check-covers-by-default.md) on their own, without a reliability verdict.
   They pass its test: whether a new dependency is intended needs judgement, but whoever just wrote
   a simulated call knows that it is one. `reliability.disabled_rules` and `reliability.exclude`
   switch them off.

With these rules the 80 repositories have 13 findings, all real, and the benchmark has none.

## Consequences

- An agent that ends its turn on a simulated call is told to make the real call, or to tell the user
  that the feature does not work yet.
- A stand-in without a comment is not found, and deleting the comment silences the rule. The advice
  says that this fixes nothing; no rule on text can enforce it.
- The rules read English.
- A program whose job is to simulate a network, such as a load generator, can get findings that are
  false. It disables the rule or triages them.
- A reliability rating can drop, and CI with `--fail-on medium` or `--fail-on low` can fail on a new
  stand-in. `--fail-on objectives` does not change.

## Alternatives considered

- **A "vibe" score in the engine.** Style says nothing about whether code works: 7 of 21 web
  projects import the same icon library, which tells nothing about any of them. A score that mixes
  style with defects hides the defects. An agent skill can judge the rest of the rubric, outside the ratings.
- **Detecting AI-generated code.** Still not planned (SPEC, Appendix A.8). Who wrote a stand-in does
  not matter.
- **A rule on buttons that do nothing.** No real case in the measurement. An empty handler is also
  how a required property is filled in on purpose.
- **A rule on a `catch` that only logs.** It contradicts the advice of `swallowed-exception`, which
  is to handle the exception, log it or let it propagate.
- **Finding a wait followed by a success message.** This finds stand-ins without a comment, but the
  same shape is a legitimate pause in animations, retries and polling.
- **The whole reliability model in the default check.** Its other rules are matters of robustness
  that a team chooses to enforce.
