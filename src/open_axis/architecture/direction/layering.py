"""A proposed layering of components, from their dependencies and names (SPEC §9.2.10, ADR 0031).

The components are the top-level ones, or the children of a path, optionally `depth` levels
down. They are put in an order in which as few references as possible point upwards: components
nothing depends on first, components that depend on nothing last, and on a cycle the component
with the most outgoing over incoming references first (the Eades-Lin-Smyth heuristic). Their
names break ties: `app`, `ui` and `components` go up, `domain`, `model` and `core` down. Each
component then sits one layer above the lowest component it depends on, so components that do
not depend on each other share a layer. Components without a dependency on or from the others
are left out: a layer would only constrain them.

The dependencies that break the layering are the ones `architecture.layers` would report: the
proposal's layers are checked with the same rules.
"""

from __future__ import annotations

import posixpath
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from open_axis.architecture.architecture import (
    ArchitectureResult,
    Component,
    sibling_lines,
    view_children,
)
from open_axis.architecture.architecture_rules import Rule, rules_from, violations
from open_axis.core.config import Config
from open_axis.core.layout import DIRECTORY
from open_axis.dependencies.graph import DependencyGraph, Edge
from open_axis.maintainability.components import cycles_of

Line = tuple[str, str]
# Name hints, top first: the presentation, the interface to it, the application, the adapters to
# the outside world, the domain. A name without a hint sorts between the application and the
# adapters.
_HINTS = (
    ("app", "apps", "cli", "main", "pages", "routes", "screens", "web", "frontend", "client"),
    ("ui", "view", "views", "components", "presentation", "api", "controllers", "server"),
    ("application", "services", "service", "usecases", "use-cases", "features"),
    ("infra", "infrastructure", "adapters", "db", "database", "persistence", "platform"),
    ("model", "models", "domain", "core", "entities"),
)
_RANK = {name: rank for rank, names in enumerate(_HINTS) for name in names}
_UNHINTED = 2.5
BREAKING_LIMIT = 25


def name_rank(path: str) -> float:
    """How high a component's name puts it: lower is higher up."""
    return _RANK.get(posixpath.basename(path).lower(), _UNHINTED)


def _key(path: str) -> tuple[float, str]:
    return (name_rank(path), path)


@dataclass(frozen=True)
class Scope:
    """Which components to layer: those at a path (``None``: the top level), `depth` levels
    down."""

    path: str | None = None
    depth: int = 1


@dataclass(frozen=True)
class Proposal:
    """Layers of components (top first) with their path patterns, the components left out, the
    groups that depend on each other in a cycle, and the dependencies that break the layering."""

    path: str
    layers: tuple[tuple[str, ...], ...]
    patterns: tuple[str, ...]
    unlayered: tuple[str, ...]
    cycles: tuple[tuple[str, ...], ...]
    breaking: tuple[tuple[Edge, Rule], ...]


def propose(result: ArchitectureResult, graph: DependencyGraph, scope: Scope) -> Proposal:
    """A layering of the components in scope."""
    components = chosen(result, scope)
    lines = sibling_lines(result, components, graph)
    connected = sorted({name for line in lines for name in line})
    layers = _layers(_improved(_order(connected, lines), lines), lines)
    patterns = tuple(_pattern(result, layer) for layer in layers)
    return Proposal(
        scope.path or ".",
        layers,
        patterns,
        tuple(sorted({component.path for component in components} - set(connected))),
        tuple(tuple(sorted(group)) for group in sorted(cycles_of(lines), key=sorted)),
        tuple(violations(graph, rules_from([], patterns))),
    )


def chosen(result: ArchitectureResult, scope: Scope) -> list[Component]:
    """The components in scope; a component without children stays when going down."""
    components = view_children(result, scope.path)
    for _ in range(max(1, scope.depth) - 1):
        components = [
            result.components[child]
            for component in components
            for child in sorted(component.children) or [component.path]
        ]
    return components


