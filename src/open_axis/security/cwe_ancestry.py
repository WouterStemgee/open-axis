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
from dataclasses import dataclass
from functools import cache
from importlib import resources
from itertools import product
from typing import Any

MAX_ANCESTRY = 6  # generations searched upwards
Parents = Mapping[str, Sequence[tuple[str, bool]]]  # CWE -> (parent CWE, is the primary parent)


@dataclass(frozen=True)
class Ancestry:
    """The CWEs a model lists with their categories, and the hierarchies searched upwards."""

    listed: Mapping[str, Iterable[str]]
    hierarchies: Sequence[Parents]

    def inherited(self, cwe: str) -> set[str]:
        """The categories of the nearest listed ancestor of `cwe`, or none."""
        for parents, primary_only in product(self.hierarchies, (True, False)):
            found = self._nearest(_Lines(parents, primary_only), cwe)
            if found:
                return found
        return set()

    def _nearest(self, lines: _Lines, cwe: str) -> set[str]:
        frontier, seen = {cwe}, {cwe}
        for _ in range(MAX_ANCESTRY):
            frontier = lines.up(frontier) - seen
            seen |= frontier
            if named := self._first_listed(frontier):
                return set(self.listed[named])
            if not frontier:
                break
        return set()

    def _first_listed(self, nodes: set[str]) -> str | None:
        """The listed CWE with the lowest number among `nodes`."""
        return min((node for node in nodes if self.listed.get(node)), key=int, default=None)


@dataclass(frozen=True)
class _Lines:
    """One hierarchy's ChildOf relations, all of them or only the primary ones."""

    parents: Parents
    primary_only: bool

    def up(self, nodes: set[str]) -> set[str]:
        return {
            parent
            for node in nodes
            for parent, primary in self.parents.get(node, ())
            if primary or not self.primary_only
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
