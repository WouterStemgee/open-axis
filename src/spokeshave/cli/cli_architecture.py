"""The `spokeshave architecture` commands (SPEC §13)."""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from spokeshave import datastores
from spokeshave.architecture.architecture import (
    ArchitectureResult,
    PathNotFoundError,
    external_view,
    internal_view,
    worst_view,
)
from spokeshave.architecture.architecture_rules import findings_view
from spokeshave.architecture.architecture_split import Sources, split_view
from spokeshave.assessment.system import (
    analyse_architecture,
    architecture_rules_of,
    working_snapshot,
)
from spokeshave.cli.cli_agent import CommandError
from spokeshave.core.config import Config, load_config
from spokeshave.core.model import load_model
from spokeshave.core.rating import star_text
from spokeshave.dependencies import DependencyGraph
from spokeshave.maintainability.analysis import (
    Snapshot,
)
from spokeshave.maintainability.components import communication_lines

EXIT_OK = 0


def add_parsers(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register `architecture` and its subcommands."""
    architecture = commands.add_parser(
        "architecture", help="dependency graph and architecture views"
    )
    views = architecture.add_subparsers(dest="view", metavar="view", required=True)
    graph = views.add_parser("graph", help="export the dependency graph")
    graph.add_argument("--format", choices=("json", "csv", "dot"), default="json")
    graph.add_argument(
        "--level",
        choices=("module", "component"),
        default="module",
        help="modules, or top-level components with their communication lines",
    )
    internal = views.add_parser(
        "internal",
        help="the subcomponents of a directory, defined component or group, and the "
        "dependencies among them",
    )
    internal.add_argument(
        "path", nargs="?", help="component path or name (default: the top-level components)"
    )
    deps = views.add_parser(
        "deps",
        help="dependencies across the boundary of a file, directory, defined component or group",
    )
    deps.add_argument("path")
    deps.add_argument("--direction", choices=("incoming", "outgoing", "all"), default="all")
    worst = views.add_parser("worst", help="components ranked by structure rating, worst first")
    worst.add_argument("--path", help="only components at or below this directory or component")
    worst.add_argument("--min-volume", type=float, default=1.0, help="minimum share of LOC, in %%")
    worst.add_argument("--count", type=int, default=10)
    worst.add_argument("--format", choices=("text", "json"), default="text")
    worst.add_argument(
        "--show-authors",
        action="store_true",
        help="list who changed each component, with git author identities (SPEC §16.7)",
    )
    split = views.add_parser(
        "split", help="a proposal to group a directory's loose files into subdirectories"
    )
    split.add_argument(
        "path", nargs="?", help="directory (default: the one with the most loose files)"
    )
    split.add_argument("--format", choices=("text", "json"), default="text")
    split.add_argument(
        "--check",
        type=Path,
        metavar="GROUPING",
        help="check this grouping instead of proposing one: a TOML file of group = [files]",
    )
    findings = views.add_parser("findings", help="undesirable and cyclic dependencies")
    findings.add_argument("--path", help="only dependencies with an end in this path")
    findings.add_argument("--limit", type=int, default=25)


def run(args: argparse.Namespace) -> int:
    """Run an `architecture` subcommand."""
    try:
        return _run(args)
    except PathNotFoundError as error:
        raise CommandError(str(error)) from error


def _run(args: argparse.Namespace) -> int:
    repo = args.repo.resolve()
    config = load_config(repo)
    snapshot = _snapshot(repo, config)
    if args.view == "graph":
        sys.stdout.write(_RENDERERS[args.format](snapshot, args.level))
        return EXIT_OK
    if args.view == "findings":
        rules = architecture_rules_of(config)
        view = findings_view(
            snapshot.graph(), rules, snapshot.component_of, path=args.path, limit=args.limit
        )
        return _print_json(view)
    identities: dict[str, str] | None = {} if getattr(args, "show_authors", False) else None
    result = analyse_architecture(
        repo, config, snapshot, process=args.view == "worst", identities=identities
    )
    if args.view in _VIEWS:
        return _VIEWS[args.view](result, snapshot, args)
    view = worst_view(result, args.path, args.min_volume, args.count, identities=identities)
    if args.format == "json":
        return _print_json(view)
    sys.stdout.write(_worst_text(view))
    return EXIT_OK


def _internal(result: ArchitectureResult, snapshot: Snapshot, args: argparse.Namespace) -> int:
    return _print_json(internal_view(result, snapshot.graph(), args.path))


def _deps(result: ArchitectureResult, snapshot: Snapshot, args: argparse.Namespace) -> int:
    return _print_json(external_view(result, snapshot.graph(), args.path, args.direction))


def _split(result: ArchitectureResult, snapshot: Snapshot, args: argparse.Namespace) -> int:
    texts = {module.path: module.text for module in snapshot.source_modules()}
    grouping = _grouping(args.check) if args.check else None
    try:
        view = split_view(
            result, Sources(snapshot.graph(), texts, snapshot.model), args.path, grouping
        )
    except ValueError as error:
        raise CommandError(str(error)) from error
    if args.format == "json":
        return _print_json(view)
    sys.stdout.write(_split_text(view))
    return EXIT_OK


def _grouping(path: Path) -> dict[str, list[str]]:
    """A grouping from TOML: each key a group, each value its files; `top` lists files that stay."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise CommandError(f"{path}: {error}") from error
    if not all(
        isinstance(files, list) and all(isinstance(f, str) for f in files)
        for files in data.values()
    ):
        raise CommandError(f"{path}: every group must be a list of file names")
    return {name: files for name, files in data.items() if name != "top"}


def _split_text(view: dict[str, Any]) -> str:
    lines = [
        f"{view['component']}: {view['loose_files']} loose files, code breakdown "
        f"{star_text(view['code_breakdown'])}; after this split {view['loose_files_after']}, "
        f"{star_text(view['code_breakdown_after'])}",
    ]
    for group in view["groups"]:
        lines += [
            "",
            f"{group['name']}/  {len(group['files'])} files, {group['internal_references']} "
            f"references inside, {group['external_references']} with the rest",
            "  " + ", ".join(Path(file).name for file in group["files"]),
        ]
    lines += ["", f"stay ({len(view['staying'])})"]
    lines.append("  " + ", ".join(Path(file).name for file in view["staying"]))
    return "\n".join([*lines, *_between(view)]) + "\n"


def _between(view: dict[str, Any]) -> list[str]:
    """The dependencies between the groups that component entanglement would mark, and names
    in a checked grouping that are no loose files of the directory."""
    found, unknown = view["dependencies"], view.get("unknown", [])
    lines = ["", f"not loose files here: {', '.join(unknown)}"] if unknown else []
    if found["entanglement"] is None:
        return lines
    marked = [
        f"  {item['kind'].replace('_', ' ')}: {item['source']} -> {item['target']} "
        f"({item['weight']})"
        for item in found["violations"]
    ]
    return [*lines, "", f"between the groups: entanglement {found['entanglement']:.1f}%", *marked]


def _print_json(data: object) -> int:
    print(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False))
    return EXIT_OK


