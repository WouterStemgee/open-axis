"""The split view: a split proposal, a checked grouping or a seeded proposal for one directory
component, with its ratings and the dependencies between its groups (SPEC §9.2.8, §12.6)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from posixpath import basename
from typing import Any

from open_axis.architecture.architecture import (
    ArchitectureResult,
    Component,
    component_at,
)
from open_axis.architecture.architecture_split import (
    Inputs,
    Proposal,
    check,
    dependencies,
    propose,
    seeded,
)
from open_axis.core.area import PathNotFoundError
from open_axis.core.layout import DIRECTORY
from open_axis.core.model import Model
from open_axis.dependencies.graph import DependencyGraph
from open_axis.maintainability.components import TRANSITIVE


@dataclass(frozen=True)
class Sources:
    """What a split view reads besides the architecture result: the dependency graph, the text
    of each module and the quality model (for the code breakdown limit and ratings)."""

    graph: DependencyGraph
    texts: Mapping[str, str]
    model: Model


@dataclass(frozen=True)
class Given:
    """A grouping someone made: group names with their files by path, file name or stem; `top`
    lists files that stay. Checked as it is, or, as a seed, completed by the proposal."""

    groups: Mapping[str, Iterable[str]]
    seed: bool = False


def split_view(
    result: ArchitectureResult, sources: Sources, path: str | None, given: Given | None = None
) -> dict[str, Any]:
    """The split proposal for a directory component's loose files, by default for the directory
    with the most loose files; given a grouping, that grouping checked the same way, or used as
    the seed of the proposal (SPEC §9.2.8, §12.6)."""
    component = _target(result, path)
    limit = int(sources.model.architecture_limits["code_breakdown"][0])
    inputs = Inputs(component, sources.graph, result.chains, sources.texts, limit)
    inputs = replace(inputs, folders=folders(result))
    proposal, unknown = _proposal(inputs, given)
    rate = sources.model.rate_architecture
    between = dependencies(inputs, proposal)
    view = {
        "component": proposal.component,
        "loose_files": len(proposal.loose),
        "loose_files_after": len(proposal.staying),
        "code_breakdown": rate("code_breakdown", len(proposal.loose)),
        "code_breakdown_after": rate("code_breakdown", len(proposal.staying)),
        "groups": [group.to_dict() for group in proposal.groups],
        "staying": list(proposal.staying),
        "dependencies": between,
        "cycle_free": all(item["kind"] == TRANSITIVE for item in between["violations"]),
    }
    return view | ({"unknown": unknown} if given is not None else {})


def _proposal(inputs: Inputs, given: Given | None) -> tuple[Proposal, list[str]]:
    """The proposal, the grouping checked, or the proposal seeded with it; and the names in the
    grouping that match no loose file."""
    if given is None:
        return propose(inputs), []
    if not given.seed:
        return check(inputs, given.groups)
    return seeded(inputs, given.groups)


def folders(result: ArchitectureResult) -> dict[str, int]:
    """How many directory components of the repository have each name."""
    names = Counter(
        basename(item.path) for item in result.components.values() if item.kind == DIRECTORY
    )
    return dict(sorted(names.items()))


def _target(result: ArchitectureResult, path: str | None) -> Component:
    if path is None:
        return _most_loose(result)
    component = component_at(result, path)
    if component is None or component.kind != DIRECTORY:
        raise PathNotFoundError(f"{path}: not a directory component")
    return component


def _most_loose(result: ArchitectureResult) -> Component:
    """The directory component with the most loose files (the first by path on a tie)."""
    directories = [item for item in result.components.values() if item.kind == DIRECTORY]
    if not directories:
        raise PathNotFoundError("no directory component to split")
    return min(directories, key=lambda item: (-len(item.files), item.path))
