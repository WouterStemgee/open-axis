"""A change as the role rules see it: the files it touched and the directories that hold them,
on both sides (SPEC §11.3, ADR 0028).

Roles are read once per file, and only for the files in the directories the change touched, so a
change check pays for what it touched, not for the whole repository.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property

from open_axis.core.findings import Finding
from open_axis.core.git import Change, FileChange
from open_axis.maintainability.analysis import Snapshot
from open_axis.roles.classify import FileRole, Settings
from open_axis.roles.placed import Placed, directory_of, role_of

Found = tuple[list[Finding], list[Finding]]  # made worse, made better
Paths = tuple[str | None, str | None]  # a changed file's path at the base and in the work


@dataclass(frozen=True)
class Touched:
    """The change, both snapshots and the role settings."""

    change: Change
    sides: tuple[Snapshot, Snapshot]
    settings: Settings
    _roles: dict[tuple[int, str], FileRole | None] = field(default_factory=dict, compare=False)

    @cached_property
    def paths(self) -> tuple[Paths, ...]:
        """Each changed file's path on both sides, ``None`` on the side where it is absent."""
        return tuple(sorted((_paths(item) for item in self.change.files), key=str))

    @cached_property
    def directories(self) -> frozenset[str]:
        """The directories that hold a changed file as a loose file, on either side."""
        found = {self._directory(side, pair[side]) for pair in self.paths for side in (0, 1)}
        return frozenset(directory for directory in found if directory is not None)

    @cached_property
    def placed(self) -> tuple[Placed, Placed]:
        """The files with a role in the touched directories, on each side."""
        return self._placed(0), self._placed(1)

    def changed(self, side: int) -> set[str]:
        """The changed files' paths on one side (0: the base, 1: the work)."""
        return {path for pair in self.paths if (path := pair[side]) is not None}

    def role(self, side: int, path: str | None) -> FileRole | None:
        """The role of a file on one side, read once."""
        item = self.sides[side].files.get(path or "")
        key = (side, path or "")
        if key not in self._roles:
            self._roles[key] = None if item is None else role_of(item, self.settings)
        return self._roles[key]

    def _directory(self, side: int, path: str | None) -> str | None:
        return directory_of(self.sides[side]).get(path or "")

    def _placed(self, side: int) -> Placed:
        found: Placed = {}
        for path, directory in sorted(directory_of(self.sides[side]).items()):
            item = self.role(side, path) if directory in self.directories else None
            if item is not None:
                found.setdefault(directory, []).append(item)
        return found


def _paths(item: FileChange) -> Paths:
    before = None if item.status == "added" else item.base_path or item.path
    return before, None if item.status == "deleted" else item.path
