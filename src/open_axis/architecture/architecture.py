"""The architecture model: components, their properties and ratings (SPEC §9.2.2-§9.2.6).

Every directory that holds production modules with dependency support is a component, and
components nest; configuration can flatten directories, define components and group them
(`layout`). A component's own properties are measured on the component as a whole. Its rating per
property is the mean of its own rating and its internal rating, applied bottom-up: the internal
rating weighs each subcomponent's rating by its LOC, and the component's own rating by the LOC of
the files directly in it, which no subcomponent describes. A pass-through component, with no
files of its own and one subcomponent, takes that subcomponent's ratings. Sub-characteristic,
architecture and structure ratings follow from those.
"""

from __future__ import annotations

import posixpath
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

from open_axis.architecture.direction.stability import Stability, shared_prefix, stabilities
from open_axis.architecture.history import Commit
from open_axis.core.layout import DEFINED, DIRECTORY, GROUP, ROOT, Layout, tree
from open_axis.core.model import Model
from open_axis.core.rating import PERCENT, geometric_mean, mean
from open_axis.datastores import DataCoupling
from open_axis.dependencies.graph import DependencyGraph

GRAPH_PROPERTIES = (
    "code_breakdown",
    "component_coupling",
    "component_adjacency",
    "component_cohesion",
    "communication_centralization",
)
PROCESS_PROPERTIES = ("bounded_evolution", "knowledge_distribution", "component_freshness")
PROPERTIES = (*GRAPH_PROPERTIES, "data_coupling", *PROCESS_PROPERTIES)
SIGNIFICANT_SHARE = 0.05  # an author with at least 5% of a component's changed lines counts
KLOC = 1000
MONTHS_PER_YEAR = 12


@dataclass
class Component:
    """A directory with production modules (or a defined component or group), and what is
    measured on it."""

    path: str  # the directory, or the name of a defined component or group
    files: list[str] = field(default_factory=list)  # modules directly in the component
    children: set[str] = field(default_factory=set)
    loc: int = 0
    utility: bool = False
    kind: str = DIRECTORY
    level: int = 0  # how deep in the tree: 0 for a root
    values: dict[str, float | None] = field(default_factory=dict)
    own: dict[str, float] = field(default_factory=dict)  # ratings of the component as a whole
    ratings: dict[str, float] = field(default_factory=dict)  # with subcomponents taken in
    sub_characteristics: dict[str, float] = field(default_factory=dict)
    architecture: float | None = None
    structure: float | None = None
    # Changed lines per opaque author key in the history period, kept in memory only.
    authors: dict[str, int] = field(default_factory=dict)
    stability: Stability = field(default_factory=Stability)  # report-only (SPEC §9.2.10)


@dataclass(frozen=True)
class DataStore:
    """A data store with its entities, how many are accessed, and its data coupling."""

    name: str
    entities: int
    accessed: int
    data_coupling: float | None
    rating: float | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "entities": self.entities,
            "accessed": self.accessed,
            "data_coupling": self.data_coupling,
            "rating": self.rating,
        }


@dataclass(frozen=True)
class ArchitectureResult:
    """Components by path, the source roots, the module chains, the system rating and the data
    stores."""

    components: dict[str, Component]
    roots: tuple[str, ...]
    chains: dict[str, list[str]]
    system: float | None
    process_metrics: bool
    data_stores: tuple[DataStore, ...] = ()
    loose_file_limit: int | None = None  # the code-breakdown guideline, in loose files

    def top_level(self) -> list[Component]:
        """The children of the source roots' components (a root without children stands in)."""
        result = []
        for root in self.roots:
            component = self.components.get(root)
            if component is not None:
                children = [self.components[child] for child in sorted(component.children)]
                result += children or [component]
        return result

    def worst(self, min_share: float, count: int) -> list[Component]:
        """Components ranked by structure rating, leaving out small ones (SPEC §9.2.6)."""
        total = sum(self.components[root].loc for root in self.roots if root in self.components)
        candidates = [
            component
            for component in self.components.values()
            if component.structure is not None and component.loc >= min_share * total
        ]
        candidates.sort(key=lambda component: (component.structure or 0.0, component.path))
        return candidates[:count]

    def utilities(self) -> list[str]:
        """The outermost components with the utility role: edges to them are not coupling."""
        inside = {
            child
            for component in self.components.values()
            if component.utility
            for child in component.children
        }
        return sorted(
            path
            for path, component in self.components.items()
            if component.utility and path not in inside
        )

    def flat(self) -> list[Component]:
        """Directories with more loose files than the code-breakdown guideline, most first."""
        if self.loose_file_limit is None:
            return []
        limit = self.loose_file_limit
        found = [
            component
            for component in self.components.values()
            if component.kind == DIRECTORY and len(component.files) > limit
        ]
        return sorted(found, key=lambda component: (-len(component.files), component.path))


