"""The dependencies between components that a whole-system analysis reports (SPEC §9.2.7, §9.2.10).

One import can break a rule, close a cycle and lean on a less stable component. It is reported
once, by the change check's order of precedence: **undesirable** when a rule forbids it, else
**cyclic** when its top-level components are on a cycle, else **unstable** when its target is
markedly less stable. A cyclic dependency whose target is also markedly less stable says so: that
is the direction to break. A finding covers the dependencies of one kind between two components,
and for undesirable ones those of one configured rule; its related locations list the modules
behind it.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from open_axis.architecture.architecture_rules import Rule, dependency_fingerprint, violations
from open_axis.architecture.direction import stability
from open_axis.architecture.direction.stability import Chains, Unstable
from open_axis.core.area import Area
from open_axis.core.findings import Finding, Location, Measure, quoted
from open_axis.dependencies.graph import PACKAGE, DependencyGraph, Edge
from open_axis.maintainability.components import communication_lines, lines_on_cycles

UNDESIRABLE = "architecture/undesirable-dependency"
CYCLIC = "architecture/cyclic-dependency"
RELATED_LIMIT = 10
FINDINGS_LIMIT = 25

ComponentOf = Callable[[str], str]
Pair = tuple[str, str]
Forbidden = tuple[Edge, Rule | None]  # a dependency, with the rule that forbids it if one does


@dataclass(frozen=True)
class Standing:
    """Each reported dependency under the first kind that applies to it."""

    undesirable: list[Forbidden]
    cyclic: list[Forbidden]
    unstable: list[Unstable]
    component_of: ComponentOf
    leaning: Mapping[Pair, Unstable]  # every pair with a markedly less stable target

    @classmethod
    def of(
        cls, graph: DependencyGraph, rules: list[Rule], component_of: ComponentOf, chains: Chains
    ) -> Standing:
        undesirable: list[Forbidden] = [*violations(graph, rules)]
        seen = _keys(undesirable)
        cyclic: list[Forbidden] = [
            (edge, None) for edge in cyclic_edges(graph, component_of) if _key(edge) not in seen
        ]
        seen |= _keys(cyclic)
        leaning = stability.unstable_dependencies(graph, chains)
        unstable = [
            replace(item, edges=left)
            for item in leaning
            if (left := tuple(edge for edge in item.edges if _key(edge) not in seen))
        ]
        by_pair = {(item.source, item.target): item for item in leaning}
        return cls(undesirable, cyclic, unstable, component_of, by_pair)

    def pair(self, edge: Edge) -> Pair:
        """The components a dependency connects; for a package import, the package's name."""
        package = edge.kind == PACKAGE
        target = edge.target if package else self.component_of(edge.target)
        return self.component_of(edge.source), target

    def findings(self) -> list[Finding]:
        """One finding per kind and pair of components, and per configured rule."""
        return [
            *self._grouped(UNDESIRABLE, self.undesirable),
            *self._grouped(CYCLIC, self.cyclic),
            *(stability.finding(item) for item in self.unstable),
        ]

    def _grouped(self, rule_id: str, found: list[Forbidden]) -> list[Finding]:
        groups: dict[tuple[Pair, str], list[Forbidden]] = defaultdict(list)
        for edge, rule in found:
            groups[(self.pair(edge), "" if rule is None else rule.identity)].append((edge, rule))
        return [
            _finding(rule_id, pair, group, self.leaning.get(pair))
            for (pair, _), group in sorted(groups.items(), key=lambda item: item[0])
        ]


def _key(edge: Edge) -> tuple[str, str, str]:
    return edge.source, edge.target, edge.kind


def _keys(found: Iterable[Forbidden]) -> set[tuple[str, str, str]]:
    return {_key(edge) for edge, _ in found}


def cyclic_edges(graph: DependencyGraph, component_of: ComponentOf) -> list[Edge]:
    """Module dependencies on a cycle between top-level components."""
    on_cycle = set(lines_on_cycles(communication_lines(graph, component_of)))
    return [
        edge
        for edge in sorted(graph.graph_edges(), key=lambda edge: (edge.source, edge.target))
        if (component_of(edge.source), component_of(edge.target)) in on_cycle
    ]


