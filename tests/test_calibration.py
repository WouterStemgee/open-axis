"""Calibrating the model from the open benchmark (SPEC §9.6.5, ADR 0006)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from spokeshave.analysis import analyse_sources
from spokeshave.calibration import calibrate, measurement, points, quantile
from spokeshave.model import DEFAULT_MODEL, load_model
from spokeshave.rating import Scale
from spokeshave.scope import ScopeRules

BENCHMARK = Path(__file__).resolve().parent.parent / "benchmark"


def test_quantiles_interpolate_between_ranks() -> None:
    values = [5.0, 1.0, 4.0, 2.0, 3.0]
    assert quantile(values, 0.05) == pytest.approx(1.2)
    assert quantile(values, 0.65) == pytest.approx(3.6)
    assert quantile(values, 0.95) == pytest.approx(4.8)
    assert quantile([7.0], 0.95) == 7.0


def test_points_stay_on_their_side_of_the_published_limit() -> None:
    spread = [float(value) for value in range(101)]  # 0..100: q05 = 5, q65 = 65, q95 = 95
    assert points(spread, 48.0) == [5.0, 48.0, 65.0, 95.0]
    # A percentile on the wrong side of the limit keeps the derived point (x0.5, x1.5, x2.25).
    assert points(spread, 2.0) == [1.0, 2.0, 65.0, 95.0]
    assert points(spread, 80.0) == [5.0, 80.0, 100.0, 100.0]
    assert points(spread, 50.0, (0.5, 1.5, 2.25)) == [5.0, 50.0, 65.0, 95.0]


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
        "unit_size": [[1.0, 10.0, 13.0, 19.0], [0.5, 5.0, 6.5, 9.5], [0.25, 2.0, 3.25, 4.75]]
    }
    assert scales["system"] == {"duplication": [1.0, 6.0, 13.0, 19.0]}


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
    from spokeshave import model as models  # noqa: PLC0415

    data = models._read(DEFAULT_MODEL)
    data["scales"]["system"]["duplication"] = [5.0, 4.0, 3.0, 2.0]
    with pytest.raises(ValueError, match="increase"):
        models._build(data)
