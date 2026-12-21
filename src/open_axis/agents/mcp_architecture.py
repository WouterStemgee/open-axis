"""The architecture MCP tools of SPEC §12.6."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from open_axis.agents.mcp import Tool, ToolError
from open_axis.architecture import breakdown
from open_axis.architecture.architecture import (
    ArchitectureResult,
    external_view,
    internal_view,
    worst_view,
)
from open_axis.architecture.architecture_rules import FINDINGS_LIMIT, findings_view
from open_axis.architecture.direction import stability
from open_axis.architecture.direction.layering import Scope, proposal_view, propose
from open_axis.architecture.split_view import Given, Sources, split_view
from open_axis.assessment.system import (
    analyse_architecture,
    architecture_rules_of,
    chains_of,
    working_snapshot,
)
from open_axis.core.config import Config, load_config
from open_axis.core.model import load_model
from open_axis.roles.classify import settings_of as role_settings
from open_axis.roles.views import mixed_view

_STRING = {"type": "string"}
_DIRECTIONS = ("incoming", "outgoing", "all")
_NOTE = (
    " A missing dependency means not measured, not independent: the graph leaves out references "
    "it cannot resolve to exactly one module."
)


def _schema(properties: dict[str, Any], required: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }


class _Analysis:
    """Loads configuration per call, so edits to open-axis.toml apply immediately."""

    def __init__(self, repo: Path) -> None:
        self.repo = repo

    def run(self, *, ratings: bool = False) -> tuple[Config, Any, ArchitectureResult]:
        """Analyse the working tree; the git history is read only when ratings are needed."""
        config = load_config(self.repo)
        model = load_model(
            str(config.get("model", "name")), config.get("model", "thresholds") or None
        )
        snapshot = working_snapshot(self.repo, config, model)
        result = analyse_architecture(self.repo, config, snapshot, process=ratings)
        return config, snapshot, result


def architecture_tools(repo: Path) -> list[Tool]:
    """The six architecture tools bound to one repository."""
    analysis = _Analysis(repo)
    return [
        _internal(analysis),
        _external(analysis),
        _worst(analysis),
        _findings(analysis),
        _split(analysis),
        _layers(analysis),
    ]


def _relative(repo: Path, value: Any, *, required: bool = False) -> str | None:
    if value is None or value == "":
        if required:
            raise ToolError("path is required")
        return None
    if not isinstance(value, str):
        raise ToolError("path must be a string")
    path = Path(value)
    if path.is_absolute():
        try:
            path = path.resolve().relative_to(repo.resolve())
        except ValueError as error:
            raise ToolError(f"{value} is outside the repository") from error
    if ".." in path.parts:
        raise ToolError(f"{value} is outside the repository")
    return path.as_posix()


Handler = Callable[[dict[str, Any]], dict[str, Any]]


def _tool(
    names: tuple[str, str], description: str, schema: dict[str, Any], handler: Handler
) -> Tool:
    name, title = names
    return Tool(name, title, description + _NOTE, schema, handler)


def _internal(analysis: _Analysis) -> Tool:
    def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        path = _relative(analysis.repo, arguments.get("path"))
        _, snapshot, result = analysis.run()
        return internal_view(result, snapshot.graph(), path)

    return _tool(
        ("architecture_get_internal", "Architecture: inside a directory"),
        "The subcomponents of a directory, defined component or group (default: the top-level "
        "components), their kind and LOC, and the dependencies among them with reference counts.",
        _schema({"path": _STRING}),
        handler,
    )


def _external(analysis: _Analysis) -> Tool:
    def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        path = _relative(analysis.repo, arguments.get("path"), required=True)
        direction = arguments.get("direction") or "all"
        if direction not in _DIRECTIONS:
            raise ToolError("direction must be incoming, outgoing or all")
        _, snapshot, result = analysis.run()
        return external_view(result, snapshot.graph(), path or ".", direction)

    return _tool(
        ("architecture_get_external_deps", "Architecture: dependencies across a boundary"),
        "One-hop dependencies across the boundary of a file, directory, defined component or "
        "group, grouped by the directory at the other end, with counts and example files; at "
        "most 50, with truncated.",
        _schema(
            {
                "path": _STRING,
                "direction": {"type": "string", "enum": ["incoming", "outgoing", "all"]},
            },
            ("path",),
        ),
        handler,
    )


def _worst(analysis: _Analysis) -> Tool:
    def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        path = _relative(analysis.repo, arguments.get("path"))
        min_volume = arguments.get("min_volume", 1.0)
        count = arguments.get("count", 10)
        if not isinstance(min_volume, int | float) or not isinstance(count, int):
            raise ToolError("min_volume must be a number and count an integer")
        _, _, result = analysis.run(ratings=True)
        return worst_view(result, path, float(min_volume), count)

    return _tool(
        ("architecture_get_worst_dirs", "Architecture: worst directories"),
        "Components (directories, defined components and groups) ranked by structure rating, "
        "worst first, with their property values and ratings; components below min_volume "
        "percent of the system's LOC are left out.",
        _schema(
            {
                "path": _STRING,
                "min_volume": {"type": "number", "minimum": 0, "default": 1.0},
                "count": {"type": "integer", "minimum": 1, "maximum": 20, "default": 10},
            }
        ),
        handler,
    )


def _findings(analysis: _Analysis) -> Tool:
    def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        path = _relative(analysis.repo, arguments.get("path"))
        limit = arguments.get("limit", FINDINGS_LIMIT)
        if not isinstance(limit, int):
            raise ToolError("limit must be an integer")
        config, snapshot, _ = analysis.run()
        rules = architecture_rules_of(config, snapshot)
        view = findings_view(snapshot.graph(), rules, snapshot.component_of, path=path, limit=limit)
        mixed = mixed_view(snapshot, role_settings(config), path)
        unstable = stability.unstable_view(snapshot.graph(), chains_of(snapshot), path)
        return view | breakdown.flat_view(snapshot, path) | mixed | unstable

    return _tool(
        ("architecture_get_findings", "Architecture: dependencies and directory layout"),
        "Module dependencies and external package imports that an architecture rule forbids, "
        "and module dependencies on a cycle between top-level components, with the components "
        "they connect and the call-site lines; dependencies of a component on a markedly less "
        "stable sibling (unstable, with each side's afferent and efferent modules and "
        "instability); "
        "directories with more loose files than the code-breakdown guideline, most first; and "
        "directories that mix view files (components, styles) with model files (hooks, logic, "
        "I/O adapters), with the files to move.",
        _schema({"path": _STRING, "limit": {"type": "integer", "minimum": 1, "default": 25}}),
        handler,
    )


def _split(analysis: _Analysis) -> Tool:
    def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        path = _relative(analysis.repo, arguments.get("path"))
        given = _given(arguments)
        _, snapshot, result = analysis.run()
        texts = {module.path: module.text for module in snapshot.source_modules()}
        sources = Sources(snapshot.graph(), texts, snapshot.model)
        try:
            return split_view(result, sources, path, given)
        except ValueError as error:
            raise ToolError(str(error)) from error

    return _tool(
        ("architecture_get_split_proposal", "Architecture: how to split a directory"),
        "A proposal to group a directory's loose files (the files directly in it) into new "
        "subdirectories, by file names, references and the words the files use; by default for "
        "the directory with the most loose files. Lists each group with its files, the files "
        "that stay, code breakdown before and after, and the dependencies between the groups "
        "with the cycles component entanglement would mark; it never merges files into a new "
        "cycle between groups. Pass grouping (group name to file names) to check your own "
        "grouping instead, or seed (the same shape; top lists files that stay) to have the "
        "proposal start from your groups and place the other files. Advice: review each group "
        "before moving files, and keep import paths that are public API.",
        _schema({"path": _STRING, "grouping": _GROUPING, "seed": _GROUPING}),
        handler,
    )


def _layers(analysis: _Analysis) -> Tool:
    def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        path = _relative(analysis.repo, arguments.get("path"))
        depth = arguments.get("depth", 1)
        if not isinstance(depth, int) or isinstance(depth, bool) or depth < 1:
            raise ToolError("depth must be a whole number of at least 1")
        _, snapshot, result = analysis.run()
        return proposal_view(propose(result, snapshot.graph(), Scope(path, depth)))

    return _tool(
        ("architecture_get_layer_proposal", "Architecture: a proposed layering"),
        "A layering of the components at a path (default: the top-level components; depth "
        "goes that many levels down), inferred from their dependencies and names: the layers "
        "top first with a path pattern each, the open-axis.toml snippet that sets them as "
        "architecture.layers, the components on a cycle, and the existing module dependencies "
        "that would break it, with lines. Advice: confirm the order with the user before "
        "writing it to open-axis.toml.",
        _schema({"path": _STRING, "depth": {"type": "integer", "minimum": 1, "default": 1}}),
        handler,
    )


_GROUPING = {"type": "object", "additionalProperties": {"type": "array", "items": _STRING}}


def _given(arguments: dict[str, Any]) -> Given | None:  # Any: JSON arguments
    """The grouping to check, or the seed of the proposal; not both."""
    grouping = _grouping_argument(arguments.get("grouping"))
    seed = _grouping_argument(arguments.get("seed"))
    if grouping is not None and seed is not None:
        raise ToolError("pass grouping or seed, not both")
    if seed is not None:
        return Given(seed, seed=True)
    return None if grouping is None else Given(grouping)


def _grouping_argument(value: Any) -> dict[str, list[str]] | None:  # Any: a JSON argument
    if value is None:
        return None
    if not isinstance(value, dict) or not all(
        isinstance(files, list) and all(isinstance(name, str) for name in files)
        for files in value.values()
    ):
        raise ToolError("grouping must map each group name to a list of file names")
    return {str(name): list(files) for name, files in value.items()}
