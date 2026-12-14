"""Calibrating a quality model from the open benchmark (SPEC §9.6.5, ADR 0006).

Each benchmark system is measured once: the cumulative risk profiles of the profile properties
(LOC in moderate-or-worse, high-or-worse and very-high risk) and the system-level values. For every
column, the rating points are read at the 5th, 65th and 95th percentiles of the systems, the
points a 5/30/30/30/5 distribution of stars would use, for 5, 3 and 2 stars. The 4-star maximum
stays the published limit (ADR 0006, decision 2), and every band keeps a width of its own
(`points`). Because the 4-star limit is not a percentile of the benchmark, the benchmark's own
systems are not spread 5/30/30/30/5 over the stars.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from spokeshave.core.rating import PERCENT

if TYPE_CHECKING:
    from spokeshave.maintainability.analysis import Snapshot

PROFILE_PROPERTIES = ("unit_size", "unit_complexity", "unit_interfacing", "module_coupling")
SYSTEM_PROPERTIES = ("duplication", "component_exposure", "component_entanglement")
FIVE, THREE, TWO = 0.05, 0.65, 0.95  # the shares of systems at or better than each point
BAND = 0.25  # the smallest width of a band, relative to the point it starts from
DECIMALS = 4


def measurement(snapshot: Snapshot) -> dict[str, Any]:  # Any: JSON values
    """What calibration needs of one system: its volume, cumulative profiles and values."""
    ratings = snapshot.ratings()
    volume = snapshot.volume()
    profiles = {
        prop: _cumulative(result.profile)
        for prop in PROFILE_PROPERTIES
        if (result := ratings.properties.get(prop)) is not None and result.profile is not None
    }
    values = {
        "duplication": _value(ratings.properties.get("duplication")),
        "component_exposure": _exposure(_value(ratings.properties.get("component_independence"))),
        "component_entanglement": _value(ratings.properties.get("component_entanglement")),
    }
    return {
        "production_loc": volume.loc,
        "loc_by_language": dict(sorted(volume.loc_by_language.items())),
        "profiles": profiles,
        "system": {key: value for key, value in values.items() if value is not None},
    }


def _cumulative(profile: Mapping[str, float]) -> list[float]:
    very_high = profile["very_high"]
    high = profile["high"] + very_high
    return [round(value, DECIMALS) for value in (profile["moderate"] + high, high, very_high)]


def _value(result: Any) -> float | None:  # Any: a PropertyResult or None
    value = getattr(result, "value", None)
    return None if value is None else round(float(value), DECIMALS)


def _exposure(independence: float | None) -> float | None:
    return None if independence is None else round(PERCENT - independence, DECIMALS)


def quantile(values: Sequence[float], share: float) -> float:
    """The value below which `share` of the values lie, interpolating linearly between ranks
    (the usual sample quantile: rank `share * (n - 1)` of the sorted values)."""
    ordered = sorted(values)
    position = share * (len(ordered) - 1)
    low, high = math.floor(position), math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def points(values: Sequence[float], four: float) -> list[float]:
    """The 5-, 4-, 3- and 2-star maxima of one column around the published 4-star limit. Each
    percentile is kept within bounds that give every band a width of its own, so that a small
    difference in a value never costs a whole star: the 5-star point lies between a quarter and
    three quarters of the 4-star limit, the 3-star point is at least 1.25 times the 4-star limit
    and the 2-star point at least 1.25 times the 3-star point. Percentages stop at 100%."""
    five = min(max(quantile(values, FIVE), four * BAND), four * (1 - BAND))
    three = max(quantile(values, THREE), four * (1 + BAND))
    two = max(quantile(values, TWO), three * (1 + BAND))
    return [round(min(value, PERCENT), 2) for value in (five, four, three, two)]


def calibrate(
    results: Sequence[Mapping[str, Any]], limits: Mapping[str, Any]
) -> dict[str, dict[str, Any]]:  # Any: TOML values
    """The rating points of every profile column and system value from benchmark results;
    `limits` is the model's `four_star` table. Columns no system measures keep no points."""
    profiles = {}
    for prop in PROFILE_PROPERTIES:
        measured = [result["profiles"][prop] for result in results if prop in result["profiles"]]
        if measured:
            profiles[prop] = [
                points([row[column] for row in measured], float(four))
                for column, four in enumerate(limits["profiles"][prop])
            ]
    system = {}
    for prop in SYSTEM_PROPERTIES:
        measured = [result["system"][prop] for result in results if _counts(result, prop)]
        if measured:
            system[prop] = points(measured, float(limits["system"][prop]))
    return {"profiles": profiles, "system": system}


def _counts(result: Mapping[str, Any], prop: str) -> bool:
    """Whether a system's value calibrates a property. Component values count only for systems
    whose top-level components communicate (entanglement is measured): with one component, or
    none that depend on each other, independence is trivially complete."""
    system = result["system"]
    if prop.startswith("component_"):
        return prop in system and "component_entanglement" in system
    return prop in system
