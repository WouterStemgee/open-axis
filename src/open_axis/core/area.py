"""The part of a repository that a path argument names (SPEC §12.6, §13).

Every command and tool that takes a path reads it here, so they agree on what a path means and a
mistyped one is an error everywhere, never an empty result that looks clean.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import PurePath

from open_axis.core.layout import ROOT


class PathNotFoundError(ValueError):
    """A path argument that names nothing that was analysed."""


def normalised(path: str | None) -> str:
    """A path argument written like the repository's own paths; `.` for the whole repository."""
    return PurePath(path or ROOT).as_posix().strip("/") or ROOT


@dataclass(frozen=True)
class Area:
    """The files and components at or below a path, or in a defined component or group; every
    name when `names` is None."""

    path: str = ROOT
    names: frozenset[str] | None = None

    def holds(self, name: str) -> bool:
        """Whether a file or component is in the area."""
        return self.names is None or name in self.names

    def holds_any(self, names: Iterable[str]) -> bool:
        return any(self.holds(name) for name in names)


def area_of(chains: Mapping[str, list[str]], path: str | None) -> Area:
    """The area a path names among files with their chains of components (`layout.tree`)."""
    wanted = normalised(path)
    if wanted == ROOT:
        return Area()
    names = {name for file, chain in chains.items() for name in _inside(wanted, [*chain, file])}
    if not names:
        raise PathNotFoundError(
            f"{path}: no analysed file, directory or component of that name (paths are relative "
            "to the repository root)"
        )
    return Area(wanted, frozenset(names))


def _inside(wanted: str, chain: list[str]) -> list[str]:
    """The part of a file's chain, the file last, that is in the wanted component or path."""
    if wanted in chain:
        return chain[chain.index(wanted) :]
    return [name for name in chain if name.startswith(f"{wanted}/")]