def _order(nodes: Iterable[str], lines: Mapping[Line, int]) -> list[str]:
    """The components, top first, with as little weight as the heuristic finds pointing up."""
    remaining = set(nodes)
    top: list[str] = []
    bottom: list[str] = []
    while remaining:
        node, at_bottom = _next(remaining, lines)
        if at_bottom:
            bottom.insert(0, node)
        else:
            top.append(node)
        remaining.discard(node)
    return top + bottom


def _next(remaining: set[str], lines: Mapping[Line, int]) -> tuple[str, bool]:
    """The next component to place, and whether it goes to the bottom: a component that depends
    on none of the others goes down; one that none depends on, or else the one with the most
    outgoing over incoming weight, goes up."""
    flows = _flows(remaining, lines)
    sinks = [node for node in remaining if not flows[node][0]]
    if sinks:
        return max(sinks, key=_key), True
    sources = [node for node in remaining if not flows[node][1]]
    if sources:
        return min(sources, key=_key), False
    return min(remaining, key=lambda node: (flows[node][1] - flows[node][0], *_key(node))), False


def _improved(order: list[str], lines: Mapping[Line, int]) -> list[str]:
    """The order after swapping neighbours while that puts less weight upwards. A swap only
    changes the direction of the two neighbours' own dependencies, so every swap lowers the
    upward weight and the loop ends."""
    order = list(order)
    while (index := _first_upside_down(order, lines)) is not None:
        order[index], order[index + 1] = order[index + 1], order[index]
    return order


def _first_upside_down(order: list[str], lines: Mapping[Line, int]) -> int | None:
    pairs = range(len(order) - 1)
    return next((index for index in pairs if _upside_down(order, index, lines)), None)


def _upside_down(order: list[str], index: int, lines: Mapping[Line, int]) -> bool:
    upper, lower = order[index], order[index + 1]
    return lines.get((lower, upper), 0) > lines.get((upper, lower), 0)


def _flows(nodes: set[str], lines: Mapping[Line, int]) -> dict[str, tuple[int, int]]:
    """Each node's outgoing and incoming weight among the nodes."""
    outgoing: dict[str, int] = defaultdict(int)
    incoming: dict[str, int] = defaultdict(int)
    for (source, target), weight in lines.items():
        if source in nodes and target in nodes:
            outgoing[source] += weight
            incoming[target] += weight
    return {node: (outgoing[node], incoming[node]) for node in nodes}


def _layers(order: list[str], lines: Mapping[Line, int]) -> tuple[tuple[str, ...], ...]:
    """The components grouped by height, highest first."""
    heights = _heights(order, lines)
    levels = sorted(set(heights.values()), reverse=True)
    return tuple(
        tuple(sorted((name for name in order if heights[name] == level), key=_key))
        for level in levels
    )


def _heights(order: list[str], lines: Mapping[Line, int]) -> dict[str, int]:
    """Each component one above the highest one it depends on further down the order."""
    position = {name: index for index, name in enumerate(order)}
    downwards: dict[str, list[str]] = defaultdict(list)
    for source, target in lines:
        if position[target] > position[source]:
            downwards[source].append(target)
    height: dict[str, int] = {}
    for name in reversed(order):
        height[name] = max((height[target] + 1 for target in downwards[name]), default=0)
    return height


def _pattern(result: ArchitectureResult, layer: tuple[str, ...]) -> str:
    """A regular expression for the modules of a layer's components."""
    parts = [part for name in layer for part in _parts(result, name)]
    return "^" + (parts[0] if len(parts) == 1 else "(" + "|".join(parts) + ")")


def _parts(result: ArchitectureResult, name: str) -> list[str]:
    """A directory by its path; a defined component or group by its modules."""
    if result.components[name].kind == DIRECTORY:
        return [re.escape(name) + "/"]
    modules = sorted(module for module, chain in result.chains.items() if name in chain)
    return [re.escape(module) + "$" for module in modules]


