"""The dimensions and levels of open-source risk, and their rules (SPEC §9.5.2)."""

from __future__ import annotations

from collections.abc import Iterable

from open_axis.core.config import OPEN_SOURCE_DIMENSIONS
from open_axis.core.findings import Rule, register

RISKS = ("none", "low", "medium", "high", "critical")

_RULES = {
    "vulnerability": (
        "A dependency with a known vulnerability in the version used.",
        "Upgrade to the smallest version that fixes the advisory, or exclude it with a reason "
        "if the vulnerable code is not reachable.",
    ),
    "license": (
        "A dependency whose license is restrictive, unknown or against your policy.",
        "Replace the dependency, get the license approved and record that in your policy, or "
        "exclude it with a reason.",
    ),
    "freshness": (
        "A dependency for which a newer version has been available for a long time.",
        "Upgrade it; long-outdated dependencies make later security fixes harder to take.",
    ),
    "activity": (
        "A dependency whose project has not released for a long time, or is deprecated.",
        "Look for a maintained alternative, or plan to take ownership of the code you depend on.",
    ),
    "stability": (
        "A pre-release or 0.x version of a dependency in production code.",
        "Move to a stable release when one exists, or accept the risk with a reason.",
    ),
    "management": (
        "A dependency that no package manager manages: copied into the repository, or declared "
        "without a lockfile.",
        "Declare it in a manifest and commit the lockfile, so versions are pinned and visible.",
    ),
}
for _dimension, (_definition, _guidance) in _RULES.items():
    register(
        Rule(
            f"open-source/{_dimension}",
            "open-source",
            f"Open-source {_dimension} risk",
            _definition,
            _guidance,
        )
    )
DIMENSIONS = OPEN_SOURCE_DIMENSIONS
REPORTED = frozenset({"medium", "high", "critical"})  # risks that become findings (SPEC §10.2)


def worst(levels: Iterable[str]) -> str:
    """The most severe of some risk levels; `none` without any."""
    return max(levels, key=RISKS.index, default="none")
