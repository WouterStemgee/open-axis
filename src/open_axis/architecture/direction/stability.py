"""Dependency direction without configuration (SPEC §9.2.10, ADR 0031).

Every component gets Martin's instability, I = Ce / (Ca + Ce), counted in modules: Ca (afferent)
is the number of modules outside the component that depend on a module in it, Ce (efferent) the
number of modules outside it that its modules depend on. Abstractness, and with it the distance
from the main sequence, is not measured: it needs to know which types are abstract, which source
text alone does not say soundly in most of the languages Open Axis reads.

The Stable Dependencies Principle says a component should depend only on components at least as
stable as itself. `architecture/unstable-dependency` marks a dependency between two sibling
components (the two components just below the lowest common ancestor of its modules) whose
target is markedly less stable than its source.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass

from open_axis.core.findings import Finding, Location, Measure, fingerprint
from open_axis.dependencies.graph import DependencyGraph, Edge

UNSTABLE = "architecture/unstable-dependency"
# A target must be at least this much less stable than its source (on the 0-1 scale) to be
# reported: below it, the order of two components is within what a few imports change.
INSTABILITY_GAP = 0.4
# Fewer modules across a component's boundary (Ca + Ce) do not establish how stable it is.
STABILITY_EVIDENCE = 5
RELATED_LIMIT = 10
Chains = Mapping[str, list[str]]


@dataclass(frozen=True)
class Stability:
    """A component's afferent and efferent couplings, in modules."""

    afferent: int = 0
    efferent: int = 0

    @property
    def instability(self) -> float | None:
        total = self.afferent + self.efferent
        return self.efferent / total if total else None

    @property
    def evident(self) -> bool:
        return self.afferent + self.efferent >= STABILITY_EVIDENCE

    def to_dict(self) -> dict[str, float | int | None]:
        value = self.instability
        return {
            "afferent": self.afferent,
            "efferent": self.efferent,
            "instability": None if value is None else round(value, 2),
        }


def shared_prefix(first: list[str], second: list[str]) -> int:
    """The number of leading components two chains share."""
    count = 0
    for left, right in zip(first, second, strict=False):
        if left != right:
            break
        count += 1
    return count


def stabilities(graph: DependencyGraph, chains: Chains) -> dict[str, Stability]:
    """The stability of every component that holds a module of the graph."""
    afferent: dict[str, set[str]] = defaultdict(set)
    efferent: dict[str, set[str]] = defaultdict(set)
    for edge, source, target in _placed(graph, chains):
        common = shared_prefix(source, target)
        for component in source[common:]:
            efferent[component].add(edge.target)
        for component in target[common:]:
            afferent[component].add(edge.source)
    names = sorted({name for chain in chains.values() for name in chain})
    return {name: Stability(len(afferent[name]), len(efferent[name])) for name in names}


def _placed(graph: DependencyGraph, chains: Chains) -> list[tuple[Edge, list[str], list[str]]]:
    """The graph's dependencies, in order, with the component chains of both ends."""
    edges = sorted(graph.graph_edges(), key=lambda edge: (edge.source, edge.target))
    return [
        (edge, chains[edge.source], chains[edge.target])
        for edge in edges
        if edge.source in chains and edge.target in chains
    ]


def siblings(source: list[str], target: list[str]) -> tuple[str, str] | None:
    """The two components just below the lowest common ancestor of two modules, or ``None``
    when one module sits in an ancestor of the other's component."""
    common = shared_prefix(source, target)
    if len(source) > common and len(target) > common:
        return source[common], target[common]
    return None


@dataclass(frozen=True)
class Unstable:
    """A dependency of a component on a markedly less stable sibling."""

    source: str
    target: str
    stability: tuple[Stability, Stability]
    edges: tuple[Edge, ...]

    @property
    def gap(self) -> float:
        return (self.stability[1].instability or 0.0) - (self.stability[0].instability or 0.0)


def unstable_dependencies(graph: DependencyGraph, chains: Chains) -> list[Unstable]:
    """Dependencies between sibling components on a markedly less stable target."""
    known = stabilities(graph, chains)
    found = (
        Unstable(source, target, (known[source], known[target]), tuple(edges))
        for (source, target), edges in sorted(_sibling_pairs(graph, chains).items())
    )
    return [item for item in found if _marked(item)]


def _sibling_pairs(graph: DependencyGraph, chains: Chains) -> dict[tuple[str, str], list[Edge]]:
    pairs: dict[tuple[str, str], list[Edge]] = defaultdict(list)
    for edge, source, target in _placed(graph, chains):
        pair = siblings(source, target)
        if pair is not None:
            pairs[pair].append(edge)
    return pairs


def _marked(item: Unstable) -> bool:
    evident = item.stability[0].evident and item.stability[1].evident
    return evident and item.gap >= INSTABILITY_GAP


def findings(graph: DependencyGraph, chains: Chains) -> list[Finding]:
    """One `architecture/unstable-dependency` finding per marked pair of components."""
    return [_finding(item) for item in unstable_dependencies(graph, chains)]


def _finding(item: Unstable) -> Finding:
    ranked = sorted(item.edges, key=lambda edge: (-edge.weight, edge.source, edge.target))
    line = min((source_line for source_line, _ in ranked[0].lines), default=1)
    return Finding(
        fingerprint=fingerprint(UNSTABLE, item.source, item.target),
        rule=UNSTABLE,
        model="architecture",
        prop=None,
        severity="low",
        location=Location(ranked[0].source, line, line, None, item.source),
        related=tuple(_target(edge, item.target) for edge in ranked[:RELATED_LIMIT]),
        measure=Measure("instability_gap", round(item.gap, 2), INSTABILITY_GAP),
        message=message(item),
    )


def _target(edge: Edge, component: str) -> Location:
    lines = [target for _, target in edge.lines if target]
    line = min(lines) if lines else 1
    return Location(edge.target, line, line, None, component)


def message(item: Unstable) -> str:
    source, target = item.stability
    references = sum(edge.weight for edge in item.edges)
    return (
        f"Component {item.source} (instability {_shown(source)}) depends on {item.target} "
        f"(instability {_shown(target)}), which is less stable: {references} references in "
        f"{len(item.edges)} module dependencies. Changes to {item.target} reach {item.source} "
        "(Stable Dependencies Principle)."
    )


def _shown(stability: Stability) -> str:
    return f"{stability.instability or 0.0:.2f}, Ca {stability.afferent}, Ce {stability.efferent}"


def unstable_view(graph: DependencyGraph, chains: Chains, path: str | None) -> dict[str, object]:
    """The unstable dependencies with a component at or below a path, for `architecture
    findings` and `architecture_get_findings`."""
    prefix = (path or "").strip("/").removeprefix("./")
    prefix = "" if prefix == "." else prefix
    found = [item for item in unstable_dependencies(graph, chains) if _below(item, prefix)]
    return {"unstable": [_entry(item) for item in found]}


def _below(item: Unstable, prefix: str) -> bool:
    """Whether a pair has a component at or below a path; any pair for the root."""
    names = (item.source, item.target)
    return not prefix or any(name == prefix or name.startswith(f"{prefix}/") for name in names)


def _entry(item: Unstable) -> dict[str, object]:
    return {
        "source": item.source,
        "target": item.target,
        "source_stability": item.stability[0].to_dict(),
        "target_stability": item.stability[1].to_dict(),
        "references": sum(edge.weight for edge in item.edges),
        "modules": sorted({edge.source for edge in item.edges}),
    }
