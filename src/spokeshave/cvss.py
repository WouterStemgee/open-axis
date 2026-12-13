"""CVSS base scores from vector strings: version 3.0, 3.1 and 4.0 (SPEC §9.5.2).

Version 3 follows the formula of the specification. Version 4.0 follows the macrovector algorithm
of the specification, with the scoring tables of FIRST's reference calculator
(`data/cvss4.json`, BSD-2-Clause, see NOTICE).
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from functools import cache
from importlib import resources
from itertools import product
from typing import Any

BANDS = ((9.0, "critical"), (7.0, "high"), (4.0, "medium"), (0.1, "low"))


def band(score: float) -> str:
    """The qualitative rating of a score: none, low, medium, high or critical."""
    return next((name for floor, name in BANDS if score >= floor), "none")


def score(vector: str) -> float | None:
    """The base score of a CVSS v3.x or v4.0 vector, or ``None`` when it cannot be read."""
    vector = vector.strip()
    try:
        if vector.startswith("CVSS:4.0/"):
            return _score4(_metrics(vector))
        if vector.startswith(("CVSS:3.0/", "CVSS:3.1/")):
            return _score3(_metrics(vector), legacy=vector.startswith("CVSS:3.0/"))
    except (KeyError, ValueError):
        return None
    return None


def _metrics(vector: str) -> dict[str, str]:
    metrics = {}
    for part in vector.split("/")[1:]:
        key, separator, value = part.partition(":")
        if not separator or key in metrics:
            raise ValueError(f"malformed metric {part!r}")
        metrics[key] = value
    return metrics


# -- version 3 ---------------------------------------------------------------------------------

_AV3 = {"N": 0.85, "A": 0.62, "L": 0.55, "P": 0.2}
_AC3 = {"L": 0.77, "H": 0.44}
_UI3 = {"N": 0.85, "R": 0.62}
_CIA3 = {"H": 0.56, "L": 0.22, "N": 0.0}


def _score3(metrics: dict[str, str], *, legacy: bool) -> float:
    changed = {"U": False, "C": True}[metrics["S"]]
    privileges = {"N": 0.85, "L": 0.68 if changed else 0.62, "H": 0.5 if changed else 0.27}
    iss = 1 - ((1 - _CIA3[metrics["C"]]) * (1 - _CIA3[metrics["I"]]) * (1 - _CIA3[metrics["A"]]))
    impact = 7.52 * (iss - 0.029) - 3.25 * (iss - 0.02) ** 15 if changed else 6.42 * iss
    exploitability = (
        8.22
        * _AV3[metrics["AV"]]
        * _AC3[metrics["AC"]]
        * privileges[metrics["PR"]]
        * _UI3[metrics["UI"]]
    )
    if impact <= 0:
        return 0.0
    total = min(1.08 * (impact + exploitability) if changed else impact + exploitability, 10)
    return _round_up(total, legacy=legacy)


def _round_up(value: float, *, legacy: bool) -> float:
    """CVSS 3.1's Roundup (exact for floating-point input); 3.0 rounds up to one decimal."""
    if legacy:
        return math.ceil(value * 10) / 10
    integer = round(value * 100_000)
    if integer % 10_000 == 0:
        return integer / 100_000.0
    return (math.floor(integer / 10_000) + 1) / 10.0


# -- version 4.0 -------------------------------------------------------------------------------

_LEVELS: dict[str, dict[str, float]] = {
    "AV": {"N": 0.0, "A": 0.1, "L": 0.2, "P": 0.3},
    "PR": {"N": 0.0, "L": 0.1, "H": 0.2},
    "UI": {"N": 0.0, "P": 0.1, "A": 0.2},
    "AC": {"L": 0.0, "H": 0.1},
    "AT": {"N": 0.0, "P": 0.1},
    "VC": {"H": 0.0, "L": 0.1, "N": 0.2},
    "VI": {"H": 0.0, "L": 0.1, "N": 0.2},
    "VA": {"H": 0.0, "L": 0.1, "N": 0.2},
    "SC": {"H": 0.1, "L": 0.2, "N": 0.3},
    "SI": {"S": 0.0, "H": 0.1, "L": 0.2, "N": 0.3},
    "SA": {"S": 0.0, "H": 0.1, "L": 0.2, "N": 0.3},
    "CR": {"H": 0.0, "M": 0.1, "L": 0.2},
    "IR": {"H": 0.0, "M": 0.1, "L": 0.2},
    "AR": {"H": 0.0, "M": 0.1, "L": 0.2},
}
_BASE4 = ("AV", "AC", "AT", "PR", "UI", "VC", "VI", "VA", "SC", "SI", "SA")
_DEFAULTS = {"E": "A", "CR": "H", "IR": "H", "AR": "H"}  # the worst case when not given


