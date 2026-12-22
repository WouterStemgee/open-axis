"""Split proposals for the working tree, for `architecture split` and the MCP tool
`architecture_get_split_proposal` (SPEC §9.2.8)."""

from __future__ import annotations

from typing import Any

from open_axis.architecture.architecture import ArchitectureResult
from open_axis.architecture.split.split_view import Given, Sources, split_view
from open_axis.core.config import Config
from open_axis.maintainability.analysis import Snapshot
from open_axis.roles.classify import settings_of
from open_axis.roles.separate import separation


def split_report(
    config: Config,
    analysed: tuple[Snapshot, ArchitectureResult],
    path: str | None,
    given: Given | None,
) -> dict[str, Any]:  # Any: JSON
    """A proposal for the directory at a path, or a check of a grouping someone gave."""
    snapshot, result = analysed
    texts = {module.path: module.text for module in snapshot.source_modules()}
    roles = settings_of(config)
    sources = Sources(
        snapshot.graph(),
        texts,
        snapshot.model,
        lambda directory: separation(snapshot, roles, directory),
    )
    return split_view(result, sources, path, given)