def _worst_text(view: dict[str, Any]) -> str:
    rows = view["components"]
    lines = ["structure  architecture  LOC      component"]
    for row in rows:
        lines.append(
            f"{star_text(row['structure']):<10} {star_text(row['architecture']):<13} "
            f"{row['loc']:<8} {row['path']}"
        )
        lines += [
            f"{'':<33}{author['share']:>5.1f}%  {author['author']}"
            for author in row.get("authors", [])
        ]
    return "\n".join(lines) + "\n"


def _snapshot(repo: Path, config: Config) -> Snapshot:
    model = load_model(
        str(config.get("model", "name")), dict(config.get("model", "thresholds")) or None
    )
    return working_snapshot(repo, config, model)


def _rows(snapshot: Snapshot, level: str) -> list[tuple[str, str, str, int, bool]]:
    graph: DependencyGraph = snapshot.graph()
    if level == "component":
        lines = communication_lines(graph, snapshot.component_of)
        return [
            (source, target, "CODE_CALL", weight, False)
            for (source, target), weight in sorted(lines.items())
        ]
    edges = [edge for _, edge in sorted(graph.edges.items())]
    edges += [edge for _, edge in sorted(snapshot.data_model().access.items())]
    return [(edge.source, edge.target, edge.kind, edge.weight, edge.manual) for edge in edges]


def _json(snapshot: Snapshot, level: str) -> str:
    if level == "module":
        data = snapshot.graph().to_dict() | datastores.export(snapshot.data_model())
        data["edges"] += data.pop("data_access")
    else:
        data = {
            "components": sorted(
                {snapshot.component_of(path) for path in snapshot.graph().modules}
            ),
            "lines": [
                {"source": source, "target": target, "weight": weight}
                for source, target, _, weight, _ in _rows(snapshot, level)
            ],
        }
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _csv(snapshot: Snapshot, level: str) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["source", "target", "type", "weight", "manual"])
    for source, target, kind, weight, manual in _rows(snapshot, level):
        writer.writerow([source, target, kind, weight, str(manual).lower()])
    return buffer.getvalue()


def _dot(snapshot: Snapshot, level: str) -> str:
    lines = ["digraph spokeshave {", "  rankdir=LR;", "  node [shape=box];"]
    for source, target, _, weight, manual in _rows(snapshot, level):
        style = ", style=dashed" if manual else ""
        lines.append(f"  {_quote(source)} -> {_quote(target)} [label={weight}{style}];")
    lines.append("}")
    return "\n".join(lines) + "\n"


def _quote(name: str) -> str:
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


_VIEWS: dict[str, Callable[[ArchitectureResult, Snapshot, argparse.Namespace], int]] = {
    "internal": _internal,
    "deps": _deps,
    "split": _split,
}
_RENDERERS: dict[str, Callable[[Snapshot, str], str]] = {"json": _json, "csv": _csv, "dot": _dot}
COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {"architecture": run}
