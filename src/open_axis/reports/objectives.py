"""Objective statuses (SPEC §9.6.2): `met`, `not met` or `unknown` at a revision, and between two
revisions `improved`, `unchanged` or `worsened`."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, TypeGuard

from open_axis.assessment.system import SystemResult
from open_axis.core.config import Config
from open_axis.core.findings import SEVERITIES
from open_axis.core.rating import display
from open_axis.maintainability.maintainability import MaintainabilityRatings
from open_axis.open_source.open_source import OpenSourceResult
from open_axis.security.findings_models import ModelFindings
from open_axis.security.security import OPEN_STATUSES, above

PROPERTIES = (
    "duplication",
    "unit_size",
    "unit_complexity",
    "unit_interfacing",
    "module_coupling",
    "component_independence",
    "component_entanglement",
)
STATUSES = ("met", "not met", "unknown")


def evaluate(config: Config, result: SystemResult) -> dict[str, dict[str, Any]]:
    """Every objective with a target: its target, the measured value and its status."""
    targets: dict[str, Any] = config.values["objectives"]  # Any: target values from TOML
    found = {
        name: _rating(float(targets[name]), value)
        for name, value in _measured(targets, result).items()
        if targets.get(name) is not None
    }
    found |= _severities(targets, result)
    found |= _open_source(config, result)
    return found


def _measured(targets: dict[str, Any], result: SystemResult) -> dict[str, float | None]:
    """The rated values that objectives can name; architecture only when it has a target, since
    it reads the git history."""
    ratings = result.ratings
    measured: dict[str, float | None] = {
        "maintainability": ratings.overall,
        "test_code_ratio": result.test_code_ratio,
        **{name: _property(ratings, name) for name in PROPERTIES},
    }
    if targets.get("architecture") is not None:
        measured["architecture"] = result.architecture.system if result.architecture else None
    return measured


def _property(ratings: MaintainabilityRatings, name: str) -> float | None:
    return ratings.properties[name].rating if name in ratings.properties else None


def _severities(targets: dict[str, Any], result: SystemResult) -> dict[str, dict[str, Any]]:
    """The worst open security and reliability findings against their objectives."""
    found: dict[str, dict[str, Any]] = {}
    for model in ("security", "reliability"):
        target = targets.get(f"{model}_max_severity")
        if target is not None and model in result.models:
            found[f"{model}_max_severity"] = _worst_open(result.models[model], target)
    return found


def _worst_open(model: ModelFindings, target: Any) -> dict[str, Any]:  # Any: a TOML value
    severities = (finding.severity for finding in model.findings if finding.status in OPEN_STATUSES)
    worst = max(severities, key=SEVERITIES.index, default="none")
    status = "not met" if worst != "none" and above(worst, str(target)) else "met"
    return {"target": target, "value": worst, "status": status}


# The open-source objectives and the risk dimension each limits (SPEC §9.6.2).
OPEN_SOURCE_OBJECTIVES = {
    "open_source_max_severity": "vulnerability",
    "open_source_max_license_risk": "license",
    "open_source_max_freshness_risk": "freshness",
}
_RISKS = ("none", "low", "medium", "high", "critical")


def _open_source(config: Config, result: SystemResult) -> dict[str, dict[str, Any]]:
    """The worst counted risk of a dimension against its objective; `unknown` when nothing
    in that dimension was measured (vulnerabilities: when OSV did not answer for every package)."""
    targets: dict[str, Any] = config.values["objectives"]  # Any: target values from TOML
    return {
        key: _Dimension(result.open_source, dimension).status(targets[key])
        for key, dimension in OPEN_SOURCE_OBJECTIVES.items()
        if targets.get(key) is not None
    }


@dataclass(frozen=True)
class _Dimension:
    """One risk dimension of the open-source health of a system."""

    health: OpenSourceResult | None
    name: str

    def status(self, target: Any) -> dict[str, Any]:  # Any: a TOML value
        measured = self._measured()
        if self._unknown(measured):
            return {"target": target, "value": None, "status": "unknown"}
        worst = max(measured, key=_RISKS.index, default="none")
        status = "not met" if _beyond(worst, str(target)) else "met"
        return {"target": target, "value": worst, "status": status}

    def _measured(self) -> list[str]:
        if self.health is None:
            return []
        risks = (item.counted(self.name) for item in self.health.assessments)
        return [risk for risk in risks if risk is not None]

    def _unknown(self, measured: list[str]) -> bool:
        if self.health is None:
            return True
        if self.name == "vulnerability":
            return not self.health.vulnerabilities_measured
        return not measured


def _beyond(risk: str, target: str) -> bool:
    """A risk above an objective; a severity target `information` allows no risk."""
    ceiling = 0 if target == "information" else _RISKS.index(target) if target in _RISKS else 0
    return _RISKS.index(risk) > ceiling


def _rating(target: float, value: float | None) -> dict[str, Any]:
    if value is None:
        return {"target": target, "value": None, "status": "unknown"}
    return {"target": target, "value": value, "status": "met" if value >= target else "not met"}


def trend(before: dict[str, Any] | None, after: dict[str, Any] | None) -> str:
    """How an objective moved between two snapshots: improved, unchanged or worsened."""
    if before is None or after is None:
        return "unchanged" if before == after else "unknown"
    return _status_trend(before, after)


def _status_trend(before: dict[str, Any], after: dict[str, Any]) -> str:
    if "unknown" in (before["status"], after["status"]):
        return "unchanged" if before == after else "unknown"
    if before["status"] != after["status"]:
        return "improved" if after["status"] == "met" else "worsened"
    return _value_trend(before["value"], after["value"])


def _value_trend(left: object, right: object) -> str:
    """A rating moves up as shown (one decimal); a worst severity moves up when it gets milder."""
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return _moved(float(display(left)), float(display(right)))
    if _is_level(left) and _is_level(right):
        return _moved(-_ORDER.index(left), -_ORDER.index(right))
    return "unchanged"


def _is_level(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and value in _ORDER


def _moved(before: float, after: float) -> str:
    return "improved" if after > before else "worsened" if after < before else "unchanged"


_ORDER = ("none", *SEVERITIES)
