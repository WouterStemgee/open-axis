"""Categories that a CWE inherits from its nearest listed ancestor (SPEC §9.3.2).

A model lists some CWEs; a CWE it does not list takes the categories of its nearest ancestor that
it does. Ancestors come from ChildOf relations: in each hierarchy in turn, primary parents first,
other parents only when the primary line finds nothing. At equal distance the ancestor with the
lowest CWE number decides, so an inherited CWE takes the categories of one ancestor.
`scripts/build_security_models.py` applies this when it builds the shipped models; team models
(`security.model_file`) apply it when they are loaded, along the Research Concepts view.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from functools import cache
from importlib import resources
from typing import Any

MAX_ANCESTRY = 6  # generations searched upwards
Parents = Mapping[str, Sequence[tuple[str, bool]]]  # CWE -> (parent CWE, is the primary parent)


def inherited(
    hierarchies: Iterable[Parents], cwe: str, listed: Mapping[str, Iterable[str]]
) -> set[str]:
    """The categories of the nearest ancestor of `cwe` that `listed` names, or none."""
    for parents in hierarchies:
        for primary_only in (True, False):
            found = _nearest(parents, cwe, listed, primary_only=primary_only)
            if found:
                return found
    return set()


def _nearest(
    parents: Parents, cwe: str, listed: Mapping[str, Iterable[str]], *, primary_only: bool
) -> set[str]:
    frontier, seen = {cwe}, {cwe}
    for _ in range(MAX_ANCESTRY):
        frontier = _up(parents, frontier, primary_only=primary_only) - seen
        seen |= frontier
        named = sorted((node for node in frontier if listed.get(node)), key=int)
        if named:
            return set(listed[named[0]])
        if not frontier:
            return set()
    return set()


def _up(parents: Parents, nodes: set[str], *, primary_only: bool) -> set[str]:
    return {
        parent
        for node in nodes
        for parent, primary in parents.get(node, ())
        if primary or not primary_only
    }


@cache
def research_parents() -> dict[str, tuple[tuple[str, bool], ...]]:
    """ChildOf relations of the Research Concepts view (1000), shipped with Open Axis."""
    resource = resources.files("open_axis").joinpath("data", "cwe-research-parents.json")
    data: dict[str, Any] = json.loads(resource.read_text(encoding="utf-8"))
    return {
        cwe: tuple((str(parent), bool(primary)) for parent, primary in links)
        for cwe, links in data["parents"].items()
    }
