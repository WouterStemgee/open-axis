"""The architecture findings of the working tree for `architecture findings` and the MCP tool
`architecture_get_findings` (SPEC §12.6): dependencies, flat directories and mixed roles, each
with its finding's id and triage status."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from open_axis.architecture import breakdown
from open_axis.architecture.architecture_rules import UNCHECKED
from open_axis.architecture.standing import FINDINGS_LIMIT, dependencies_view
from open_axis.assessment.queries import triaged_findings
from open_axis.assessment.system import (
    architecture_findings,
    architecture_rules_of,
    repository_area,
    standing_dependencies,
)
from open_axis.core.config import Config
from open_axis.maintainability.analysis import Snapshot, one_component
from open_axis.roles.classify import settings_of as role_settings
from open_axis.roles.views import mixed_view

_LISTS = ("dependencies", "unstable", "flat", "mixed_roles")


@dataclass(frozen=True)
class Query:
    """The area to report on, by a path in it, and the most module dependencies to list."""

    path: str | None = None
    limit: int = FINDINGS_LIMIT


def findings_report(
    repo: Path, config: Config, snapshot: Snapshot, query: Query
) -> dict[str, Any]:  # Any: JSON
    """What the architecture rules find in an area."""
    area = repository_area(snapshot, query.path)
    rules = len(architecture_rules_of(config))
    notes = [*([] if rules else [UNCHECKED]), *_cycles_note(snapshot)]
    report = {
        **dependencies_view(standing_dependencies(config, snapshot), area, query.limit),
        **breakdown.flat_view(snapshot, area),
        **mixed_view(snapshot, role_settings(config), area),
        "rules": rules,
        **({"note": "; ".join(notes)} if notes else {}),
    }
    found = triaged_findings(repo, snapshot, architecture_findings(config, snapshot))
    statuses = {finding.fingerprint: finding.status for finding in found}
    for row in _rows(report):
        row["status"] = statuses[row["id"]]
    return report


def _cycles_note(snapshot: Snapshot) -> list[str]:
    only = snapshot.only_component()
    return (
        [] if only is None else [f"cycles between components: not checked, {one_component(only)}"]
    )


def _rows(report: dict[str, Any]) -> Iterator[dict[str, Any]]:
    return (row for name in _LISTS for row in report[name])