# -- the component tree ------------------------------------------------------------------------


def _components(
    loc: Mapping[str, int], layout: Layout, utility: list[re.Pattern[str]]
) -> tuple[dict[str, Component], dict[str, list[str]]]:
    components: dict[str, Component] = {}
    placed = tree(layout, loc)
    module_chains = placed.chains
    for module, path_chain in module_chains.items():
        for level, name in enumerate(path_chain):
            if name not in components:
                components[name] = Component(name, kind=placed.kind_of(name), level=level)
            components[name].loc += loc[module]
        for parent, child in pairwise(path_chain):
            components[parent].children.add(child)
        components[path_chain[-1]].files.append(module)
    for path_chain in module_chains.values():
        _mark_utility(components, path_chain, utility)
    return components, module_chains


def _mark_utility(
    components: Mapping[str, Component], path_chain: list[str], utility: list[re.Pattern[str]]
) -> None:
    """A component is a utility when its path below the source root (its name, for a defined
    component) matches a utility pattern, or when an ancestor is a utility. Source roots and
    groups never are (SPEC §9.2.2)."""
    root = path_chain[0]
    inherited = False
    for name in path_chain[1:]:
        if components[name].kind == GROUP:
            continue
        relative = name if root == ROOT else name[len(root) + 1 :]
        inherited = inherited or any(pattern.search(relative) for pattern in utility)
        components[name].utility = inherited


# -- graph properties (SPEC §9.2.4) ------------------------------------------------------------


@dataclass
class _Traffic:
    internal: int = 0
    external: int = 0  # all edges across the boundary
    coupled: int = 0  # edges across the boundary, except those with a utility component
    neighbours: set[str] = field(default_factory=set)
    communicating: set[str] = field(default_factory=set)  # own modules with an external edge


def module_weights(graph: DependencyGraph) -> dict[tuple[str, str], int]:
    """Weights of `CODE_CALL` and `INTERFACE_CALL` dependencies per module pair."""
    weights: dict[tuple[str, str], int] = defaultdict(int)
    for edge in graph.graph_edges():
        weights[(edge.source, edge.target)] += edge.weight
    return dict(weights)


@dataclass(frozen=True)
class _Side:
    """One end of a module dependency, seen from that end."""

    module: str
    chain: list[str]
    other: list[str]  # the chain of the other end
    shared: int  # leading components the two chains share
    weight: int


def _traffic(
    weights: Mapping[tuple[str, str], int],
    chains: Mapping[str, list[str]],
    components: Mapping[str, Component],
) -> dict[str, _Traffic]:
    traffic: dict[str, _Traffic] = defaultdict(_Traffic)
    for (source, target), weight in weights.items():
        shared = shared_prefix(chains[source], chains[target])
        for component in chains[source][:shared]:
            traffic[component].internal += weight
        for inside, outside in ((source, target), (target, source)):
            side = _Side(inside, chains[inside], chains[outside], shared, weight)
            _cross(traffic, components, side)
    return traffic


def _cross(traffic: dict[str, _Traffic], components: Mapping[str, Component], side: _Side) -> None:
    """Record an edge for each component that contains this end but not the other one. Edges
    with a utility component count for cohesion and centralization, not for coupling or adjacency
    (SPEC §9.2.2)."""
    to_utility = components[side.other[-1]].utility
    # The far component: the other end's component just below the lowest common ancestor. When
    # the other module sits directly in that ancestor, the far end is an ancestor: no neighbour.
    far = side.other[side.shared] if len(side.other) > side.shared else None
    for component in side.chain[side.shared :]:
        record = traffic[component]
        record.external += side.weight
        record.communicating.add(side.module)
        if not to_utility:
            record.coupled += side.weight
            if far is not None:
                record.neighbours.add(far)