@cache
def _tables() -> dict[str, Any]:
    resource = resources.files("spokeshave").joinpath("data", "cvss4.json")
    tables: dict[str, Any] = json.loads(resource.read_text(encoding="utf-8"))
    return tables


def _value(metrics: dict[str, str], metric: str) -> str:
    """A metric's effective value: its modified (environmental) value when given."""
    modified = metrics.get(f"M{metric}", "X")
    if modified != "X":
        return modified
    selected = metrics.get(metric, "X")
    return _DEFAULTS.get(metric, selected) if selected == "X" else selected


def _values(metrics: dict[str, str], *names: str) -> list[str]:
    return [_value(metrics, name) for name in names]


def _macrovector(metrics: dict[str, str]) -> str:
    """The vector's level in each of the six equivalence classes (EQ1 to EQ6)."""
    return "".join(str(level(metrics)) for level in (_eq1, _eq2, _eq3, _eq4, _eq5, _eq6))


def _eq1(metrics: dict[str, str]) -> int:
    """0: network access without privileges or interaction; 1: one of these, without physical
    access; 2: otherwise."""
    av, pr, ui = _values(metrics, "AV", "PR", "UI")
    if av == pr == ui == "N":
        return 0
    return 1 if "N" in (av, pr, ui) and av != "P" else 2


def _eq2(metrics: dict[str, str]) -> int:
    return 0 if _values(metrics, "AC", "AT") == ["L", "N"] else 1


def _eq3(metrics: dict[str, str]) -> int:
    vc, vi, va = _values(metrics, "VC", "VI", "VA")
    if vc == vi == "H":
        return 0
    return 1 if "H" in (vc, vi, va) else 2


def _eq4(metrics: dict[str, str]) -> int:
    """0: a safety impact (MSI:S or MSA:S); 1: a high subsequent impact; 2: otherwise."""
    if "S" in (metrics.get("MSI"), metrics.get("MSA")):
        return 0
    return 1 if "H" in _values(metrics, "SC", "SI", "SA") else 2


def _eq5(metrics: dict[str, str]) -> int:
    return {"A": 0, "P": 1, "U": 2}[_value(metrics, "E")]


def _eq6(metrics: dict[str, str]) -> int:
    """0 when a high security requirement meets a high impact on the same property."""
    pairs = (("CR", "VC"), ("IR", "VI"), ("AR", "VA"))
    return 0 if any(_values(metrics, *pair) == ["H", "H"] for pair in pairs) else 1


_STEP = 0.1  # a score's resolution, which the severity distances are expressed in
_EQUIVALENCES = ("eq1", "eq2", "eq3eq6", "eq4", "eq5")


def _score4(metrics: dict[str, str]) -> float:
    missing = [metric for metric in _BASE4 if metric not in metrics]
    if missing:
        raise ValueError(f"missing base metrics {missing}")
    if _values(metrics, "VC", "VI", "VA", "SC", "SI", "SA") == ["N"] * 6:
        return 0.0
    # Halves round up; the epsilon keeps a value such as 5.65 from landing just below its half.
    return math.floor(_unrounded(metrics) * 10 + 0.5 + 1e-9) / 10


def _unrounded(metrics: dict[str, str]) -> float:
    """The macrovector's score, lowered by how far the vector is from its most severe vectors."""
    tables = _tables()
    macro = _macrovector(metrics)
    eq = [int(digit) for digit in macro]
    lookup: dict[str, float] = tables["lookup"]
    value = lookup[macro]
    distances = _severity_distances(metrics, macro, tables["max_composed"])
    proportions = _proportions(_current(distances), _maxima(eq, tables["max_severity"]))
    normalized = [
        (value - lower) * proportions[name]
        for name, lower in _next_lower(eq, lookup).items()
        if lower is not None
    ]
    mean = sum(normalized) / len(normalized) if normalized else 0.0
    return min(max(value - mean, 0.0), 10.0)


