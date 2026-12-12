# 0012. The first calibrated model: spokeshave-2026.1

- **Status**: Accepted
- **Date**: 2026-12-12

## Context

ADR 0006 keeps the published 4-star limits and derives the 5-, 3- and 2-star points with fixed
factors (× 0.5, × 1.5, × 2.25) until an open benchmark calibrates them. The derived points made
ratings away from 4 stars arbitrary: a system was 3 stars at 1.5 times the 4-star share and 2 stars
at 2.25 times, whatever real systems look like. Spokeshave's measurement also differs from the
reference platforms' (fan-in counted per referencing statement, its own unit rules), so the derived
points could be far from where real systems fall.

## Decision

We calibrate the maintainability tables from an open benchmark of 31 open-source repositories in
10 languages (431,335 LOC), measured with Spokeshave's default configuration and each
repository's non-production folders excluded (docs/benchmark.md):

1. The 5-, 3- and 2-star maxima of each cumulative profile column and system value are the 5th,
   65th and 95th percentiles of the benchmark systems, the points of a 5/30/30/30/5 distribution
   of stars. The 4-star limit stays the published one, so the benchmark itself is not spread
   5/30/30/30/5.
2. Every band keeps a width of its own: the 5-star point lies between a quarter and three
   quarters of the 4-star limit, the 3-star point is at least 1.25 times the 4-star limit, and the
   2-star point at least 1.25 times the 3-star point. Otherwise a percentile of 0.0, or one just
   above the 4-star limit, would make a tenth of a percent cost a whole star.
3. Component independence and entanglement are calibrated from the 13 systems whose top-level
   components depend on each other.
4. The result is the model `spokeshave-2026.1`, marked calibrated, and the default. The uncalibrated
   `spokeshave-2026` stays available for comparison with earlier ratings.
5. The architecture scales stay derived until a component-level benchmark exists.

## Consequences

- Ratings change for every repository that does not pin `model.name`. Systems near the 4-star
  limit keep their rating; the other bands follow real systems. Module coupling is the largest
  change: its 3- and 2-star points move from 14.6% and 21.8% of code in moderate-or-worse modules
  to 40.4% and 75.7%, probably because Spokeshave's fan-in, counted per referencing statement,
  puts more code at risk than the published limits assume.
- Ratings no longer say `uncalibrated`, except under the old model.
- With 31 systems, and 13 for the component values, a single system can move a point; the
  benchmark should grow, and every recalibration is an ADR.
- A model with `model.thresholds` overrides is not calibrated any more.

## Alternatives considered

- **Keep the derived points**: simple, but not grounded in any system.
- **Calibrate the 4-star limits too**: the published limits are what users compare with; moving
  them would break that anchor (ADR 0006).
- **Clamp the points at the 4-star limit**: collapses bands and makes a tenth of a percent cost a
  whole star.
- **Fall back to the derived point when a percentile is on the wrong side**: still lets a band be
  as narrow as the benchmark makes it.
