"""Compare two calibrated models on the open benchmark (SPEC §9.6.5), as Markdown tables.

Usage, after `scripts/calibrate.py` wrote the newer model:

    uv run python scripts/compare_models.py --cache DIR --old open-axis-2026.1 \\
        --new open-axis-2026.2

Prints every rating point that differs, and the ratings of each benchmark system under both
models. Both ratings use the engine of this checkout, so only the tables differ between them.
"""

from __future__ import annotations

import argparse
import sys
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path
from typing import Any

from open_axis.assessment.system import working_snapshot
from open_axis.core.model import Model, load_model
from open_axis.core.rating import Scale, stars

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark

COLUMNS = ("moderate or worse", "high or worse", "very high")
OVERALL = "overall"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache", type=Path, required=True, help="the open benchmark's clones")
    parser.add_argument("--old", required=True)
    parser.add_argument("--new", required=True)
    args = parser.parse_args()
    models = load_model(args.old), load_model(args.new)
    _print_points(*models)
    repositories = benchmark.repositories()
    with ProcessPoolExecutor() as pool:  # keeps the order of the repositories
        ratings = pool.map(partial(_both, args.cache.resolve(), models), repositories)
        rated = {item["name"]: pair for item, pair in zip(repositories, ratings, strict=True)}
    _print_properties(rated)
    _print_systems(rated)


def _scales(model: Model) -> dict[str, Scale]:
    """Every maintainability scale of a model by its row name."""
    profiles = {
        f"{prop}, {column}": scale
        for prop, scales in model.profile_scales.items()
        for column, scale in zip(COLUMNS, scales, strict=True)
    }
    return profiles | model.system_scales


def _print_points(old: Model, new: Model) -> None:
    print("| Column | 5 stars | 4 | 3 | 2 |\n|---|---|---|---|---|")
    after = _scales(new)
    for name, scale in _scales(old).items():
        pairs = zip(_maxima(scale), _maxima(after[name]), strict=True)
        print(f"| {name} | " + " | ".join(_moved(*pair) for pair in pairs) + " |")


def _maxima(scale: Scale) -> tuple[float, float, float, float]:
    return scale.five, scale.four, scale.three, scale.two


def _moved(old: float, new: float) -> str:
    return f"{old:.2f}" if old == new else f"{old:.2f} → {new:.2f}"


def _both(
    cache: Path, models: tuple[Model, Model], repository: dict[str, Any]
) -> list[dict[str, float]]:
    """One system's ratings under the old and the new model."""
    clone = benchmark.pinned_clone(cache, repository)
    return [_ratings(clone, repository, model) for model in models]


def _ratings(clone: Path, repository: dict[str, Any], model: Model) -> dict[str, float]:
    """The overall and property ratings of one system."""
    ratings = working_snapshot(clone, benchmark.benchmark_config(repository), model).ratings()
    values = {name: result.rating for name, result in ratings.properties.items()}
    return {
        name: value
        for name, value in {OVERALL: ratings.overall, **values}.items()
        if value is not None
    }


def _print_properties(rated: dict[str, list[dict[str, float]]]) -> None:
    """Per property: how far the systems' ratings move, and how many change a star."""
    print("\n| Rating | Systems | Mean shift | Lowest | Highest | Other star level |")
    print("|---|---|---|---|---|---|")
    for name in dict.fromkeys(name for old, _ in rated.values() for name in old):
        print(_shift(name, [(old[name], new[name]) for old, new in rated.values() if name in old]))


def _shift(name: str, pairs: list[tuple[float, float]]) -> str:
    """The row of one property from its ratings under the old and the new model."""
    shifts = [new - old for old, new in pairs]
    crossed = sum(stars(old) != stars(new) for old, new in pairs)
    summary = (sum(shifts) / len(shifts), min(shifts), max(shifts))
    cells = " | ".join(f"{value:+.2f}" for value in summary)
    return f"| {name} | {len(pairs)} | {cells} | {crossed} |"


def _print_systems(rated: dict[str, list[dict[str, float]]]) -> None:
    print("\n| System | Overall | Module coupling |\n|---|---|---|")
    for system, (old, new) in rated.items():
        cells = (f"{old[key]:.2f} → {new[key]:.2f}" for key in (OVERALL, "module_coupling"))
        print(f"| {system} | " + " | ".join(cells) + " |")


if __name__ == "__main__":
    main()
