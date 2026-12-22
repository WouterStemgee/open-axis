"""Quality model definitions loaded from versioned data files (SPEC §9, ADR 0006)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from importlib import resources
from typing import Any

from open_axis.core.rating import (
    PERCENT,
    Scale,
    derived_scale,
    rate,
    rate_higher,
    rate_points,
    unbounded_scale,
)

DEFAULT_MODEL = "open-axis-2026.1"
UNIT_PROPERTIES = ("unit_size", "unit_complexity", "unit_interfacing")
PROFILE_PROPERTIES = (*UNIT_PROPERTIES, "module_coupling")


class ModelError(ValueError):
    """The requested model does not exist or its overrides are invalid."""


@dataclass(frozen=True)
class Model:
    """Thresholds and mappings of one quality model version."""

    name: str
    calibrated: bool
    risk_edges: dict[str, tuple[int, int, int]]
    profile_scales: dict[str, tuple[Scale, Scale, Scale]]
    system_scales: dict[str, Scale]
    sub_characteristics: dict[str, tuple[str, ...]]
    architecture_limits: dict[str, tuple[float, str]] = field(default_factory=dict)
    # Explicit (value, rating) points of properties rated with kind "points" (SPEC §9.2.4).
    architecture_points: dict[str, tuple[tuple[float, float], ...]] = field(default_factory=dict)
    architecture_sub_characteristics: dict[str, tuple[str, ...]] = field(default_factory=dict)
    derivation: tuple[float, float, float] = (0.5, 1.5, 2.25)

    @property
    def label(self) -> str:
        return self.name if self.calibrated else f"{self.name} (uncalibrated)"

    @property
    def loose_file_limit(self) -> int:
        """The most loose files a directory holds within the code-breakdown guideline."""
        return int(self.architecture_limits["code_breakdown"][0])

    def rate_architecture(self, prop: str, value: float) -> float:
        """Rate an architecture property value (SPEC §9.2.4, §9.6.1)."""
        four, kind = self.architecture_limits[prop]
        if kind == "points":
            return rate_points(value, self.architecture_points[prop])
        if kind == "higher-unbounded":
            return rate_higher(value, four)
        if kind == "lower-count":
            return rate(value, unbounded_scale(four, self.derivation))
        if kind == "higher-percent":
            return rate(PERCENT - value, derived_scale(PERCENT - four, self.derivation))
        return rate(value, derived_scale(four, self.derivation))


def load_model(name: str = DEFAULT_MODEL, overrides: dict[str, Any] | None = None) -> Model:
    """Load a model by name, applying threshold overrides from configuration. An overridden
    model is `custom` and not calibrated: a 4-star limit that is overridden has its other points
    derived from it, and other risk categories drop every calibrated profile point, since those
    were measured with the model's own categories."""
    data = _read(name)
    if overrides:
        data = _merge(data, overrides)
        data["name"] = "custom"
        data["calibrated"] = False
        _drop_overridden_scales(data, overrides)
    try:
        return _build(data)
    except (KeyError, TypeError, ValueError) as error:
        raise ModelError(f"invalid model thresholds: {error}") from error


def _read(name: str) -> dict[str, Any]:
    resource = resources.files("open_axis").joinpath("data", "models", f"{name}.toml")
    if not resource.is_file():
        raise ModelError(f"unknown model: {name}")
    return tomllib.loads(resource.read_text(encoding="utf-8"))


def _merge(base: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in overrides.items():
        if key not in base:
            raise ModelError(f"unknown model threshold key: {key}")
        merged[key] = _merge(base[key], value) if isinstance(value, dict) else value
    return merged


def _drop_overridden_scales(data: dict[str, Any], overrides: dict[str, Any]) -> None:
    if "risk_categories" in overrides:
        data.get("scales", {}).pop("profiles", None)
    four_star = overrides.get("four_star", {})
    for section in ("profiles", "system"):
        for key in four_star.get(section, {}):
            data.get("scales", {}).get(section, {}).pop(key, None)


def _build(data: dict[str, Any]) -> Model:
    derivation = data["derivation"]
    factors = (float(derivation["five"]), float(derivation["three"]), float(derivation["two"]))
    profiles, system = _maintainability_scales(data, factors)
    architecture = data["architecture"]
    return Model(
        name=str(data["name"]),
        calibrated=bool(data["calibrated"]),
        risk_edges={key: _edges(value) for key, value in data["risk_categories"].items()},
        profile_scales=profiles,
        system_scales=system,
        sub_characteristics={
            key: tuple(value) for key, value in data["sub_characteristics"].items()
        },
        architecture_limits={
            key: (float(value["limit"]), _kind(str(value["kind"])))
            for key, value in architecture["four_star"].items()
        },
        architecture_points=_architecture_points(architecture["four_star"]),
        architecture_sub_characteristics={
            key: tuple(value) for key, value in architecture["sub_characteristics"].items()
        },
        derivation=factors,
    )


def _maintainability_scales(
    data: dict[str, Any], factors: tuple[float, float, float]
) -> tuple[dict[str, tuple[Scale, Scale, Scale]], dict[str, Scale]]:
    """Every scale derived from its 4-star limit, then the calibrated ones in their place."""
    scales = data.get("scales", {})
    profiles = {
        key: _profile_scales(values, factors)
        for key, values in data["four_star"]["profiles"].items()
    }
    profiles |= {
        key: _explicit_profile(key, rows) for key, rows in scales.get("profiles", {}).items()
    }
    system = {
        key: derived_scale(float(value), factors)
        for key, value in data["four_star"]["system"].items()
    }
    system |= {key: _explicit(key, row) for key, row in scales.get("system", {}).items()}
    return profiles, system


def _architecture_points(
    limits: dict[str, Any],
) -> dict[str, tuple[tuple[float, float], ...]]:  # Any: TOML values
    return {
        key: tuple((float(x), float(rating)) for x, rating in value["points"])
        for key, value in limits.items()
        if value["kind"] == "points"
    }


_KINDS = ("lower-count", "lower-percent", "higher-percent", "higher-unbounded", "points")


def _kind(kind: str) -> str:
    if kind not in _KINDS:
        raise ValueError(f"unknown rating kind {kind!r}")
    return kind


def _explicit(key: str, row: list[float]) -> Scale:
    """A calibrated scale: the 5-, 4-, 3- and 2-star maxima, in increasing order."""
    five, four, three, two = (float(value) for value in row)
    if not five <= four <= three <= two <= PERCENT:
        raise ValueError(f"scales.{key}: the maxima must increase from 5 to 2 stars")
    return Scale(five, four, three, two)


def _explicit_profile(key: str, rows: list[list[float]]) -> tuple[Scale, Scale, Scale]:
    moderate, high, very_high = (_explicit(key, row) for row in rows)
    return (moderate, high, very_high)


def _edges(values: list[int]) -> tuple[int, int, int]:
    low, moderate, high = (int(value) for value in values)
    return (low, moderate, high)


def _profile_scales(
    values: list[float], factors: tuple[float, float, float]
) -> tuple[Scale, Scale, Scale]:
    moderate, high, very_high = (derived_scale(float(value), factors) for value in values)
    return (moderate, high, very_high)
