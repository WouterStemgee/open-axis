"""The split view: a split proposal, a checked grouping or a seeded proposal for one directory
component, with its ratings and the dependencies between its groups (SPEC §9.2.8, §12.6)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from posixpath import basename
from typing import Any

from open_axis.architecture.architecture import (
    ArchitectureResult,
    Component,
    component_at,
)
from open_axis.architecture.split.architecture_split import (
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
from open_axis.roles.classify import is_catalogue
from open_axis.roles.mixed import Separation


@dataclass(frozen=True)
class Sources:
    """What a split view reads besides the architecture result: the dependency graph, the text
    of each module, the quality model (for the code breakdown limit and ratings), and how the
    file roles of a directory come apart."""

    graph: DependencyGraph
    texts: Mapping[str, str]
    model: Model
    separation: Callable[[str], Separation | None] = lambda _directory: None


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
    inputs = _inputs(result, sources, _target(result, path))
    proposal, unknown = _proposal(inputs, given)
    view = _shown(inputs, proposal, sources.model)
    if given is not None:
        view["unknown"] = unknown
    note = _note(proposal, (view["loose_files_after"], inputs.limit))
    return view if (given is not None and not given.seed) or not note else view | {"note": note}


def _inputs(result: ArchitectureResult, sources: Sources, component: Component) -> Inputs:
    return Inputs(
        component,
        sources.graph,
        result.chains,
        sources.texts,
        sources.model.loose_file_limit,
        folders=folders(result),
        separation=sources.separation(component.path),
    )


def _shown(inputs: Inputs, proposal: Proposal, model: Model) -> dict[str, Any]:
    """The groups with the directory before and after them."""
    before, after = (_counted(files) for files in (proposal.loose, proposal.staying))
    between = dependencies(inputs, proposal)
    return {
        "component": proposal.component,
        "loose_files": before,
        "loose_files_after": after,
        "code_breakdown": model.rate_architecture("code_breakdown", before),
        "code_breakdown_after": model.rate_architecture("code_breakdown", after),
        "groups": [group.to_dict() for group in proposal.groups],
        "staying": list(proposal.staying),
        "cycle_free": between.pop("cycle_free"),
        "dependencies": between,
    }


def _counted(files: Iterable[str]) -> int:
    """The loose files among some files: code breakdown leaves translation catalogues out."""
    return sum(1 for file in files if not is_catalogue(file))


def _note(proposal: Proposal, left: tuple[int, int]) -> str:
    """What the proposal could not do: a directory without a good split is better left alone than
    cut by resemblance."""
    after, limit = left
    if not proposal.groups:
        return (
            "no good split: the files here hardly reference each other, so nothing says which "
            "belong together; a directory that is a plain list can be accepted as it is"
        )
    weak = [group.name for group in proposal.groups if group.linked * 2 < len(group.files)]
    notes = []
    if weak:
        notes.append(
            f"grouped by wording more than by references, so check them first: {', '.join(weak)}"
        )
    if after > limit:
        notes.append(
            f"{after} files stay, more than the guideline of {limit}: they reference too little "
            "of each other to make another group"
        )
    return "; ".join(notes)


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
    return min(directories, key=lambda item: (-len(item.loose), item.path))