def _finding(rule_id: str, pair: Pair, group: list[Forbidden], leaning: Unstable | None) -> Finding:
    """A finding for the dependencies between two components (or a component and a package),
    located at the heaviest."""
    rule = group[0][1]
    ranked = sorted(
        (edge for edge, _ in group), key=lambda edge: (-edge.weight, edge.source, edge.target)
    )
    line = min((source_line for source_line, _ in ranked[0].lines), default=1)
    what = (
        _cycle(leaning) if rule is None else f"matches an undesirable dependency ({rule.described})"
    )
    return Finding(
        fingerprint=dependency_fingerprint(rule_id, pair, rule),
        rule=rule_id,
        model="architecture",
        prop=None,
        severity="medium",
        location=Location(ranked[0].source, line, line, None, pair[0]),
        related=tuple(_related(edge, pair) for edge in ranked[:RELATED_LIMIT]),
        measure=Measure("references", sum(edge.weight for edge in ranked), 0),
        message=f"The dependency of {_ends(ranked, pair)} {what}.",
    )


def _cycle(leaning: Unstable | None) -> str:
    """What is wrong with a dependency on a cycle, and whether it is the one to break."""
    if leaning is None:
        return "is part of a cycle"
    source, target = (side.instability or 0.0 for side in leaning.stability)
    return (
        f"is part of a cycle, and the one to break: {leaning.target} is less stable "
        f"(instability {target:.2f} against {source:.2f})"
    )


def _related(edge: Edge, pair: Pair) -> Location:
    """The module a dependency goes to; for a package import, the importing module."""
    if edge.kind == PACKAGE:
        line = min(source_line for source_line, _ in edge.lines)
        return Location(edge.source, line, line, None, pair[0])
    line = min((target for _, target in edge.lines if target), default=1)
    return Location(edge.target, line, line, None, pair[1])


def _ends(edges: list[Edge], pair: Pair) -> str:
    """What depends on what, and how much. Two modules of one component are named themselves:
    "src on src" says nothing."""
    references, (source, target) = sum(edge.weight for edge in edges), pair
    if edges[0].kind == PACKAGE:
        return (
            f"component {source} on package {target} (imported by {_plural(references, 'module')})"
        )
    counted = _plural(references, "reference")
    if len(edges) > 1:
        counted += f" in {len(edges)} module dependencies"
    if source != target:
        return f"component {source} on {target} ({counted})"
    return f"{edges[0].source} on {edges[0].target} ({counted} within component {source})"


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


# -- the view (SPEC §12.6) ----------------------------------------------------------------------


def dependencies_view(standing: Standing, area: Area, limit: int) -> dict[str, Any]:
    """The undesirable and cyclic module dependencies with an end in an area, with their
    components, call-site lines and the finding (`id`) each belongs to; and the unstable ones."""
    found = [(UNDESIRABLE, edge, rule) for edge, rule in standing.undesirable]
    found += [(CYCLIC, edge, rule) for edge, rule in standing.cyclic]
    entries = [
        (rule_id, edge, rule) for rule_id, edge, rule in found if area.holds_any(_paths(edge))
    ]
    shown = entries[: max(1, limit)]
    unstable = [
        item
        for item in standing.unstable
        if any(area.holds_any(_paths(edge)) for edge in item.edges)
    ]
    return {
        "total": len(entries),
        "truncated": len(entries) > len(shown),
        "dependencies": [_row(rule_id, edge, rule, standing) for rule_id, edge, rule in shown],
        "unstable": [stability.row(item) for item in unstable],
    }


def _paths(edge: Edge) -> tuple[str, ...]:
    """The modules at a dependency's ends; a package is not a path."""
    return (edge.source,) if edge.kind == PACKAGE else (edge.source, edge.target)


def _row(rule_id: str, edge: Edge, rule: Rule | None, standing: Standing) -> dict[str, Any]:
    pair = standing.pair(edge)
    return {
        "id": dependency_fingerprint(rule_id, pair, rule),
        "rule": rule_id,
        "configured_rule": None if rule is None else rule.label,
        "reason": None if rule is None else quoted(rule.reason),
        "source": edge.source,
        "target": edge.target,
        "source_component": pair[0],
        "target_component": pair[1],
        "external": edge.kind == PACKAGE,
        "less_stable_target": pair in standing.leaning,
        "references": edge.weight,
        "lines": sorted({line for line, _ in edge.lines}),
    }
