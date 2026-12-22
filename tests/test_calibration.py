"""Calibrating the model from the open benchmark (SPEC §9.6.5, ADR 0006)."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any

import pytest

from open_axis.core.config import DEFAULTS
from open_axis.core.model import DEFAULT_MODEL, load_model
from open_axis.core.rating import Scale
from open_axis.maintainability.analysis import analyse_sources
from open_axis.maintainability.calibration import calibrate, measurement, points, quantile
from open_axis.sources.scope import ScopeRules

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "benchmark" / "results"
MODELS = ROOT / "src" / "open_axis" / "data" / "models"
CALIBRATED = ("open-axis-2026.1", "open-axis-2026.2")


def _model_file(name: str) -> dict[str, Any]:  # Any: TOML values
    return tomllib.loads((MODELS / f"{name}.toml").read_text(encoding="utf-8"))


def test_quantiles_interpolate_between_ranks() -> None:
    values = [5.0, 1.0, 4.0, 2.0, 3.0]
    assert quantile(values, 0.05) == pytest.approx(1.2)
    assert quantile(values, 0.65) == pytest.approx(3.6)
    assert quantile(values, 0.95) == pytest.approx(4.8)
    assert quantile([7.0], 0.95) == 7.0


def test_every_band_keeps_a_width_of_its_own() -> None:
    spread = [float(value) for value in range(101)]  # 0..100: q05 = 5, q65 = 65, q95 = 95
    assert points(spread, 20.0) == [5.0, 20.0, 65.0, 95.0]
    assert points(spread, 48.0) == [12.0, 48.0, 65.0, 95.0]
    # 5 stars between a quarter and three quarters of the limit; 3 stars at least 1.25 times it;
    # 2 stars at least 1.25 times the 3-star point; never above 100%.
    assert points([0.0] * 20, 2.0) == [0.5, 2.0, 2.5, 3.12]
    assert points(spread, 4.0) == [3.0, 4.0, 65.0, 95.0]
    assert points(spread, 60.0) == [15.0, 60.0, 75.0, 95.0]
    assert points(spread, 90.0) == [22.5, 90.0, 100.0, 100.0]


@pytest.mark.parametrize("name", CALIBRATED)
def test_no_tenth_of_a_percent_costs_a_whole_star(name: str) -> None:
    model = load_model(name)
    for scales in model.profile_scales.values():
        for scale in scales:
            assert scale.five >= round(scale.four / 4, 2) - 0.01  # stored to two decimals
            assert scale.three >= min(scale.four * 1.25, 100) - 0.01
            assert scale.two >= min(scale.three * 1.25, 100) - 0.01


def test_calibrate_reads_every_column_and_value() -> None:
    results = [
        {
            "profiles": {"unit_size": [float(index), index / 2, index / 4]},
            "system": {"duplication": float(index)},
        }
        for index in range(21)
    ]
    limits = {"profiles": {"unit_size": [10.0, 5.0, 2.0]}, "system": {"duplication": 6.0}}
    scales = calibrate(results, limits)
    assert scales["profiles"] == {
        "unit_size": [[2.5, 10.0, 13.0, 19.0], [1.25, 5.0, 6.5, 9.5], [0.5, 2.0, 3.25, 4.75]]
    }
    assert scales["system"] == {"duplication": [1.5, 6.0, 13.0, 19.0]}


def test_a_measurement_holds_cumulative_profiles_and_system_values() -> None:
    long_unit = "def f(x):\n" + "".join(f"    x = x + {i}\n" for i in range(40)) + "    return x\n"
    sources = {"a/x.py": long_unit.encode(), "b/y.py": b"def g():\n    return 1\n"}
    snapshot = analyse_sources(sources, ScopeRules(), load_model())
    measured = measurement(snapshot)
    assert measured["production_loc"] == 44
    share = pytest.approx(100 * 42 / 44, abs=1e-3)  # the 42-line unit is high risk
    assert measured["profiles"]["unit_size"] == [share, share, 0.0]
    assert set(measured["system"]) <= {
        "duplication",
        "component_exposure",
        "component_entanglement",
    }
    json.dumps(measured)  # results are JSON


def test_the_newest_calibrated_model_is_the_default() -> None:
    assert load_model().label == DEFAULT_MODEL == CALIBRATED[-1]
    assert DEFAULTS["model"]["name"] == DEFAULT_MODEL


@pytest.mark.parametrize("name", CALIBRATED)
def test_a_calibrated_model_says_what_it_was_measured_from(name: str) -> None:
    model = load_model(name)
    assert model.calibrated
    results = _results(name)
    benchmark = _model_file(name)["benchmark"]
    assert benchmark["systems"] == len(results) == 31
    assert benchmark["production_loc"] == sum(result["production_loc"] for result in results)
    assert benchmark["open-axis"] == sorted({result["open-axis"] for result in results})
    for scales in model.profile_scales.values():
        for scale in scales:
            assert scale.five <= scale.four <= scale.three <= scale.two


def _results(name: str) -> list[dict[str, Any]]:  # Any: JSON values
    """The measurements a model was calibrated from."""
    paths = sorted((RESULTS / name).glob("*.json"))
    return [json.loads(path.read_text(encoding="utf-8")) for path in paths]


def test_the_models_were_calibrated_from_the_same_commits() -> None:
    old, new = (
        {result["repository"]: (result["commit"], result["exclude"]) for result in _results(name)}
        for name in CALIBRATED
    )
    assert old == new


def test_a_recalibration_moves_only_the_calibrated_points() -> None:
    old, new = (_model_file(name) for name in CALIBRATED)
    changed = {key for key in old | new if old.get(key) != new.get(key)}
    assert changed == {"name", "scales", "benchmark"}


def test_the_uncalibrated_model_stays_available() -> None:
    model = load_model("open-axis-2026")
    assert not model.calibrated
    assert model.label == "open-axis-2026 (uncalibrated)"


def test_an_overridden_limit_derives_its_other_points() -> None:
    model = load_model(DEFAULT_MODEL, {"four_star": {"system": {"duplication": 10.0}}})
    assert model.system_scales["duplication"] == Scale(5.0, 10.0, 15.0, 22.5)
    assert (
        model.system_scales["component_exposure"]
        == load_model().system_scales["component_exposure"]
    )


def test_maxima_out_of_order_are_a_model_error() -> None:
    from open_axis.core import model as models  # noqa: PLC0415

    data = models._read(DEFAULT_MODEL)
    data["scales"]["system"]["duplication"] = [5.0, 4.0, 3.0, 2.0]
    with pytest.raises(ValueError, match="increase"):
        models._build(data)


@pytest.mark.parametrize("name", CALIBRATED)
def test_the_committed_model_is_what_the_committed_results_give(name: str) -> None:
    limits = _model_file("open-axis-2026")["four_star"]
    assert calibrate(_results(name), limits) == _model_file(name)["scales"]


def test_component_values_come_from_communicating_systems_only() -> None:
    lone = {"profiles": {}, "system": {"component_exposure": 0.0}}
    talking = {
        "profiles": {},
        "system": {"component_exposure": 30.0, "component_entanglement": 2.0},
    }
    limits = {"profiles": {}, "system": {"component_exposure": 5.5, "component_entanglement": 5.0}}
    scales = calibrate([lone] * 10 + [talking], limits)
    assert scales["system"]["component_exposure"] == [4.12, 5.5, 30.0, 37.5]