def _graph_values(
    component: Component, record: _Traffic, loc: Mapping[str, int]
) -> dict[str, float | None]:
    total = record.internal + record.external
    quiet = component.loc - sum(loc.get(module, 0) for module in record.communicating)
    return {
        "code_breakdown": None if component.kind == DEFINED else float(len(component.files)),
        "component_coupling": None if component.utility else float(record.coupled),
        "component_adjacency": None if component.utility else float(len(record.neighbours)),
        "component_cohesion": PERCENT * record.internal / total if total else None,
        "communication_centralization": PERCENT * quiet / component.loc if component.loc else None,
    }


# -- process properties (SPEC §9.2.5) ----------------------------------------------------------


def _process_values(
    components: Mapping[str, Component],
    chains: Mapping[str, list[str]],
    commits: list[Commit],
    months: int,
) -> dict[str, dict[str, float | None]]:
    """Process properties of every component in one pass over the history (SPEC §9.2.4).

    A component without commits in the period has freshness 0 and knowledge distribution 0;
    its bounded evolution is not measured.
    """
    own: dict[str, int] = defaultdict(int)
    crossing: dict[str, int] = defaultdict(int)
    lines: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for commit in commits:
        touched = [file for file in commit.files if file in chains]
        inside: dict[str, int] = defaultdict(int)
        for file in touched:
            for component in chains[file]:
                inside[component] += 1
                lines[component][commit.author] += commit.files[file]
        for component, count in inside.items():
            own[component] += 1
            crossing[component] += count < len(touched)
    for path, measured in components.items():
        measured.authors = dict(lines[path])
    return {
        path: _process_of(component.loc, own[path], crossing[path], lines[path], months=months)
        for path, component in components.items()
    }


def _process_of(
    loc: int, own: int, crossing: int, authors: Mapping[str, int], *, months: int
) -> dict[str, float | None]:
    if not loc:
        return dict.fromkeys(PROCESS_PROPERTIES)
    changed = sum(authors.values())
    threshold = SIGNIFICANT_SHARE * changed
    significant = sum(1 for count in authors.values() if changed and count >= threshold)
    return {
        "bounded_evolution": PERCENT * crossing / own if own else None,
        "knowledge_distribution": significant / (loc / KLOC),
        "component_freshness": PERCENT * changed * MONTHS_PER_YEAR / months / loc,
    }


# -- ratings (SPEC §9.2.6) ---------------------------------------------------------------------


def _rate(component: Component, model: Model, components: Mapping[str, Component]) -> None:
    component.own = _own_ratings(component, model)
    _take_in(component, [components[child] for child in sorted(component.children)])
    component.sub_characteristics = _sub_characteristics(component.ratings, model)
    component.architecture = geometric_mean(list(component.sub_characteristics.values()))
    component.structure = geometric_mean(_present(component.ratings, GRAPH_PROPERTIES))


def _own_ratings(component: Component, model: Model) -> dict[str, float]:
    """The component rated as a whole, on the properties the model has limits for."""
    return {
        prop: model.rate_architecture(prop, value)
        for prop, value in component.values.items()
        if value is not None and prop in model.architecture_limits
    }


def _take_in(component: Component, children: list[Component]) -> None:
    """Per property, the mean of the component's own rating and its internal rating. A
    pass-through component, with no files of its own and one subcomponent, holds the same code
    as that subcomponent and takes its ratings as they are (ADR 0021)."""
    if not component.files and len(children) == 1:
        component.ratings.update(children[0].ratings)
        return
    loose = component.loc - sum(child.loc for child in children)
    for prop in PROPERTIES:
        own = component.own.get(prop)
        parts = (own, _internal(children, prop, (own, loose)))
        rating = mean([value for value in parts if value is not None])
        if rating is not None:
            component.ratings[prop] = rating


def _internal(
    children: list[Component], prop: str, loose: tuple[float | None, int]
) -> float | None:
    """The children's ratings weighted by their LOC, and the component's own rating weighted by
    the LOC of its loose files: the files directly in it, which no child describes."""
    pairs = [(child.ratings[prop], child.loc) for child in children if prop in child.ratings]
    own, weight = loose
    return _weighted(pairs if own is None else [*pairs, (own, weight)])


def _sub_characteristics(ratings: Mapping[str, float], model: Model) -> dict[str, float]:
    return {
        name: rating
        for name, members in model.architecture_sub_characteristics.items()
        if (rating := mean(_present(ratings, members))) is not None
    }