def proposal_view(
    proposal: Proposal, config: Config, limit: int = BREAKING_LIMIT
) -> dict[str, Any]:
    """The proposal for `architecture propose-layers` and `architecture_get_layer_proposal`."""
    breaking = [_breaking(edge, rule) for edge, rule in _lightest_first(proposal.breaking)]
    return {
        "path": proposal.path,
        "layers": _layer_rows(proposal),
        "unlayered": list(proposal.unlayered),
        "cycles": [list(group) for group in proposal.cycles],
        **snippet(proposal.patterns, config),
        "breaking": breaking[: max(1, limit)],
        "total": len(breaking),
        "truncated": len(breaking) > max(1, limit),
    }


def _layer_rows(proposal: Proposal) -> list[dict[str, Any]]:
    rows = zip(proposal.layers, proposal.patterns, strict=True)
    return [
        {"layer": index, "components": list(names), "pattern": pattern}
        for index, (names, pattern) in enumerate(rows, start=1)
    ]


def _lightest_first(found: Iterable[tuple[Edge, Rule]]) -> list[tuple[Edge, Rule]]:
    """Breaking dependencies, those between the layers with the fewest references first: they
    are the likeliest to be mistakes rather than the way the code is built."""
    found = list(found)
    weights: dict[str, int] = defaultdict(int)
    for edge, rule in found:
        weights[rule.label] += edge.weight
    return sorted(found, key=lambda item: (weights[item[1].label], item[0].source, item[0].target))


def _breaking(edge: Edge, rule: Rule) -> dict[str, Any]:
    return {
        "source": edge.source,
        "target": edge.target,
        "references": edge.weight,
        "lines": sorted({line for line, _ in edge.lines}),
        "layers": rule.label,
    }


def snippet(patterns: tuple[str, ...], config: Config) -> dict[str, str]:
    """The lines that set the layers, for the file that holds the repository's configuration, and
    where they go. A TOML table may be declared only once, so the lines leave its header out when
    the file has one."""
    if not patterns:
        return {"snippet": ""}
    file = config.source.name if config.source else "open-axis.toml"
    table = "[tool.open-axis.architecture]" if file == "pyproject.toml" else "[architecture]"
    entries = "".join(f"  {_toml_string(pattern)},\n" for pattern in patterns)
    lines = f"layers = [\n{entries}]\n"
    if "architecture" in config.sections:
        return {"snippet": lines, "snippet_place": f"in the {table} table of {file}"}
    return {"snippet": f"{table}\n{lines}", "snippet_place": f"at the end of {file}"}


def _toml_string(value: str) -> str:
    """A TOML literal string, which keeps backslashes, or a basic one when it holds a quote."""
    if "'" not in value:
        return f"'{value}'"
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def proposal_text(view: dict[str, Any]) -> str:
    """The proposal as text: the layers, the snippet and the dependencies that break it."""
    if not view["layers"]:
        return f"{view['path']}: no dependencies between its components to layer\n"
    lines = [*_layer_lines(view), "", f"To set them, {view['snippet_place']}:"]
    lines += [view["snippet"].rstrip("\n"), "", _breaking_title(view)]
    lines += [
        f"  {item['source']}:{','.join(map(str, item['lines']))} -> {item['target']}  "
        f"({item['layers']})"
        for item in view["breaking"]
    ]
    return "\n".join(lines) + "\n"


def _layer_lines(view: dict[str, Any]) -> list[str]:
    lines = [f"Proposed layers for {view['path']}, top first:"]
    lines += [f"  {layer['layer']}  {', '.join(layer['components'])}" for layer in view["layers"]]
    lines += [f"  on a cycle: {', '.join(group)}" for group in view["cycles"]]
    unlayered = ", ".join(view["unlayered"])
    return lines + (
        [f"  not layered (no dependencies with the others): {unlayered}"] * bool(unlayered)
    )


def _breaking_title(view: dict[str, Any]) -> str:
    total = view["total"]
    if not total:
        return "No existing dependency breaks it."
    shown = f" ({len(view['breaking'])} shown)" if view["truncated"] else ""
    if total == 1:
        return "1 existing module dependency breaks it:"
    return f"{total} existing module dependencies break it{shown}:"
