"""The `open-axis architecture` commands (SPEC §13)."""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from open_axis.architecture import breakdown, graph_export
from open_axis.architecture.architecture import (
    WORST_LIMIT,
    ArchitectureResult,
    PathNotFoundError,
    external_view,
    internal_view,
    worst_view,
)
from open_axis.architecture.architecture_rules import findings_view
from open_axis.architecture.direction import layering, stability
from open_axis.architecture.direction.layering import BREAKING_LIMIT
from open_axis.architecture.split_view import Given, Sources, split_view
from open_axis.assessment.system import (
    analyse_architecture,
    architecture_rules_of,
    chains_of,
    working_snapshot,
)
from open_axis.cli.cli_agent import CommandError
from open_axis.core.config import Config, load_config
from open_axis.core.model import load_model
from open_axis.core.rating import star_text
from open_axis.maintainability.analysis import (
    Snapshot,
)
from open_axis.roles.classify import settings_of as role_settings
from open_axis.roles.views import mixed_view, roles_text, roles_view

EXIT_OK = 0


def add_parsers(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register `architecture` and its subcommands."""
    architecture = commands.add_parser(
        "architecture", help="dependency graph and architecture views"
    )
    views = architecture.add_subparsers(dest="view", metavar="view", required=True)
    graph = views.add_parser("graph", help="export the dependency graph")
    graph.add_argument("--format", choices=graph_export.FORMATS, default="json")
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
    _add_split(views)
    roles = views.add_parser(
        "roles", help="the role of each file, by directory, and the directories that mix roles"
    )
    roles.add_argument("path", nargs="?", help="only directories at or below this one")
    roles.add_argument("--format", choices=("text", "json"), default="text")
    _add_layers(views)
    findings = views.add_parser(
        "findings",
        help="undesirable, cyclic and unstable dependencies, flat directories and mixed roles",
    )
    findings.add_argument("--path", help="only dependencies with an end in this path")
    findings.add_argument("--limit", type=int, default=25)


def _add_layers(views: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register `architecture propose-layers` (SPEC §9.2.10)."""
    layers = views.add_parser(
        "propose-layers",
        help="a layering of the components inferred from their dependencies, as open-axis.toml "
        "lines, with the dependencies that break it",
    )
    layers.add_argument(
        "path", nargs="?", help="component path or name (default: the top-level components)"
    )
    layers.add_argument(
        "--depth", type=int, default=1, help="layer the components this many levels down"
    )
    layers.add_argument("--format", choices=("text", "json"), default="text")
    layers.add_argument("--limit", type=int, default=BREAKING_LIMIT)


def _add_split(views: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register `architecture split`: a proposal, a checked grouping or a seeded proposal."""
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
    split.add_argument(
        "--seed",
        type=Path,
        metavar="GROUPING",
        help="start the proposal from these groups (a TOML file of group = [files]; "
        "top = [files] stay) and place the other files around them",
    )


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
        sys.stdout.write(graph_export.export(snapshot, args.format, args.level))
        return EXIT_OK
    if args.view == "findings":
        rules = architecture_rules_of(config, snapshot)
        view = findings_view(
            snapshot.graph(), rules, snapshot.component_of, path=args.path, limit=args.limit
        )
        settings = role_settings(config)
        mixed = mixed_view(snapshot, settings, args.path)
        unstable = stability.unstable_view(snapshot.graph(), chains_of(snapshot), args.path)
        return _print_json(view | breakdown.flat_view(snapshot, args.path) | mixed | unstable)
    if args.view == "roles":
        return _roles(snapshot, config, args)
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


def _roles(snapshot: Snapshot, config: Config, args: argparse.Namespace) -> int:
    view = roles_view(snapshot, role_settings(config), args.path)
    if args.format == "json":
        return _print_json(view)
    sys.stdout.write(roles_text(view))
    return EXIT_OK


def _internal(result: ArchitectureResult, snapshot: Snapshot, args: argparse.Namespace) -> int:
    return _print_json(internal_view(result, snapshot.graph(), args.path))


def _propose_layers(
    result: ArchitectureResult, snapshot: Snapshot, args: argparse.Namespace
) -> int:
    scope = layering.Scope(args.path, args.depth)
    proposal = layering.propose(result, snapshot.graph(), scope)
    view = layering.proposal_view(proposal, args.limit)
    if args.format == "json":
        return _print_json(view)
    sys.stdout.write(layering.proposal_text(view))
    return EXIT_OK


def _deps(result: ArchitectureResult, snapshot: Snapshot, args: argparse.Namespace) -> int:
    return _print_json(external_view(result, snapshot.graph(), args.path, args.direction))


def _split(result: ArchitectureResult, snapshot: Snapshot, args: argparse.Namespace) -> int:
    texts = {module.path: module.text for module in snapshot.source_modules()}
    given = _given(args)
    sources = Sources(snapshot.graph(), texts, snapshot.model)
    try:
        view = split_view(result, sources, args.path, given)
    except ValueError as error:
        raise CommandError(str(error)) from error
    if args.format == "json":
        return _print_json(view)
    sys.stdout.write(_split_text(view))
    return EXIT_OK


def _given(args: argparse.Namespace) -> Given | None:
    """The grouping to check, or the seed of the proposal; not both."""
    if args.check and args.seed:
        raise CommandError("--check and --seed: give one grouping")
    if args.seed:
        return Given(_grouping(args.seed), seed=True)
    return Given(_grouping(args.check)) if args.check else None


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
    return data


def _split_text(view: dict[str, Any]) -> str:
    lines = [
        f"{view['component']}: {view['loose_files']} loose files, code breakdown "
        f"{star_text(view['code_breakdown'])}; after this split {view['loose_files_after']}, "
        f"{star_text(view['code_breakdown_after'])}",
        *_cycle_warning(view),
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


def _cycle_warning(view: dict[str, Any]) -> list[str]:
    """A warning, before the groups, that some groups depend on each other in a cycle."""
    if view.get("cycle_free", True):
        return []
    found = [
        f"{item['source']} -> {item['target']}"
        for item in view["dependencies"]["violations"]
        if item["kind"] != "transitive"
    ]
    return [f"warning: these groups would depend on each other in a cycle: {', '.join(found)}"]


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
    lines = ["structure  architecture  LOC      instability  component"]
    for row in rows:
        lines.append(
            f"{star_text(row['structure']):<10} {star_text(row['architecture']):<13} "
            f"{row['loc']:<8} {_instability(row['stability']):<12} {row['path']}"
            + ("  utility" if row["utility"] else "")
        )
        lines += [
            f"{'':<46}{author['share']:>5.1f}%  {author['author']}"
            for author in row.get("authors", [])
        ]
    if view["truncated"]:
        lines.append(f"({len(rows)} of {view['total']} shown; at most {WORST_LIMIT})")
    return "\n".join(lines + _flat_text(view)) + "\n"


def _instability(stability: dict[str, Any]) -> str:
    value = stability["instability"]
    return "-" if value is None else f"{value:.2f}"


def _flat_text(view: dict[str, Any]) -> list[str]:
    """Directories over the loose-file guideline: the structure rating can hide them."""
    if not view["flat"]:
        return []
    lines = ["", f"more than {view['loose_file_limit']} loose files:"]
    lines += [
        f"{star_text(row['code_breakdown']):<10} {row['loose_files']:>4} files  {row['path']}"
        for row in view["flat"]
    ]
    if view["flat_total"] > len(view["flat"]):
        lines.append(f"({len(view['flat'])} of {view['flat_total']} shown)")
    return lines


def _snapshot(repo: Path, config: Config) -> Snapshot:
    model = load_model(
        str(config.get("model", "name")), dict(config.get("model", "thresholds")) or None
    )
    return working_snapshot(repo, config, model)


_VIEWS: dict[str, Callable[[ArchitectureResult, Snapshot, argparse.Namespace], int]] = {
    "internal": _internal,
    "deps": _deps,
    "split": _split,
    "propose-layers": _propose_layers,
}
COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {"architecture": run}