def _present(ratings: Mapping[str, float], props: Iterable[str]) -> list[float]:
    return [ratings[prop] for prop in props if prop in ratings]


def _weighted(pairs: list[tuple[float, int]]) -> float | None:
    total = sum(weight for _, weight in pairs)
    return sum(value * weight for value, weight in pairs) / total if total else None


def _bottom_up(components: Mapping[str, Component]) -> list[Component]:
    """Children before parents: deepest first (roots have level 0)."""
    return sorted(components.values(), key=lambda component: (-component.level, component.path))


@dataclass(frozen=True)
class Evidence:
    """What the model is measured from besides the dependency graph: the commits of the history
    period and who accesses which data entities."""

    commits: list[Commit] | None = None
    data: DataCoupling | None = None


@dataclass(frozen=True)
class Settings:
    """The architecture configuration a run needs."""

    layout: Layout = field(default_factory=Layout)
    utility: tuple[str, ...] = ()
    process_metrics: bool = True
    history_months: int = 12


def analyse(
    graph: DependencyGraph,
    loc: Mapping[str, int],
    model: Model,
    settings: Settings,
    *,
    evidence: Evidence | None = None,
) -> ArchitectureResult:
    """Measure and rate every component (SPEC §9.2.4-§9.2.6). Without commits, the process
    properties are not measured; without data access, data coupling is not."""
    evidence = evidence or Evidence()
    utility = [re.compile(pattern) for pattern in settings.utility]
    modules = {path: loc.get(path, 0) for path in graph.modules}
    components, module_chains = _components(modules, settings.layout, utility)
    process = settings.process_metrics and evidence.commits is not None
    values = _values(
        (graph, modules), (components, module_chains), evidence, settings if process else None
    )
    measured = stabilities(graph, module_chains)
    for component in components.values():
        component.values = values[component.path]
        component.stability = measured.get(component.path, Stability())
    for component in _bottom_up(components):
        _rate(component, model, components)
    roots = _roots(components, settings.layout.tree_roots)
    system = _weighted(
        [
            (rating, components[root].loc)
            for root in roots
            if (rating := components[root].architecture) is not None
        ]
    )
    stores = _data_stores(evidence.data, model) if evidence.data is not None else ()
    limit = int(model.architecture_limits["code_breakdown"][0])
    return ArchitectureResult(components, roots, module_chains, system, process, stores, limit)


def _values(
    measured: tuple[DependencyGraph, dict[str, int]],
    tree: tuple[dict[str, Component], dict[str, list[str]]],
    evidence: Evidence,
    history_settings: Settings | None,
) -> dict[str, dict[str, float | None]]:
    """Every property value of every component: the graph properties, data coupling, and the
    process properties when `history_settings` is given."""
    (graph, modules), (components, chains) = measured, tree
    traffic = _traffic(module_weights(graph), chains, components)
    coupling = _data_values(chains, evidence.data) if evidence.data is not None else {}
    history = (
        _process_values(components, chains, evidence.commits, history_settings.history_months)
        if history_settings is not None and evidence.commits is not None
        else {}
    )
    return {
        path: _graph_values(component, traffic[path], modules)
        | {"data_coupling": coupling.get(path)}
        | history.get(path, {})
        for path, component in components.items()
    }


def _roots(components: Mapping[str, Component], roots: tuple[str, ...]) -> tuple[str, ...]:
    """The source roots that are components of the tree; the repository root otherwise."""
    found = tuple(root for root in roots if root in components and components[root].level == 0)
    return found or ((ROOT,) if ROOT in components else ())


def _data_values(chains: Mapping[str, list[str]], data: DataCoupling) -> dict[str, float | None]:
    """Each component's data coupling: the average number of top-level components accessing
    the entities its modules access (SPEC §9.2.4)."""
    entities: dict[str, set[str]] = defaultdict(set)
    for module, path_chain in chains.items():
        for component in path_chain:
            entities[component] |= data.accessed_by.get(module, set())
    return {component: data.of(accessed) for component, accessed in entities.items()}


