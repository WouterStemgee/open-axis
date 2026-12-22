"""The dependency graph between production modules (SPEC §9.2.1)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

CODE_CALL = "CODE_CALL"
INTERFACE_CALL = "INTERFACE_CALL"
DATA_ACCESS = "DATA_ACCESS"
GRAPH_EDGE_TYPES = (CODE_CALL, INTERFACE_CALL)
# A module's import of an external package, which only architecture rules read (SPEC §9.2.7): the
# edge's target is the package name, its weight 1. It is never part of `edges`.
PACKAGE = "PACKAGE"


@dataclass(frozen=True)
class Reference:
    """A statement in one module that refers to a definition in another.

    `type_only` marks a reference that is gone at run time: a TypeScript type, or a Python
    annotation that never runs (SPEC §9.1.4).
    """

    line: int
    target: str
    target_line: int | None = None
    type_only: bool = False


@dataclass
class Edge:
    """All references from one module to another of one type.

    Its weight is the number of referencing statements: the distinct lines of the source module that
    refer to the target. A manual edge from configuration has an explicit weight instead.
    `type_only_lines` are the source lines whose references to the target all compile away; they
    count in the weight but not in the target's fan-in.
    """

    source: str
    target: str
    kind: str = CODE_CALL
    lines: set[tuple[int, int]] = field(default_factory=set)
    manual_weight: int | None = None
    type_only_lines: set[int] = field(default_factory=set)
    _recorded: set[int] = field(default_factory=set, repr=False, compare=False)  # source lines

    @property
    def weight(self) -> int:
        if self.manual_weight is not None:
            return self.manual_weight
        return len({source_line for source_line, _ in self.lines})

    @property
    def coupling_weight(self) -> int:
        """The referencing statements that couple at run time: the weight without type-only ones."""
        return self.weight - len(self.type_only_lines)

    @property
    def manual(self) -> bool:
        return self.manual_weight is not None

    def record(self, reference: Reference) -> None:
        """Add a reference; a line is type-only while every reference on it is."""
        if not reference.type_only:
            self.type_only_lines.discard(reference.line)
        elif reference.line not in self._recorded:
            self.type_only_lines.add(reference.line)
        self._recorded.add(reference.line)
        self.lines.add((reference.line, reference.target_line or 0))

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "target": self.target,
            "type": self.kind,
            "references": self.weight,
            "weight": self.weight,
            "type_only_weight": len(self.type_only_lines),
            "manual": self.manual,
            "lines": [
                {"source": source, "target": target or None}
                for source, target in sorted(self.lines)
            ],
        }


@dataclass
class DependencyGraph:
    """Production modules, the edges between them, and their external dependencies.

    `modules` holds every production module whose language has a dependency resolver; `partial`
    holds the production modules whose language has none, which are measured as `partial`.
    `external_lines` gives, per module, the first line of an import of each external package that
    an import statement names (a package rule's finding points at it).
    """

    modules: dict[str, str] = field(default_factory=dict)
    edges: dict[tuple[str, str, str], Edge] = field(default_factory=dict)
    external: dict[str, set[str]] = field(default_factory=dict)
    external_lines: dict[str, dict[str, int]] = field(default_factory=dict)
    partial: dict[str, str] = field(default_factory=dict)

    def add(self, source: str, reference: Reference, kind: str = CODE_CALL) -> None:
        """Record a reference; references within a module are not dependencies."""
        if reference.target == source or reference.target not in self.modules:
            return
        key = (source, reference.target, kind)
        edge = self.edges.get(key)
        if edge is None:
            edge = self.edges[key] = Edge(source, reference.target, kind)
        edge.record(reference)

    def graph_edges(self) -> Iterable[Edge]:
        """The edges that count for coupling: `CODE_CALL` and `INTERFACE_CALL` (SPEC §9.2.4)."""
        return (edge for edge in self.edges.values() if edge.kind in GRAPH_EDGE_TYPES)

    def fan_in(self) -> dict[str, int]:
        """Statements in other production modules that refer to each module, leaving out those
        whose references compile away (SPEC §9.1.4)."""
        totals: dict[str, int] = dict.fromkeys(self.modules, 0)
        for edge in self.graph_edges():
            totals[edge.target] += edge.coupling_weight
        return totals

    def incoming(self) -> dict[str, list[Edge]]:
        result: dict[str, list[Edge]] = defaultdict(list)
        for edge in self.graph_edges():
            result[edge.target].append(edge)
        return result

    def outgoing(self) -> dict[str, list[Edge]]:
        result: dict[str, list[Edge]] = defaultdict(list)
        for edge in self.graph_edges():
            result[edge.source].append(edge)
        return result

    def package_edges(self) -> list[Edge]:
        """Every module's import of an external package, as an edge of kind `PACKAGE` to the
        package's name, at the first line that imports it (line 1 when no import names it)."""
        return [
            Edge(path, package, PACKAGE, {(self.external_lines.get(path, {}).get(package, 1), 0)})
            for path, packages in sorted(self.external.items())
            for package in sorted(packages)
        ]

    def to_dict(self) -> dict[str, Any]:
        return {
            "modules": [
                {"path": path, "language": language}
                for path, language in sorted(self.modules.items())
            ],
            "partial": [
                {"path": path, "language": language}
                for path, language in sorted(self.partial.items())
            ],
            "edges": [self.edges[key].to_dict() for key in sorted(self.edges)],
            "external": {
                path: sorted(packages)
                for path, packages in sorted(self.external.items())
                if packages
            },
        }
