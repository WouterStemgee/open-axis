# 0041. Recalibrate the maintainability tables: open-axis-2026.2

- **Status**: Accepted
- **Date**: 2026-12-22

## Context

The tables of `open-axis-2026.1` ([ADR 0012](0012-first-calibrated-model.md)) were measured with Open
Axis 0.8.0. Release 0.14.0 reads the units of C#, Kotlin, PHP, Python and Ruby from their grammars
([ADR 0036](0036-units-from-the-grammar.md)), leaves Python annotations that never run out of fan-in
([ADR 0035](0035-python-annotations-that-never-run.md)) and corrected many dependency edges. ADR 0036 left
the tables alone and asked for a new measurement: until then, ratings compare today's measurements with
a scale built from yesterday's.

We measured the same 31 systems at the same commits with 0.15.0.dev0 (429,397 LOC). To know where a
difference comes from we also measured them with 0.8.0, which gives the committed results of 2026.1 to
the last digit, and with 0.13.0. The rating points that move, by the unchanged rule of SPEC §9.6.5:

| Column | 5 stars | 4 | 3 | 2 |
|---|---|---|---|---|
| Unit size, moderate or worse | 22.67 → 16.91 | 48.00 | 60.00 | 75.00 |
| Unit size, high or worse | 7.16 → 6.05 | 24.20 | 30.25 | 43.32 |
| Unit size, very high | 2.27 | 9.10 | 11.72 → 11.38 | 31.00 → 29.57 |
| Unit complexity, moderate or worse | 11.40 → 11.22 | 20.70 | 31.70 → 34.36 | 50.71 → 49.61 |
| Unit complexity, high or worse | 1.88 | 7.50 | 17.70 → 18.56 | 31.08 → 28.17 |
| Unit complexity, very high | 0.28 | 1.10 | 7.05 → 6.86 | 16.13 → 15.21 |
| Unit interfacing, moderate or worse | 7.74 → 7.80 | 15.40 | 22.88 → 21.76 | 36.11 → 37.17 |
| Unit interfacing, high or worse | 0.85 | 3.40 | 4.81 → 4.80 | 16.93 → 17.74 |
| Unit interfacing, very high | 0.23 | 0.90 | 1.12 | 11.07 → 11.57 |
| Module coupling, moderate or worse | 2.42 | 9.70 | 40.44 → 37.23 | 75.67 → 70.67 |
| Module coupling, high or worse | 1.32 | 5.30 | 31.54 → 23.34 | 60.31 → 54.50 |
| Module coupling, very high | 0.45 | 1.80 | 20.18 → 10.05 | 36.31 → 30.65 |
| Duplication | 1.45 | 5.80 | 7.25 | 17.98 → 18.00 |

Component independence and entanglement do not move. No unit column moved between 0.8.0 and 0.13.0, so
those shifts are all from 0.14.0. So are module coupling's, but for 1.16 of the 8.20 points in the 3-star
column of high or worse and 3.65 of the 5.66 in the 2-star column of very high.

What that does to the ratings of the 31 systems, both times measured with 0.15.0.dev0:

| Rating | Mean shift | Lowest | Highest | Systems with another star level |
|---|---|---|---|---|
| Overall | −0.03 | −0.11 | +0.03 | 1 (httpx, 2.49 → 2.51) |
| Unit size | −0.05 | −0.25 | 0.00 | 1 |
| Unit complexity | +0.01 | −0.18 | +0.16 | 2 |
| Unit interfacing | 0.00 | −0.10 | +0.05 | 0 |
| Module coupling | −0.18 | −0.50 | 0.00 | 5 (rich, cobra, okhttp, ripgrep, serde) |
| Duplication and the component properties | 0.00 | 0.00 | 0.00 | 0 |

With 31 systems a point is uncertain, so we checked that the shift is not an accident of the choice of
systems. Leaving out any one system moves module coupling's 3-star point for very high risk to between
8.9 and 10.7, never near 20.2. In 1,000 resamplings of the systems, applied to both measurements, the 3-
and 2-star points of module coupling's high-or-worse and very-high columns stayed or became stricter in
at least 95%. Most points of the unit properties went both ways.

## Decision

We will:

1. **Ship the new tables as a model of its own, `open-axis-2026.2`.** Module coupling decides it. The
   share of very-high-risk code that still earns 3 stars halves: under the old table a system gets up
   to half a star too much for coupling, because the scale still holds the fan-in that the old
   engine counted. The other properties move little, but a model has one measurement, so they move too.
2. **Leave `open-axis-2026.1` and its numbers as they are.** Whoever pins it keeps the same ratings.
3. **Make `open-axis-2026.2` the default in 0.15.0**, in place of `open-axis-2026.1` (ADR 0012).
   Without it, everyone who pins nothing keeps a coupling rating that is too high. It does move their
   ratings a second time after 0.14.0, without a change to their code, so the changelog says so before
   they upgrade, and `model.name = "open-axis-2026.1"` keeps the old scale.
4. **Keep the results of every model** in `benchmark/results/<model>/`. Both models can be derived
   again from them, and a test does.
5. **Add `scripts/compare_models.py`**, which prints the tables above for any two models.

The systems, the commits, the calibration rule, the 4-star limits, the risk categories and the
architecture scales do not change.

## Consequences

- ADR 0036 bounded the effect by calibrating without the nine systems of the corrected languages, and
  expected real corrections to move the points less. That did not hold everywhere: the 3-star point of
  unit complexity moved 2.7 percentage points where it expected at most 0.6, and the 5-star point of
  unit size moved 5.8 and became stricter, not looser. The effect on ratings is still small.
- From 0.15.0, a repository that pins no model is rated with `open-axis-2026.2`. An objective or a CI
  gate on a rating can fail where it passed before.
- Under `open-axis-2026.2`, code rates the same or lower for module coupling and unit size, and a little
  higher or lower for the other unit properties. A coupling rating of 3.5 or more does
  not change.
- Ratings under the two models cannot be compared. Every report names its model.
- Two sets of results are 31 more small files. An old model is measured again by checking out the
  release it names.
- The benchmark is still small, and 13 systems still calibrate the component values. More systems
  would make the points firmer than measuring these again.

## Alternatives considered

- **Record the measurement and keep only 2026.1.** Defensible for the overall rating, which moves by at
  most 0.11, but not for module coupling, which people and agents read, and set objectives on, by
  itself.
- **Change the numbers of 2026.1.** Model names and ratings are public API: a pinned repository would
  move without a word.
- **Ship the model without making it the default.** Nobody's ratings would move unasked, but the default
  would stay a scale we know to be too lenient on coupling.
- **Move module coupling only.** Smaller, but such a table is no longer what the rule gives for any one
  measurement, so nobody could derive it again.
- **Add systems in the same step.** It would hide which differences come from the engine.
