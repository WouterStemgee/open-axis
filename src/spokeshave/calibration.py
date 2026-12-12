"""Calibrating a quality model from the open benchmark (SPEC §9.6.5, ADR 0006).

Each benchmark system is measured once: the cumulative risk profiles of the profile properties
(LOC in moderate-or-worse, high-or-worse and very-high risk) and the system-level values. For every
column, systems are ranked from best to worst and the rating points are read from that ranking so
that the best 5% get 5 stars, the next 30% 4 stars, then 30% 3 stars, 30% 2 stars and the worst 5%
1 star: the 5-star maximum is the 5th percentile, the 3-star maximum the 65th and the 2-star
maximum the 95th. The 4-star maximum stays the published limit (ADR 0006, decision 2), and the
other points are kept on its side: the 5-star point at most, the 3- and 2-star points at least.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from spokeshave.rating import PERCENT

if TYPE_CHECKING:
    from spokeshave.analysis import Snapshot

PROFILE_PROPERTIES = ("unit_size", "unit_complexity", "unit_interfacing", "module_coupling")
SYSTEM_PROPERTIES = ("duplication", "component_exposure", "component_entanglement")
FIVE, THREE, TWO = 0.05, 0.65, 0.95  # the shares of systems at or better than each point
Factors = tuple[float, float, float]
DERIVATION: Factors = (0.5, 1.5, 2.25)  # the model's derivation factors (SPEC §9.1.8)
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


def points(values: Sequence[float], four: float, factors: Factors = DERIVATION) -> list[float]:
    """The 5-, 4-, 3- and 2-star maxima of one column around the published 4-star limit. A
    percentile on the wrong side of its neighbour (a benchmark that beats the published limit
    for 3 stars, say) would collapse a band, so that point keeps its derived value instead."""
    five, three, two = (four * factor for factor in factors)
    measured = quantile(values, FIVE), quantile(values, THREE), quantile(values, TWO)
    five = measured[0] if measured[0] < four else five
    three = measured[1] if measured[1] > four else three
    two = max(measured[2] if measured[2] > three else two, three)
    return [round(min(value, PERCENT), 2) for value in (five, four, three, two)]


def calibrate(
    results: Sequence[Mapping[str, Any]], limits: Mapping[str, Any], factors: Factors = DERIVATION
) -> dict[str, dict[str, Any]]:  # Any: TOML values
    """The rating points of every profile column and system value from benchmark results;
    `limits` is the model's `four_star` table. Columns no system measures keep no points."""
    profiles = {}
    for prop in PROFILE_PROPERTIES:
        measured = [result["profiles"][prop] for result in results if prop in result["profiles"]]
        if measured:
            profiles[prop] = [
                points([row[column] for row in measured], float(four), factors)
                for column, four in enumerate(limits["profiles"][prop])
            ]
    system = {}
    for prop in SYSTEM_PROPERTIES:
        measured = [result["system"][prop] for result in results if _counts(result, prop)]
        if measured:
            system[prop] = points(measured, float(limits["system"][prop]), factors)
    return {"profiles": profiles, "system": system}


def _counts(result: Mapping[str, Any], prop: str) -> bool:
    """Whether a system's value calibrates a property. Component values count only for systems
    whose top-level components communicate (entanglement is measured): with one component, or
    none that depend on each other, independence is trivially complete."""
    system = result["system"]
    if prop.startswith("component_"):
        return prop in system and "component_entanglement" in system
    return prop in system
