"""Calibrating the model from the open benchmark (SPEC §9.6.5, ADR 0006)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from spokeshave.core.model import DEFAULT_MODEL, load_model
from spokeshave.core.rating import Scale
from spokeshave.maintainability.analysis import analyse_sources
from spokeshave.maintainability.calibration import calibrate, measurement, points, quantile
from spokeshave.sources.scope import ScopeRules

BENCHMARK = Path(__file__).resolve().parent.parent / "benchmark"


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


def test_no_tenth_of_a_percent_costs_a_whole_star() -> None:
    model = load_model()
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


def test_the_default_model_is_calibrated_from_the_committed_benchmark() -> None:
    model = load_model()
    assert model.calibrated
    assert model.label == DEFAULT_MODEL
    results = sorted((BENCHMARK / "results").glob("*.json"))
    assert len(results) == model_systems()
    for scales in model.profile_scales.values():
        for scale in scales:
            assert scale.five <= scale.four <= scale.three <= scale.two


def model_systems() -> int:
    import tomllib  # noqa: PLC0415

    path = Path(__file__).resolve().parent.parent / "src/spokeshave/data/models"
    data = tomllib.loads((path / f"{DEFAULT_MODEL}.toml").read_text())
    return int(data["benchmark"]["systems"])


def test_the_uncalibrated_model_stays_available() -> None:
    model = load_model("spokeshave-2026")
    assert not model.calibrated
    assert model.label == "spokeshave-2026 (uncalibrated)"


def test_an_overridden_limit_derives_its_other_points() -> None:
    model = load_model(DEFAULT_MODEL, {"four_star": {"system": {"duplication": 10.0}}})
    assert model.system_scales["duplication"] == Scale(5.0, 10.0, 15.0, 22.5)
    assert (
        model.system_scales["component_exposure"]
        == load_model().system_scales["component_exposure"]
    )


def test_maxima_out_of_order_are_a_model_error() -> None:
    from spokeshave.core import model as models  # noqa: PLC0415

    data = models._read(DEFAULT_MODEL)
    data["scales"]["system"]["duplication"] = [5.0, 4.0, 3.0, 2.0]
    with pytest.raises(ValueError, match="increase"):
        models._build(data)


def test_the_committed_model_is_what_the_committed_results_give() -> None:
    import tomllib  # noqa: PLC0415

    models = Path(__file__).resolve().parent.parent / "src/spokeshave/data/models"
    base = tomllib.loads((models / "spokeshave-2026.toml").read_text())
    committed = tomllib.loads((models / f"{DEFAULT_MODEL}.toml").read_text())
    results = [
        json.loads(path.read_text()) for path in sorted((BENCHMARK / "results").glob("*.json"))
    ]
    assert calibrate(results, base["four_star"]) == committed["scales"]


def test_component_values_come_from_communicating_systems_only() -> None:
    lone = {"profiles": {}, "system": {"component_exposure": 0.0}}
    talking = {
        "profiles": {},
        "system": {"component_exposure": 30.0, "component_entanglement": 2.0},
    }
    limits = {"profiles": {}, "system": {"component_exposure": 5.5, "component_entanglement": 5.0}}
    scales = calibrate([lone] * 10 + [talking], limits)
    assert scales["system"]["component_exposure"] == [4.12, 5.5, 30.0, 37.5]
