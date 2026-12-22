"""The shipped models must match the tables in SPEC §9.1.8."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

import pytest

from open_axis.core.model import ModelError, load_model
from open_axis.core.rating import rate

# Columns for 5 / 4 / 3 / 2 stars, per cumulative category, of the uncalibrated open-axis-2026:
# the derivation rule of SPEC §9.1.8 applied to the published 4-star limits.
UNCALIBRATED = "open-axis-2026"
SPEC_TABLES = {
    "unit_size": [(24.0, 48.0, 72.0, 100), (12.1, 24.2, 36.3, 54.5), (4.6, 9.1, 13.7, 20.5)],
    "unit_complexity": [(10.4, 20.7, 31.1, 46.6), (3.8, 7.5, 11.3, 16.9), (0.6, 1.1, 1.7, 2.5)],
    "unit_interfacing": [(7.7, 15.4, 23.1, 34.7), (1.7, 3.4, 5.1, 7.7), (0.5, 0.9, 1.4, 2.0)],
    "module_coupling": [(4.9, 9.7, 14.6, 21.8), (2.7, 5.3, 8.0, 11.9), (0.9, 1.8, 2.7, 4.1)],
}
SPEC_SYSTEM = {
    "duplication": (2.9, 5.8, 8.7, 13.1),
    "component_entanglement": (2.5, 5.0, 7.5, 11.3),
}


def _shown(value: float) -> float:
    capped = min(value, 100.0)
    return float(Decimal(str(round(capped, 6))).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


@pytest.mark.parametrize("prop", sorted(SPEC_TABLES))
def test_profile_tables_match_the_spec(prop: str) -> None:
    model = load_model(UNCALIBRATED)
    for scale, expected in zip(model.profile_scales[prop], SPEC_TABLES[prop], strict=True):
        shown = tuple(_shown(value) for value in (scale.five, scale.four, scale.three, scale.two))
        assert shown == pytest.approx(expected)


@pytest.mark.parametrize("prop", sorted(SPEC_SYSTEM))
def test_system_tables_match_the_spec(prop: str) -> None:
    scale = load_model(UNCALIBRATED).system_scales[prop]
    shown = tuple(_shown(value) for value in (scale.five, scale.four, scale.three, scale.two))
    assert shown == pytest.approx(SPEC_SYSTEM[prop])


def test_component_independence_uses_the_exposed_share() -> None:
    scale = load_model(UNCALIBRATED).system_scales["component_exposure"]
    hidden = tuple(
        _shown(100 - value) for value in (scale.five, scale.four, scale.three, scale.two)
    )
    assert hidden == pytest.approx((97.3, 94.5, 91.8, 87.6))


def test_risk_categories_match_the_spec() -> None:
    edges = load_model().risk_edges
    assert edges == {
        "unit_size": (15, 30, 60),
        "unit_complexity": (5, 10, 25),
        "unit_interfacing": (2, 4, 6),
        "module_coupling": (10, 20, 50),
    }


def test_model_is_labelled_uncalibrated() -> None:
    assert load_model(UNCALIBRATED).label == "open-axis-2026 (uncalibrated)"


# SPEC §9.1.8: the models calibrated from the open benchmark. Every percentile lies halfway between
# two systems' values in benchmark/results/<model>/: the 2nd and 3rd lowest for 5 stars, the 20th
# and 21st for 3 and the 29th and 30th for 2, unless a band would get too narrow (§9.6.5).
CALIBRATED_TABLES = {
    "open-axis-2026.1": {
        "unit_size": [(22.7, 48.0, 60.0, 75.0), (7.2, 24.2, 30.3, 43.3), (2.3, 9.1, 11.7, 31.0)],
        "unit_complexity": [
            (11.4, 20.7, 31.7, 50.7),
            (1.9, 7.5, 17.7, 31.1),
            (0.3, 1.1, 7.1, 16.1),
        ],
        "unit_interfacing": [
            (7.7, 15.4, 22.9, 36.1),
            (0.9, 3.4, 4.8, 16.9),
            (0.2, 0.9, 1.1, 11.1),
        ],
        "module_coupling": [
            (2.4, 9.7, 40.4, 75.7),
            (1.3, 5.3, 31.5, 60.3),
            (0.5, 1.8, 20.2, 36.3),
        ],
    },
    "open-axis-2026.2": {
        "unit_size": [(16.9, 48.0, 60.0, 75.0), (6.1, 24.2, 30.3, 43.3), (2.3, 9.1, 11.4, 29.6)],
        "unit_complexity": [
            (11.2, 20.7, 34.4, 49.6),
            (1.9, 7.5, 18.6, 28.2),
            (0.3, 1.1, 6.9, 15.2),
        ],
        "unit_interfacing": [
            (7.8, 15.4, 21.8, 37.2),
            (0.9, 3.4, 4.8, 17.7),
            (0.2, 0.9, 1.1, 11.6),
        ],
        "module_coupling": [
            (2.4, 9.7, 37.2, 70.7),
            (1.3, 5.3, 23.3, 54.5),
            (0.5, 1.8, 10.1, 30.7),
        ],
    },
}
CALIBRATED_SYSTEM = {  # the same in both models, to one decimal
    "duplication": (1.5, 5.8, 7.3, 18.0),
    "component_entanglement": (1.3, 5.0, 6.3, 27.5),
}


@pytest.mark.parametrize("name", sorted(CALIBRATED_TABLES))
@pytest.mark.parametrize("prop", sorted(SPEC_TABLES))
def test_calibrated_profile_tables_match_the_spec(name: str, prop: str) -> None:
    for scale, expected in zip(
        load_model(name).profile_scales[prop], CALIBRATED_TABLES[name][prop], strict=True
    ):
        shown = tuple(_shown(value) for value in (scale.five, scale.four, scale.three, scale.two))
        assert shown == pytest.approx(expected)


@pytest.mark.parametrize("name", sorted(CALIBRATED_TABLES))
def test_calibrated_system_tables_match_the_spec(name: str) -> None:
    model = load_model(name)
    for prop, expected in CALIBRATED_SYSTEM.items():
        scale = model.system_scales[prop]
        shown = tuple(_shown(value) for value in (scale.five, scale.four, scale.three, scale.two))
        assert shown == pytest.approx(expected)
    scale = model.system_scales["component_exposure"]
    hidden = tuple(_shown(100 - v) for v in (scale.five, scale.four, scale.three, scale.two))
    assert hidden == pytest.approx((98.6, 94.5, 71.9, 40.9))


def test_module_coupling_is_rated_stricter_by_the_newer_model() -> None:
    # 15% of the code in very-high-risk modules. 2026.1: between 1.8 (3.5) and 20.18 (2.5), so
    # 3.5 - 13.2 / 18.38. 2026.2: between 10.05 (2.5) and 30.65 (1.5), so 2.5 - 4.95 / 20.6.
    very_high = [
        load_model(name).profile_scales["module_coupling"][2] for name in sorted(CALIBRATED_TABLES)
    ]
    assert [rate(15.0, scale) for scale in very_high] == pytest.approx([2.7818, 2.2597], abs=1e-4)


def test_overrides_rename_the_model() -> None:
    model = load_model(overrides={"risk_categories": {"unit_size": [10, 20, 40]}})
    assert model.name == "custom"
    assert model.label == "custom (uncalibrated)"
    # Other risk categories invalidate every calibrated profile point.
    assert (
        model.profile_scales
        == load_model(UNCALIBRATED, {"risk_categories": {"unit_size": [10, 20, 40]}}).profile_scales
    )
    assert model.risk_edges["unit_size"] == (10, 20, 40)


def test_unknown_model_and_override_keys_fail() -> None:
    with pytest.raises(ModelError):
        load_model("open-axis-1999")
    with pytest.raises(ModelError):
        load_model(overrides={"nonsense": 1})
