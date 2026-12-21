"""The roles view: each file's role and its exports' roles, by directory (SPEC §9.2.9, §13)."""

from __future__ import annotations

from collections import Counter
from pathlib import PurePosixPath
from typing import Any

from open_axis.maintainability.analysis import Snapshot
from open_axis.roles import mixed
from open_axis.roles.classify import FileRole, Settings
from open_axis.roles.placed import Placed, by_directory


def placed_below(snapshot: Snapshot, settings: Settings, path: str | None) -> Placed:
    """The directories at or below `path`, with their files that have a role."""
    prefix = (path or "").strip("/").removeprefix("./")
    return {
        directory: files
        for directory, files in by_directory(snapshot, settings).items()
        if mixed.at_or_below(directory, prefix)
    }


def mixed_view(snapshot: Snapshot, settings: Settings, path: str | None) -> dict[str, Any]:
    """The mixed directories at or below `path`, for `architecture findings` (SPEC §12.6)."""
    return mixed.view(snapshot, settings, placed_below(snapshot, settings, path))


def roles_view(snapshot: Snapshot, settings: Settings, path: str | None) -> dict[str, Any]:
    """The directories at or below `path` with their files' roles, and the mixed ones."""
    placed = placed_below(snapshot, settings, path)
    return {
        "directories": [
            {"path": directory, "files": [_file(item, settings) for item in files]}
            for directory, files in placed.items()
        ],
        **mixed.view(snapshot, settings, placed),
    }


def _file(item: FileRole, settings: Settings) -> dict[str, Any]:
    return {
        "path": item.path,
        "role": item.role,
        "side": settings.side(item.role),
        "exports": [
            {"name": export.name, "line": export.line, "role": export.role}
            for export in item.exports
        ],
    }


def roles_text(view: dict[str, Any]) -> str:
    """Each directory with its files and roles; a module whose exports have several roles shows
    how many of each."""
    mixed_paths = {row["path"] for row in view["mixed_roles"]}
    lines: list[str] = []
    for directory in view["directories"]:
        flag = "  mixed roles" if directory["path"] in mixed_paths else ""
        lines.append(f"{directory['path']}{flag}")
        lines += [_file_line(item) for item in directory["files"]]
    return "\n".join(lines) + "\n"


def _file_line(item: dict[str, Any]) -> str:
    counts = Counter(export["role"] for export in item["exports"] if export["role"] != "types")
    spread = ", ".join(f"{role} {count}" for role, count in sorted(counts.items()))
    detail = f"  ({spread})" if len(counts) > 1 else ""
    return f"  {item['role']:<10} {PurePosixPath(item['path']).name}{detail}"
