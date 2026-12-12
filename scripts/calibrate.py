"""Derive a calibrated quality model from the open benchmark's results (ADR 0006).

Usage, after `scripts/benchmark.py measure`:

    uv run python scripts/calibrate.py --base spokeshave-2026 --name spokeshave-2026.1

Reads `benchmark/results/*.json` and the base model, and writes
`src/spokeshave/data/models/<name>.toml`: the base model with `calibrated = true` and the
calibrated 5-, 4-, 3- and 2-star maxima (`spokeshave.calibration` explains the rule). The output
depends on nothing but those files, so the model can be rebuilt and checked by anyone.
"""

from __future__ import annotations

import argparse
import json
import re
import tomllib
from pathlib import Path

from spokeshave.calibration import FIVE, THREE, TWO, calibrate

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "benchmark" / "results"
MODELS = ROOT / "src" / "spokeshave" / "data" / "models"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default="spokeshave-2026")
    parser.add_argument("--name", required=True)
    args = parser.parse_args()
    base_text = (MODELS / f"{args.base}.toml").read_text(encoding="utf-8")
    base = tomllib.loads(base_text)
    results = [json.loads(path.read_text()) for path in sorted(RESULTS.glob("*.json"))]
    derivation = base["derivation"]
    factors = (derivation["five"], derivation["three"], derivation["two"])
    scales = calibrate(results, base["four_star"], factors)
    text = _model_text(base_text, args.name, results, scales)
    (MODELS / f"{args.name}.toml").write_text(text, encoding="utf-8")
    print(f"{args.name}: calibrated from {len(results)} systems")


def _model_text(base: str, name: str, results: list[dict[str, object]], scales: dict) -> str:  # type: ignore[type-arg]
    versions = sorted({str(result["spokeshave"]) for result in results})
    loc = sum(int(str(result["production_loc"])) for result in results)
    header = (
        f"# Quality model {name} (SPEC §9), calibrated from the open benchmark (ADR 0006).\n#\n"
        "# The risk-category edges and the 4-star limits are the values published in public\n"
        "# maintainability guidance for producers (SPEC §21). The 5-, 3- and 2-star maxima of\n"
        f"# the maintainability tables come from {len(results)} open-source systems ({loc} LOC)\n"
        f"# in benchmark/, measured with Spokeshave {', '.join(versions)}: the {FIVE:.0%},\n"
        f"# {THREE:.0%} and {TWO:.0%} percentiles of the systems. A percentile on the wrong side\n"
        "# of the 4-star limit keeps the derived value, so no band collapses (SPEC §9.6.5,\n"
        "# scripts/calibrate.py). The architecture scales are still derived with the factors\n"
        "# below.\n"
    )
    body = re.sub(r"\A(?:#[^\n]*\n)+", header, base, count=1)
    body = body.replace('name = "spokeshave-2026"', f'name = "{name}"', 1)
    body = body.replace("calibrated = false", "calibrated = true", 1)
    lines = [
        "",
        "# Calibrated maxima for 5, 4, 3 and 2 stars. Profiles: one row per cumulative column",
        "# (moderate or worse, high or worse, very high).",
        "[scales.profiles]",
        *(f"{prop} = {json.dumps(rows)}" for prop, rows in scales["profiles"].items()),
        "",
        "[scales.system]",
        *(f"{prop} = {json.dumps(row)}" for prop, row in scales["system"].items()),
        "",
        "[benchmark]",
        f"systems = {len(results)}",
        f"production_loc = {loc}",
        f"spokeshave = {json.dumps(versions)}",
    ]
    return body.rstrip("\n") + "\n" + "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
