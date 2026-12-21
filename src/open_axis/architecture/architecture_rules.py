"""Intended architecture: rules, layers and cycles between components (SPEC §9.2.7, §10.2).

Rules come from `architecture.rules` and `architecture.layers`. A rule's `from` and `to` regular
expressions are matched against repository-relative module paths, its `from_role` and `to_role`
against file roles (SPEC §9.2.9), and its `to_package` against the names of the external packages
a module imports. A finding is raised per pair of top-level components (or component and package)
and rule; its related locations list the module dependencies behind it.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from open_axis.core.config import ConfigError
from open_axis.core.findings import Finding, Location, Measure, fingerprint
from open_axis.dependencies.graph import CODE_CALL, PACKAGE, DependencyGraph, Edge
from open_axis.maintainability.components import communication_lines, lines_on_cycles

UNDESIRABLE = "architecture/undesirable-dependency"
CYCLIC = "architecture/cyclic-dependency"
RELATED_LIMIT = 10

RoleOf = Callable[[str], str | None]


def no_role(_path: str) -> str | None:
    """The role lookup of rules not bound to a snapshot: no file has a role."""
    return None


@dataclass(frozen=True)
class End:
    """One end of a rule: a module path pattern, a file role, or both, which must all hold."""

    path: re.Pattern[str] | None = None
    role: str | None = None

    def matches(self, module: str, role_of: RoleOf) -> bool:
        if self.path is not None and not self.path.search(module):
            return False
        return self.role is None or role_of(module) == self.role


@dataclass(frozen=True)
class Rule:
    """A forbidden dependency: modules matching `source` must not depend on modules matching
    `target` (also the other way round when `bidirectional`), or, with `package`, must not import
    an external package whose name it matches. `role_of` gives the file roles that the ends'
    roles are matched against (see `bind`)."""

    source: End
    target: End | None = None
    package: re.Pattern[str] | None = None
    kind: str = CODE_CALL
    bidirectional: bool = False
    label: str = ""
    role_of: RoleOf = field(default=no_role, compare=False, repr=False)

    def forbids(self, edge: Edge) -> bool:
        if edge.kind == PACKAGE:
            return self._forbids_package(edge)
        if edge.kind != self.kind:
            return False
        return self._matches(edge.source, edge.target) or (
            self.bidirectional and self._matches(edge.target, edge.source)
        )

    def _forbids_package(self, edge: Edge) -> bool:
        if self.package is None or not self.package.search(edge.target):
            return False
        return self.source.matches(edge.source, self.role_of)

    def _matches(self, source: str, target: str) -> bool:
        return (
            self.target is not None
            and self.source.matches(source, self.role_of)
            and self.target.matches(target, self.role_of)
        )


def bind(rules: Iterable[Rule], role_of: RoleOf) -> list[Rule]:
    """The rules with the file roles of one version of the repository."""
    return [replace(rule, role_of=role_of) for rule in rules]


def rules_from(entries: Iterable[Mapping[str, Any]], layers: Iterable[str]) -> list[Rule]:
    """Rules from configuration; layers become rules against depending on a higher layer.
    Role names are checked when the configuration is loaded (SPEC §14)."""
    rules = [_Entry(index, entry).rule() for index, entry in enumerate(entries)]
    patterns = [_compile(layer, f"architecture.layers[{n}]") for n, layer in enumerate(layers)]
    for lower_index, lower in enumerate(patterns):
        for upper_index, upper in enumerate(patterns[:lower_index]):
            label = f"layer {lower_index + 1} may not depend on layer {upper_index + 1}"
            rules.append(Rule(End(lower), End(upper), label=label))
    return rules


@dataclass(frozen=True)
class _Entry:
    """One entry of `architecture.rules`, at its index (from 0)."""

    index: int
    values: Mapping[str, Any]  # Any: values read from TOML

    @property
    def where(self) -> str:
        return f"architecture.rules[{self.index}]"

    def rule(self) -> Rule:
        source, target, package = self.end("from"), self.end("to"), self.pattern("to_package")
        if source is None or (target is None) == (package is None):
            raise ConfigError(
                f"{self.where}: needs `from` or `from_role`, and either `to` or `to_role` or "
                "`to_package`"
            )
        bidirectional = self.bidirectional(package is not None)
        label = f"architecture rule {self.index + 1}"
        return Rule(source, target, package, self.kind(), bidirectional, label)

    def end(self, side: str) -> End | None:
        """The end a path key (`from`, `to`) and its role key describe, if either is set."""
        path, role = self.pattern(side), self.values.get(f"{side}_role")
        if role is not None and not isinstance(role, str):
            raise ConfigError(f"{self.where}.{side}_role: expected a role name")
        return None if path is None and role is None else End(path, role)

    def pattern(self, key: str) -> re.Pattern[str] | None:
        value = self.values.get(key)
        if value is None:
            return None
        if not isinstance(value, str):
            raise ConfigError(f"{self.where}.{key}: expected a regular expression")
        return _compile(value, f"{self.where}.{key}")

    def kind(self) -> str:
        kind = self.values.get("type", CODE_CALL)
        if kind != CODE_CALL:
            raise ConfigError(
                f"{self.where}: dependency type {kind!r} is not measured yet; rules apply to "
                f"{CODE_CALL}"
            )
        return CODE_CALL

    def bidirectional(self, on_package: bool) -> bool:
        value = self.values.get("bidirectional", False)
        if not isinstance(value, bool) or (value and on_package):
            raise ConfigError(
                f"{self.where}: bidirectional must be true or false (false with to_package)"
            )
        return value


def _compile(pattern: str, where: str) -> re.Pattern[str]:
    try:
        return re.compile(pattern)
    except re.error as error:
        raise ConfigError(f"{where}: invalid regular expression {pattern!r}: {error}") from error


def target_component(edge: Edge, component_of: Callable[[str], str]) -> str:
    """The component an edge goes to; for an external package, the package name."""
    return edge.target if edge.kind == PACKAGE else component_of(edge.target)


def violations(graph: DependencyGraph, rules: list[Rule]) -> list[tuple[Edge, Rule]]:
    """Every module dependency and package import that a rule forbids, with the first rule that
    forbids it."""
    edges = sorted(graph.edges.values(), key=lambda edge: (edge.source, edge.target))
    if any(rule.package is not None for rule in rules):
        edges += graph.package_edges()
    found = [(edge, _first_forbidding(rules, edge)) for edge in edges]
    return [(edge, rule) for edge, rule in found if rule is not None]


def _first_forbidding(rules: list[Rule], edge: Edge) -> Rule | None:
    return next((rule for rule in rules if rule.forbids(edge)), None)


def cyclic_edges(graph: DependencyGraph, component_of: Callable[[str], str]) -> list[Edge]:
    """Module dependencies on a cycle between top-level components."""
    on_cycle = set(lines_on_cycles(communication_lines(graph, component_of)))
    return [
        edge
        for edge in sorted(graph.graph_edges(), key=lambda edge: (edge.source, edge.target))
        if (component_of(edge.source), component_of(edge.target)) in on_cycle
    ]


def findings(
    graph: DependencyGraph, rules: list[Rule], component_of: Callable[[str], str]
) -> list[Finding]:
    """Undesirable and cyclic dependencies, one finding per rule and component pair."""
    undesirable = [(edge, rule.label) for edge, rule in violations(graph, rules)]
    cyclic = [(edge, "") for edge in cyclic_edges(graph, component_of)]
    return [
        *_grouped(UNDESIRABLE, undesirable, component_of),
        *_grouped(CYCLIC, cyclic, component_of),
    ]


def _grouped(
    rule_id: str, edges: list[tuple[Edge, str]], component_of: Callable[[str], str]
) -> list[Finding]:
    groups: dict[tuple[str, str], list[Edge]] = defaultdict(list)
    labels: dict[tuple[str, str], str] = {}
    for edge, label in edges:
        key = (component_of(edge.source), target_component(edge, component_of))
        groups[key].append(edge)
        labels.setdefault(key, label)
    return [
        edge_finding(rule_id, source, target, group, label=labels[(source, target)])
        for (source, target), group in sorted(groups.items())
    ]


def edge_finding(
    rule_id: str, source: str, target: str, edges: list[Edge], *, label: str = ""
) -> Finding:
    """A finding for the dependencies from component `source` to component (or external package)
    `target`."""
    ranked = sorted(edges, key=lambda edge: (-edge.weight, edge.source, edge.target))
    heaviest = ranked[0]
    line = min((source_line for source_line, _ in heaviest.lines), default=1)
    references = sum(edge.weight for edge in edges)
    what = "matches an undesirable dependency" if rule_id == UNDESIRABLE else "is part of a cycle"
    detail = f" ({label})" if label else ""
    return Finding(
        fingerprint=fingerprint(rule_id, source, target),
        rule=rule_id,
        model="architecture",
        prop=None,
        severity="medium",
        location=Location(heaviest.source, line, line, None, source),
        related=tuple(_related(edge, (source, target)) for edge in ranked[:RELATED_LIMIT]),
        measure=Measure("references", references, 0),
        message=(
            f"The dependency of component {source} on {_counted(ranked, target)} {what}{detail}."
        ),
    )


def _related(edge: Edge, components: tuple[str, str]) -> Location:
    """The module a dependency goes to; for a package import, the importing module."""
    if edge.kind == PACKAGE:
        line = min(source_line for source_line, _ in edge.lines)
        return Location(edge.source, line, line, None, components[0])
    return Location(edge.target, _target_line(edge), _target_line(edge), None, components[1])


def _counted(edges: list[Edge], target: str) -> str:
    references = sum(edge.weight for edge in edges)
    if edges[0].kind == PACKAGE:
        return f"package {target} (imported by {references} module{'s' if references > 1 else ''})"
    return f"{target} ({references} references in {len(edges)} module dependencies)"


def _target_line(edge: Edge) -> int:
    lines = [target for _, target in edge.lines if target]
    return min(lines) if lines else 1


FINDINGS_LIMIT = 25


def findings_view(
    graph: DependencyGraph,
    rules: list[Rule],
    component_of: Callable[[str], str],
    *,
    path: str | None = None,
    limit: int = FINDINGS_LIMIT,
) -> dict[str, Any]:
    """Undesirable and cyclic module dependencies with their components and call-site lines,
    optionally only those with an end in `path` (SPEC §12.6)."""
    entries = [(UNDESIRABLE, edge) for edge, _ in violations(graph, rules)]
    entries += [(CYCLIC, edge) for edge in cyclic_edges(graph, component_of)]
    if path and path.strip("/") not in ("", "."):
        prefix = path.strip("/").removeprefix("./")
        entries = [(rule, edge) for rule, edge in entries if _below(edge, prefix)]
    shown = [_entry(entry, component_of) for entry in entries[: max(1, limit)]]
    return {
        "total": len(entries),
        "truncated": len(entries) > len(shown),
        "dependencies": shown,
        "rules": len(rules),
        **({"note": UNCHECKED} if not rules else {}),
    }


def _below(edge: Edge, prefix: str) -> bool:
    """Whether a dependency has an end at or below a path; a package is not a path."""
    ends = (edge.source,) if edge.kind == PACKAGE else (edge.source, edge.target)
    return any(end == prefix or end.startswith(f"{prefix}/") for end in ends)


def _entry(entry: tuple[str, Edge], component_of: Callable[[str], str]) -> dict[str, Any]:
    rule, edge = entry
    return {
        "rule": rule,
        "source": edge.source,
        "target": edge.target,
        "source_component": component_of(edge.source),
        "target_component": target_component(edge, component_of),
        "external": edge.kind == PACKAGE,
        "references": edge.weight,
        "lines": sorted({line for line, _ in edge.lines}),
    }


UNCHECKED = (
    "no architecture.rules or architecture.layers configured: dependency direction is not "
    "checked, only cycles between top-level components"
)
