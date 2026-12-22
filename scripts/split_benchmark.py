"""Run the split benchmark (ADR 0015): compare split proposals with groupings people made.

Usage (fetch the open benchmark first; nothing of a repository is ever run):

    uv run python scripts/benchmark.py fetch --cache DIR
    uv run python scripts/split_benchmark.py --cache DIR   # writes benchmark/split/results.json

Each case in `benchmark/split.toml` treats every production module below a path as a loose file of
it, asks for a split proposal (SPEC §9.2.8), and compares it with the subdirectories the authors
made, or with groupings made by hand. The score is pairwise: of the pairs of files the proposal
puts in one group, how many people put together too (precision), and of the pairs people put
together, how many the proposal does (recall). Pairs of two files that people left at the top are
left out. For hand groupings the script also reports how well the people agree with each other.
"""

from __future__ import annotations

import argparse
import io
import itertools
import json
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from collections import defaultdict
from collections.abc import Mapping
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark

ROOT = benchmark.ROOT
CASES = ROOT / "benchmark" / "split.toml"
RESULT = ROOT / "benchmark" / "split" / "results.json"

Grouping = dict[str, str | None]  # file -> group; None for a file at the top


def cases() -> list[dict[str, Any]]:  # Any: TOML values
    return list(tomllib.loads(CASES.read_text(encoding="utf-8"))["case"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache", type=Path, required=True, help="the open benchmark's clones")
    args = parser.parse_args()
    summary = _summary([_run(case, args.cache) for case in cases()])
    RESULT.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    _print(summary)


def _summary(results: list[dict[str, Any]]) -> dict[str, Any]:  # Any: per-case results
    """The cases, their mean F1, and the cycles and groups without references of all."""
    scores = [result["f1"] for result in results]
    return {
        "cases": results,
        "mean_f1": round(sum(scores) / len(scores), 3),
        "cycles": sum(result["cycles"] for result in results),
        "groups_without_references": sum(r["groups_without_references"] for r in results),
    }


def _print(summary: dict[str, Any]) -> None:  # Any: per-case results
    for result in summary["cases"]:
        people = result.get("people_agree")
        extra = f"  (people agree {people:.2f})" if people is not None else ""
        print(
            f"{result['name']:18} files {result['files']:3}  f1 {result['f1']:.2f}  "
            f"cycles {result['cycles']}  empty {result['groups_without_references']}{extra}"
        )
    print(
        f"mean f1 {summary['mean_f1']:.3f}  cycles {summary['cycles']}  "
        f"groups without references {summary['groups_without_references']}"
    )


def _run(case: dict[str, Any], cache: Path) -> dict[str, Any]:  # Any: TOML values
    repo = ROOT if case["repository"] == "self" else cache / case["repository"]
    modules, proposal, quality = _proposal(repo, case)
    truths = [_hand(ROOT / path, modules) for path in case.get("groupings", [])]
    truths = truths or [_subdirectories(case["path"], modules)]
    scores = [_score(proposal, truth) for truth in truths]
    result = {
        "name": case["name"],
        "files": len(modules),
        "precision": _mean([score[0] for score in scores]),
        "recall": _mean([score[1] for score in scores]),
        "f1": _mean([score[2] for score in scores]),
    } | quality
    if len(truths) > 1:
        pairs = itertools.permutations(truths, 2)
        result["people_agree"] = _mean([_score(one, other)[2] for one, other in pairs])
    return result


def _files(case: dict[str, Any]) -> dict[str, bytes] | None:  # Any: TOML values
    """For this repository, its files below the case's path at the case's commit, read from git
    without checking anything out; for a clone, None (its working tree is read)."""
    if case["repository"] != "self":
        return None
    archive = subprocess.run(  # noqa: S603 - git with fixed arguments
        ["git", "archive", "--format=tar", case["commit"], case["path"]],  # noqa: S607
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        members = [member for member in tar.getmembers() if member.isfile()]
        return {member.name: _read(tar, member) for member in members}


def _read(tar: tarfile.TarFile, member: tarfile.TarInfo) -> bytes:
    handle = tar.extractfile(member)
    return handle.read() if handle else b""


def _proposal(  # Any: TOML values
    repo: Path, case: dict[str, Any]
) -> tuple[list[str], Grouping, dict[str, int]]:
    """The proposal for the case, as a grouping of its files, with its cycles between groups
    and its groups without references inside."""
    from open_axis.architecture.split.architecture_split import dependencies, propose  # noqa: PLC0415

    inputs = _inputs(repo, case)
    found = propose(inputs)
    grouping: Grouping = dict.fromkeys(sorted(inputs.component.files))
    grouping |= {file: group.name for group in found.groups for file in group.files}
    marked = dependencies(inputs, found)["violations"]
    quality = {
        "cycles": sum(item["kind"] != "transitive" for item in marked),
        "groups_without_references": sum(not group.internal for group in found.groups),
    }
    return sorted(grouping), grouping, quality


def _inputs(repo: Path, case: dict[str, Any]) -> Any:  # Any: TOML values; Inputs imported late
    """What the proposal reads. With hand groupings, the directory as it is: its loose files next
    to its subdirectories. Otherwise every module below the path counts as loose."""
    from open_axis.architecture.split.architecture_split import Inputs  # noqa: PLC0415 - this checkout

    config, snapshot = _snapshot(repo, case)
    texts = {module.path: module.text for module in snapshot.source_modules()}
    component, chains = _component(case, (repo, config, snapshot))
    return Inputs(component, snapshot.graph(), chains, texts)


def _component(  # Any: TOML values, and what is imported late
    case: dict[str, Any], analysed: tuple[Path, Any, Any]
) -> tuple[Any, dict[str, list[str]]]:
    """The component to split and the components containing each module, from the repository,
    its configuration and its snapshot."""
    from open_axis.architecture.architecture import Component  # noqa: PLC0415 - from this checkout
    from open_axis.assessment.system import analyse_architecture  # noqa: PLC0415

    repo, config, snapshot = analysed
    if case.get("groupings"):
        result = analyse_architecture(repo, config, snapshot, process=False)
        return result.components[case["path"]], result.chains
    modules = sorted(module for module in snapshot.graph().modules if _below(module, case["path"]))
    return Component(case["path"], files=modules), {module: [case["path"]] for module in modules}


def _snapshot(repo: Path, case: dict[str, Any]) -> tuple[Any, Any]:  # Any: imported late
    """The snapshot with Open Axis's defaults and the repository's non-production folders
    excluded, as the open benchmark measures it."""
    from open_axis.assessment.system import working_snapshot  # noqa: PLC0415
    from open_axis.core.config import load_config  # noqa: PLC0415
    from open_axis.core.layout import layout_of  # noqa: PLC0415
    from open_axis.core.model import load_model  # noqa: PLC0415
    from open_axis.maintainability.analysis import analyse_sources, scope_rules  # noqa: PLC0415 - this checkout

    name = case["repository"]
    repository = next((item for item in benchmark.repositories() if item["name"] == name), {})
    exclude = json.dumps(list(repository.get("exclude", [])))
    with tempfile.TemporaryDirectory() as empty:
        config = load_config(Path(empty), environ={"OPEN_AXIS__SCOPE__EXCLUDE": exclude})
    files = _files(case)
    if files is None:
        return config, working_snapshot(repo, config, load_model())
    rules, layout = scope_rules(config), layout_of(config)
    return config, analyse_sources(files, rules, load_model(), layout)


def _below(module: str, path: str) -> bool:
    return path == "." or module.startswith(f"{path}/")


def _subdirectories(path: str, modules: list[str]) -> Grouping:
    """Each module's directory just below the path; None for the files directly in it."""
    inside = [module if path == "." else module[len(path) + 1 :] for module in modules]
    return {
        module: rest.split("/")[0] if "/" in rest else None
        for module, rest in zip(modules, inside, strict=True)
    }


def _hand(path: Path, modules: list[str]) -> Grouping:
    """A hand grouping by stem; files it puts at the top, or does not name, are None. Modules
    in subdirectories of the case's path are left out."""
    groups = tomllib.loads(path.read_text(encoding="utf-8"))
    group_of = {stem: name for name, stems in groups.items() if name != "top" for stem in stems}
    return {module: group_of.get(Path(module).stem) for module in modules}


def _score(
    prediction: Mapping[str, str | None], truth: Mapping[str, str | None]
) -> tuple[float, ...]:
    """Pairwise precision, recall and F1 of a grouping against another; pairs of two files the
    other leaves at the top are left out."""
    counted = [file for file in truth if file in prediction]
    predicted, expected = _pairs(prediction, counted), _pairs(truth, counted)
    predicted = {pair for pair in predicted if any(truth[file] is not None for file in pair)}
    hits = len(predicted & expected)
    precision = hits / len(predicted) if predicted else 0.0
    recall = hits / len(expected) if expected else 0.0
    f1 = 2 * precision * recall / (precision + recall) if hits else 0.0
    return round(precision, 3), round(recall, 3), round(f1, 3)


def _pairs(grouping: Mapping[str, str | None], files: list[str]) -> set[frozenset[str]]:
    members: dict[str, list[str]] = defaultdict(list)
    for file in files:
        if grouping[file] is not None:
            members[str(grouping[file])].append(file)
    return {
        frozenset(pair) for group in members.values() for pair in itertools.combinations(group, 2)
    }


def _mean(values: list[float]) -> float:
    return round(sum(values) / len(values), 3)


if __name__ == "__main__":
    main()