def _data_stores(data: DataCoupling, model: Model) -> tuple[DataStore, ...]:
    """Every data store with its entities, accessed entities and rated data coupling."""
    accessed: dict[str, int] = defaultdict(int)
    for entity in data.users:
        accessed[data.store_of[entity]] += 1
    stores = []
    for name, count in data.declared.items():
        value = data.stores.get(name)
        rating = None if value is None else model.rate_architecture("data_coupling", value)
        stores.append(DataStore(name, count, accessed[name], value, rating))
    return tuple(stores)


class PathNotFoundError(ValueError):
    """A path that holds no production module with dependency support."""


def _normalised(path: str | None) -> str:
    return posixpath.normpath(path).removeprefix("./") if path else ROOT


def modules_under(result: ArchitectureResult, path: str | None) -> set[str]:
    """The modules at or below a file or directory path, or in a defined component or group
    (all of them for `.`)."""
    prefix = _normalised(path)
    if prefix == ROOT:
        return set(result.chains)
    named = result.components.get(prefix)
    if named is not None and named.kind != DIRECTORY:
        return {module for module, chain in result.chains.items() if prefix in chain}
    return {
        module for module in result.chains if module == prefix or module.startswith(f"{prefix}/")
    }


def component_at(result: ArchitectureResult, path: str) -> Component | None:
    """The component for a directory path (`.` or empty for the repository root)."""
    return result.components.get(_normalised(path))


def _children_at(result: ArchitectureResult, path: str) -> list[Component]:
    """A component's children; for a directory that is no component (for example a directory
    above the source roots), the outermost components below it."""
    parent = component_at(result, path)
    if parent is not None:
        return _children_or_itself(result, parent)
    found = _outermost_below(result, _normalised(path))
    if not found:
        raise PathNotFoundError(_not_found(result, path))
    return [result.components[name] for name in sorted(found)]


def _children_or_itself(result: ArchitectureResult, parent: Component) -> list[Component]:
    return [result.components[child] for child in sorted(parent.children)] or [parent]


def _outermost_below(result: ArchitectureResult, prefix: str) -> set[str]:
    """For each module below a directory, the outermost of its components within it."""
    found = (_outermost(result.chains[module], prefix) for module in modules_under(result, prefix))
    return {name for name in found if name is not None}


def _outermost(chain: list[str], prefix: str) -> str | None:
    return next((name for name in chain if name == prefix or name.startswith(f"{prefix}/")), None)


def _not_found(result: ArchitectureResult, path: str) -> str:
    if any(component.kind == DEFINED for component in result.components.values()):
        return f"{path}: not a component; architecture.components defines them, so name one"
    return f"{path}: no production module with dependency support here"


def internal_view(
    result: ArchitectureResult, graph: DependencyGraph, path: str | None
) -> dict[str, Any]:
    """The children of a component, their LOC, and the dependencies among them (SPEC §12.6)."""
    children = view_children(result, path)
    lines = sibling_lines(result, children, graph)
    return {
        "components": [_row(child) for child in children],
        "dependencies": [
            {"source": source, "target": target, "count": count}
            for (source, target), count in sorted(lines.items())
        ],
    }


def _row(component: Component) -> dict[str, Any]:
    return {
        "path": component.path,
        "kind": component.kind,
        "loc": component.loc,
        "utility": component.utility,
        "stability": component.stability.to_dict(),
    }


def view_children(result: ArchitectureResult, path: str | None) -> list[Component]:
    """The components an internal view shows: the top level, or the children at a path."""
    return _children_at(result, path) if path and _normalised(path) != ROOT else result.top_level()


def sibling_lines(
    result: ArchitectureResult, components: list[Component], graph: DependencyGraph
) -> dict[tuple[str, str], int]:
    """The weight of the dependencies from each of some components to each other one."""
    return _Between(result.chains, {component.path for component in components}).lines(graph)


@dataclass(frozen=True)
class _Between:
    """Module chains, and the sibling components whose dependency lines a view counts."""

    chains: Mapping[str, list[str]]
    names: set[str]

    def lines(self, graph: DependencyGraph) -> dict[tuple[str, str], int]:
        """The weight of the dependencies from each of the components to each other one."""
        lines: dict[tuple[str, str], int] = defaultdict(int)
        for (source, target), weight in module_weights(graph).items():
            pair = (self._child(source), self._child(target))
            if pair[0] and pair[1] and pair[0] != pair[1]:
                lines[(pair[0], pair[1])] += weight
        return lines

    def _child(self, module: str) -> str | None:
        return next((name for name in self.chains[module] if name in self.names), None)


