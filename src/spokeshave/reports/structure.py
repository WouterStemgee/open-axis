"""The structure of a system for snapshots and reports (SPEC §9.6.3).

A snapshot keeps the system's top-level components with their LOC, maintainability rating and
open findings, the files of each component with the most open findings, and the dependency lines
between components. Reports draw them as a treemap and a component graph, the static equivalent
of a code and architecture explorer.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from spokeshave.assessment.queries import component_ratings
from spokeshave.maintainability.components import communication_lines

if TYPE_CHECKING:
    from spokeshave.core.findings import Finding
    from spokeshave.maintainability.analysis import Snapshot

FILES_PER_COMPONENT = 5


def structure(snapshot: Snapshot, open_findings: Iterable[Finding]) -> dict[str, Any]:  # Any: JSON
    """Components, their riskiest files, and the dependency lines between components."""
    files: dict[str, tuple[str, int]] = {
        item.path: (snapshot.component_of(item.path), item.facts.loc)
        for item in snapshot.production()
        if item.facts is not None
    }
    per_file: dict[str, int] = defaultdict(int)
    for finding in open_findings:
        if finding.location.path in files:
            per_file[finding.location.path] += 1
    ratings = component_ratings(snapshot)
    return {
        "components": [
            _component(name, members, per_file, ratings.get(name, {}).get("maintainability"))
            for name, members in sorted(_members(files).items())
        ],
        "lines": [
            {"source": source, "target": target, "weight": weight}
            for (source, target), weight in sorted(
                communication_lines(snapshot.graph(), snapshot.component_of).items()
            )
        ],
    }


def _members(files: dict[str, tuple[str, int]]) -> dict[str, list[tuple[str, int]]]:
    members: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for path, (component, loc) in files.items():
        members[component].append((path, loc))
    return members


def _component(
    name: str, members: list[tuple[str, int]], per_file: dict[str, int], rating: float | None
) -> dict[str, Any]:  # Any: JSON
    riskiest = sorted(members, key=lambda item: (-per_file[item[0]], -item[1], item[0]))
    return {
        "name": name,
        "loc": sum(loc for _, loc in members),
        "maintainability": rating,
        "open_findings": sum(per_file[path] for path, _ in members),
        "files": [
            {"path": path, "loc": loc, "open_findings": per_file[path]}
            for path, loc in riskiest[:FILES_PER_COMPONENT]
        ],
    }
