"""Open-source health ratings from the risks of the dependencies (SPEC §9.5.3)."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from open_axis.core.rating import PERCENT, Scale, display, geometric_mean, rate, star_text
from open_axis.open_source.open_source_data import Releases
from open_axis.open_source.risk.assess import Assessment
from open_axis.open_source.risk.levels import DIMENSIONS, RISKS

MANAGEMENT_SCALE = Scale(3.0, 6.0, 9.0, 13.5)
# Percentages of dependencies beyond each age, rated separately (SPEC §9.5.3).
AGE_SCALES: dict[str, tuple[tuple[float, Scale], ...]] = {
    "freshness": (
        (1.0, Scale(17.1, 34.2, 51.3, 77.0)),
        (2.0, Scale(9.6, 19.1, 28.7, 43.0)),
        (3.5, Scale(5.6, 11.1, 16.7, 25.0)),
        (5.0, Scale(0.0, 0.0, 2.0, 5.0)),
    ),
    "activity": (
        (1.0, Scale(10.7, 21.4, 32.1, 48.2)),
        (2.0, Scale(6.5, 13.0, 19.5, 29.3)),
        (4.0, Scale(4.8, 9.6, 14.4, 21.6)),
        (5.5, Scale(0.0, 0.0, 2.0, 5.0)),
    ),
}


def _years(history: Releases, dimension: str) -> float | None:
    if dimension == "freshness":
        return history.freshness_years
    if history.activity == "critical" and history.activity_years is None:
        return math.inf  # deprecated without release dates: beyond every age bracket
    return history.activity_years


_STEPS = (5.5, 4.5, 3.5, 2.5, 1.5)


def license_rating(risks: Sequence[str]) -> float:
    """The step table of SPEC §9.5.3 for license."""
    counts = {level: risks.count(level) for level in RISKS}
    conditions = (
        all(level == "none" for level in risks),
        counts["low"] <= 1 and not _above(risks, "low"),
        counts["low"] <= 3 and not _above(risks, "low"),  # noqa: PLR2004
        not _above(risks, "medium") and counts["medium"] <= 3,  # noqa: PLR2004
        counts["critical"] == 0,
    )
    return next((point for point, holds in zip(_STEPS, conditions, strict=True) if holds), 0.5)


def vulnerability_rating(risks: Sequence[str]) -> float:
    """The step table of SPEC §9.5.3 for vulnerability."""
    conditions = (
        all(level == "none" for level in risks),
        not _above(risks, "low"),
        not _above(risks, "medium"),
        not _above(risks, "high"),
        risks.count("critical") <= 1,
    )
    return next((point for point, holds in zip(_STEPS, conditions, strict=True) if holds), 0.5)


def _above(risks: Sequence[str], level: str) -> bool:
    return any(RISKS.index(risk) > RISKS.index(level) for risk in risks)


UNRATED = ("stability",)  # measured and reported, but not rated (SPEC §9.5.3)


@dataclass(frozen=True)
class Ratings:
    """Open-source health ratings per dimension (``None``: not measured) and overall."""

    dimensions: dict[str, float | None] = field(default_factory=dict)
    overall: float | None = None

    @property
    def not_measured(self) -> list[str]:
        """Rated dimensions without a rating: the overall rating leaves them out."""
        return [
            dimension
            for dimension, value in self.dimensions.items()
            if value is None and dimension not in UNRATED
        ]

    @property
    def partial(self) -> bool:
        """Whether the overall rating stands on only some of the rated dimensions."""
        return self.overall is not None and bool(self.not_measured)

    def text(self) -> str:
        """The overall rating for humans: without stars when it is partial."""
        if self.partial and self.overall is not None:
            return f"{display(self.overall)} (partial: {', '.join(self.not_measured)} not measured)"
        return star_text(self.overall)

    def to_dict(self) -> dict[str, object]:
        return {
            "rating": self.overall,
            "partial": self.partial,
            "not_measured": self.not_measured,
            "dimensions": self.dimensions,
        }


def risk_counts(assessments: Iterable[Assessment]) -> dict[str, dict[str, int]]:
    """Dependencies per dimension and risk above `none`, counting only risks that count."""
    counts: dict[str, dict[str, int]] = {dimension: {} for dimension in DIMENSIONS}
    for item in assessments:
        for dimension in DIMENSIONS:
            risk = item.counted(dimension)
            if risk not in (None, "none"):
                counts[dimension][risk] = counts[dimension].get(risk, 0) + 1
    return {
        dimension: {level: found[level] for level in RISKS if level in found}
        for dimension, found in counts.items()
    }


def ratings(assessments: Sequence[Assessment]) -> Ratings:
    """Rated dimensions (SPEC §9.5.3); the overall rating is the minimum of the vulnerability
    rating and the geometric mean of the others."""
    measured = {
        dimension: [
            str(counted) for item in assessments if (counted := item.counted(dimension)) is not None
        ]
        for dimension in DIMENSIONS
    }
    dimensions: dict[str, float | None] = dict.fromkeys(DIMENSIONS)
    dimensions["license"] = license_rating(measured["license"]) if measured["license"] else None
    dimensions["vulnerability"] = (
        vulnerability_rating(measured["vulnerability"]) if measured["vulnerability"] else None
    )
    for dimension in AGE_SCALES:
        dimensions[dimension] = _age_rating(assessments, dimension)
    dimensions["management"] = _management_rating(measured["management"])
    return Ratings(dimensions, _overall(dimensions))


def _age_rating(assessments: Sequence[Assessment], dimension: str) -> float | None:
    """Freshness or activity: the worst rating over the dimension's age floors."""
    ages = [
        years
        for item in assessments
        if item.counted(dimension) is not None
        and item.releases is not None
        and (years := _years(item.releases, dimension)) is not None
    ]
    if not ages:
        return None
    return min(
        rate(PERCENT * sum(1 for age in ages if age > floor) / len(ages), scale)
        for floor, scale in AGE_SCALES[dimension]
    )


def _management_rating(risks: list[str]) -> float | None:
    if not risks:
        return None
    return rate(PERCENT * risks.count("high") / len(risks), MANAGEMENT_SCALE)


def _overall(dimensions: dict[str, float | None]) -> float | None:
    """The minimum of the vulnerability rating and the geometric mean of the dimensions other
    than vulnerability and stability."""
    others = [
        value
        for dimension, value in dimensions.items()
        if value is not None and dimension not in ("vulnerability", "stability")
    ]
    parts = [
        value
        for value in (dimensions["vulnerability"], geometric_mean(others))
        if value is not None
    ]
    return min(parts) if parts else None
