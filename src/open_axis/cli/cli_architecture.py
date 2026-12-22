"""The `open-axis architecture` commands (SPEC §13)."""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from open_axis.architecture import graph_export
from open_axis.architecture.architecture import (
    WORST_LIMIT,
    ArchitectureResult,
    external_view,
    internal_view,
    worst_view,
)
from open_axis.architecture.direction import layering
from open_axis.architecture.direction.layering import BREAKING_LIMIT
from open_axis.architecture.split.split_view import Given
from open_axis.assessment.architecture_findings import Query, findings_report
from open_axis.assessment.splits import split_report
from open_axis.assessment.system import analyse_architecture, repository_area, working_snapshot
from open_axis.cli.cli_agent import CommandError, repository
from open_axis.core.area import PathNotFoundError
from open_axis.core.config import Config, load_config
from open_axis.core.model import load_model
from open_axis.core.rating import star_text
from open_axis.maintainability.analysis import (
    Snapshot,
)
from open_axis.roles.classify import settings_of as role_settings
from open_axis.roles.views import roles_text, roles_view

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
    findings.add_argument("--path", help="only findings in this file, directory or component")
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


@dataclass(frozen=True)
class _Run:
    """One command: the working tree of a repository, and the arguments."""

    repo: Path
    config: Config
    snapshot: Snapshot
    args: argparse.Namespace

    def analysed(self) -> ArchitectureResult:
        """The architecture model without its ratings on the git history."""
        return analyse_architecture(self.repo, self.config, self.snapshot, process=False)

    def show(self, view: dict[str, Any], text: Callable[[dict[str, Any]], str]) -> int:
        """Print a view in the format asked for."""
        if self.args.format == "json":
            return _print_json(view)
        sys.stdout.write(text(view))
        return EXIT_OK


def _run(args: argparse.Namespace) -> int:
    repo = repository(args)
    config = load_config(repo)
    return _VIEWS[args.view](_Run(repo, config, _snapshot(repo, config), args))


def _graph(run: _Run) -> int:
    sys.stdout.write(graph_export.export(run.snapshot, run.args.format, run.args.level))
    return EXIT_OK


def _findings(run: _Run) -> int:
    query = Query(run.args.path, run.args.limit)
    return _print_json(findings_report(run.repo, run.config, run.snapshot, query))


def _roles(run: _Run) -> int:
    area = repository_area(run.snapshot, run.args.path)
    return run.show(roles_view(run.snapshot, role_settings(run.config), area), roles_text)


def _worst(run: _Run) -> int:
    args = run.args
    identities: dict[str, str] | None = {} if args.show_authors else None
    result = analyse_architecture(run.repo, run.config, run.snapshot, identities=identities)
    view = worst_view(result, args.path, args.min_volume, args.count, identities=identities)
    return run.show(view, _worst_text)


def _internal(run: _Run) -> int:
    return _print_json(internal_view(run.analysed(), run.snapshot.graph(), run.args.path))


def _deps(run: _Run) -> int:
    graph, args = run.snapshot.graph(), run.args
    return _print_json(external_view(run.analysed(), graph, args.path, args.direction))


def _propose_layers(run: _Run) -> int:
    scope = layering.Scope(run.args.path, run.args.depth)
    proposal = layering.propose(run.analysed(), run.snapshot.graph(), scope)
    view = layering.proposal_view(proposal, run.config, run.args.limit)
    return run.show(view, layering.proposal_text)


def _split(run: _Run) -> int:
    given = _given(run.args)
    analysed = (run.snapshot, run.analysed())
    try:
        view = split_report(run.config, analysed, run.args.path, given)
    except ValueError as error:
        raise CommandError(str(error)) from error
    return run.show(view, _split_text)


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
            f"{_place(view, group)}  {len(group['files'])} files, {group['internal_references']} "
            f"references inside, {group['external_references']} with the rest",
            "  " + ", ".join(Path(file).name for file in group["files"]),
        ]
    lines += ["", f"stay ({len(view['staying'])})"]
    lines.append("  " + ", ".join(Path(file).name for file in view["staying"]))
    lines += ["", view["note"]] if "note" in view else []
    return "\n".join([*lines, *_between(view)]) + "\n"


def _place(view: dict[str, Any], group: dict[str, Any]) -> str:
    """Where a group goes: its name for a subdirectory, its path elsewhere."""
    inside = Path(group["path"]).parent.as_posix() == view["component"]
    place = f"{group['name'] if inside else group['path']}/"
    return f"{place} (exists: move them into it)" if group["existing"] else place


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


_VIEWS: dict[str, Callable[[_Run], int]] = {
    "graph": _graph,
    "internal": _internal,
    "deps": _deps,
    "worst": _worst,
    "split": _split,
    "roles": _roles,
    "propose-layers": _propose_layers,
    "findings": _findings,
}
COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {"architecture": run}