EXTERNAL_LIMIT = 50
EXAMPLES = 3


def external_view(
    result: ArchitectureResult, graph: DependencyGraph, path: str, direction: str = "all"
) -> dict[str, Any]:
    """One-hop dependencies across the boundary of a file or directory (SPEC §12.6)."""
    normalised = _normalised(path)
    inside = modules_under(result, normalised)
    if not inside:
        raise PathNotFoundError(f"{path}: no production module with dependency support here")
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for (source, target), weight in sorted(module_weights(graph).items()):
        for wanted, here, there in (("outgoing", source, target), ("incoming", target, source)):
            if direction not in ("all", wanted) or here not in inside or there in inside:
                continue
            group = groups.setdefault(
                (wanted, _directory(there)),
                {"direction": wanted, "component": _directory(there), "count": 0, "examples": []},
            )
            group["count"] += weight
            if len(group["examples"]) < EXAMPLES:
                group["examples"].append({"inside": here, "outside": there})
    ranked = sorted(groups.values(), key=lambda group: -group["count"])
    return {
        "path": normalised,
        "total": len(ranked),
        "truncated": len(ranked) > EXTERNAL_LIMIT,
        "dependencies": ranked[:EXTERNAL_LIMIT],
    }


def _directory(module: str) -> str:
    return posixpath.dirname(module) or ROOT


def ratings_of(component: Component, identities: Mapping[str, str] | None = None) -> dict[str, Any]:
    """A component's ratings for reports and tools; with `identities` (`--show-authors`), the
    authors of its changes in the history period, most changed lines first."""
    shown = {} if identities is None else {"authors": _authors(component, identities)}
    return shown | {
        "path": component.path,
        "kind": component.kind,
        "loc": component.loc,
        "utility": component.utility,
        "architecture": component.architecture,
        "structure": component.structure,
        "stability": component.stability.to_dict(),
        "sub_characteristics": component.sub_characteristics,
        "properties": {
            prop: {"value": component.values.get(prop), "rating": component.ratings.get(prop)}
            for prop in PROPERTIES
        },
    }


def flat_of(component: Component) -> dict[str, Any]:
    """A directory over the code-breakdown guideline, for reports and tools."""
    return {
        "path": component.path,
        "loose_files": len(component.files),
        "code_breakdown": component.own.get("code_breakdown"),
    }


def _authors(component: Component, identities: Mapping[str, str]) -> list[dict[str, Any]]:
    changed = sum(component.authors.values())
    ranked = sorted(
        component.authors.items(), key=lambda item: (-item[1], identities.get(item[0], ""))
    )
    return [
        {
            "author": identities.get(key, "unknown"),
            "changed_lines": lines,
            "share": round(PERCENT * lines / changed, 1) if changed else 0.0,
        }
        for key, lines in ranked
    ]


def iter_components(result: ArchitectureResult) -> Iterable[Component]:
    return (result.components[path] for path in sorted(result.components))


WORST_LIMIT = 20


def _within(result: ArchitectureResult, path: str) -> set[str] | None:
    """The components at or below a path: those whose directory is the path or below it (other
    source roots included), and a group or defined component with its descendants. None for
    the whole system."""
    if path == ROOT:
        return None
    found = {name for name in result.components if name == path or name.startswith(f"{path}/")}
    todo = [path] if path in result.components else []
    while todo:
        name = todo.pop()
        found.add(name)
        todo += result.components[name].children
    return found


def worst_view(
    result: ArchitectureResult,
    path: str | None,
    min_volume: float,
    count: int,
    *,
    identities: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Components ranked by structure rating, worst first (SPEC §9.2.6, §12.6)."""
    within = _within(result, _normalised(path))
    ranked = [
        component
        for component in result.worst(min_volume / PERCENT, len(result.components))
        if within is None or component.path in within
    ]
    limit = max(1, min(count, WORST_LIMIT))
    flat = [component for component in result.flat() if within is None or component.path in within]
    return {
        "total": len(ranked),
        "truncated": len(ranked) > limit,
        "components": [ratings_of(component, identities) for component in ranked[:limit]],
        "loose_file_limit": result.loose_file_limit,
        "flat": [flat_of(component) for component in flat[:limit]],
        "flat_total": len(flat),
    }