def _next_lower(eq: list[int], lookup: dict[str, float]) -> dict[str, float | None]:
    """The score of the next lower macrovector along each equivalence class."""

    def lower(*steps: int) -> float | None:
        key = "".join(str(level + step) for level, step in zip(eq, steps, strict=True))
        return lookup.get(key)

    return {
        "eq1": lower(1, 0, 0, 0, 0, 0),
        "eq2": lower(0, 1, 0, 0, 0, 0),
        "eq3eq6": _eq3eq6_lower(eq, lower),
        "eq4": lower(0, 0, 0, 1, 0, 0),
        "eq5": lower(0, 0, 0, 0, 1, 0),
    }


def _current(distances: dict[str, float]) -> dict[str, float]:
    """The severity distance of the vector within each equivalence class's macrovector."""
    return {
        "eq1": distances["AV"] + distances["PR"] + distances["UI"],
        "eq2": distances["AC"] + distances["AT"],
        "eq3eq6": sum(distances[name] for name in ("VC", "VI", "VA", "CR", "IR", "AR")),
        "eq4": distances["SC"] + distances["SI"] + distances["SA"],
        "eq5": 0.0,
    }


def _maxima(eq: list[int], severity: dict[str, Any]) -> dict[str, float]:  # Any: table JSON
    """The largest severity distance within each equivalence class's macrovector."""
    return {
        "eq1": severity["eq1"][str(eq[0])] * _STEP,
        "eq2": severity["eq2"][str(eq[1])] * _STEP,
        "eq3eq6": severity["eq3eq6"][str(eq[2])][str(eq[5])] * _STEP,
        "eq4": severity["eq4"][str(eq[3])] * _STEP,
    }


def _proportions(current: dict[str, float], maxima: dict[str, float]) -> dict[str, float]:
    """How far into its macrovector the vector is, per class (eq5 has no distance)."""
    return {name: 0.0 if name == "eq5" else current[name] / maxima[name] for name in _EQUIVALENCES}


# The step to the next lower macrovector along EQ3 and EQ6 together, by their levels; (0, 0) has
# two, and the levels not listed step down both.
_EQ3EQ6_STEPS = {(1, 0): (0, 0, 0, 0, 0, 1), (0, 1): (0, 0, 1, 0, 0, 0), (1, 1): (0, 0, 1, 0, 0, 0)}


def _eq3eq6_lower(eq: list[int], lower: Callable[..., float | None]) -> float | None:
    eq3, eq6 = eq[2], eq[5]
    if (eq3, eq6) == (0, 0):
        left, right = lower(0, 0, 0, 0, 0, 1), lower(0, 0, 1, 0, 0, 0)
        # The reference keeps the right one unless the left is strictly greater.
        return left if left is not None and right is not None and left > right else right
    return lower(*_EQ3EQ6_STEPS.get((eq3, eq6), (0, 0, 1, 0, 0, 1)))


def _severity_distances(
    metrics: dict[str, str], macro: str, max_composed: dict[str, Any]
) -> dict[str, float]:
    """Distances of the vector's metrics from the first highest-severity vector of its
    macrovector that it does not exceed (or the last one, as the reference does)."""
    distances: dict[str, float] = {}
    for candidate in _candidates(macro, max_composed):
        distances = _distances(metrics, candidate)
        if all(distance >= 0 for distance in distances.values()):
            break
    return distances


def _candidates(macro: str, max_composed: dict[str, Any]) -> list[str]:  # Any: table JSON
    """The highest-severity vectors of a macrovector, composed from those of each class."""
    composed = [
        max_composed["eq1"][macro[0]],
        max_composed["eq2"][macro[1]],
        max_composed["eq3"][macro[2]][macro[5]],
        max_composed["eq4"][macro[3]],
        max_composed["eq5"][macro[4]],
    ]
    return ["".join(parts) for parts in product(*composed)]


def _distances(metrics: dict[str, str], candidate: str) -> dict[str, float]:
    """How far below a highest-severity vector each metric of the vector is."""
    maximum = dict(part.split(":") for part in candidate.strip("/").split("/"))
    return {
        metric: levels[_value(metrics, metric)] - levels[maximum[metric]]
        for metric, levels in _LEVELS.items()
    }
