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
import tomllib
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from open_axis.core.rating import stars

if TYPE_CHECKING:
    from open_axis.maintainability.analysis import Snapshot

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark
import calibrate

COLUMNS = ("moderate or worse", "high or worse", "very high")
OVERALL = "overall"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache", type=Path, required=True, help="the open benchmark's clones")
    parser.add_argument("--old", required=True)
    parser.add_argument("--new", required=True)
    args = parser.parse_args()
    _print_points(_points(args.old), _points(args.new))
    repositories = benchmark.repositories()
    with ProcessPoolExecutor() as pool:  # keeps the order of the repositories
        ratings = pool.map(partial(_both, args), repositories)
        rated = {item["name"]: pair for item, pair in zip(repositories, ratings, strict=True)}
    _print_properties(rated)
    _print_systems(rated)


def _points(name: str) -> dict[str, list[float]]:
    """The 5-, 4-, 3- and 2-star points of a calibrated model by their row name."""
    scales = tomllib.loads((calibrate.MODELS / f"{name}.toml").read_text(encoding="utf-8"))[
        "scales"
    ]
    profiles = {
        f"{prop}, {column}": row
        for prop, rows in scales["profiles"].items()
        for column, row in zip(COLUMNS, rows, strict=True)
    }
    return profiles | scales["system"]


def _print_points(old: dict[str, list[float]], new: dict[str, list[float]]) -> None:
    print("| Column | 5 stars | 4 | 3 | 2 |\n|---|---|---|---|---|")
    for name, points in old.items():
        pairs = zip(points, new[name], strict=True)
        print(f"| {name} | " + " | ".join(_moved(*pair) for pair in pairs) + " |")


def _moved(old: float, new: float) -> str:
    return f"{old:.2f}" if old == new else f"{old:.2f} → {new:.2f}"


def _both(args: argparse.Namespace, repository: dict[str, Any]) -> list[dict[str, float]]:
    """One system's ratings under the old and the new model."""
    clone = benchmark.pinned_clone(args.cache.resolve(), repository)
    return [_ratings(benchmark.snapshot(clone, repository, name)) for name in (args.old, args.new)]


def _ratings(snapshot: Snapshot) -> dict[str, float]:
    """The overall and property ratings of one system, without what was not measured."""
    ratings = snapshot.ratings()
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
    pairs: dict[str, list[tuple[float, float]]] = {}
    for old, new in rated.values():
        for name, rating in old.items():
            pairs.setdefault(name, []).append((rating, new[name]))
    for name, ratings in pairs.items():
        print(_shift(name, ratings))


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
