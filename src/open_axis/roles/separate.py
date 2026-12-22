"""What the roles of its files say about splitting a directory (SPEC §9.2.8, §9.2.9): the files
`architecture/mixed-roles` would move and where they go, and the views and styles that stay. A
split proposal starts from it, so that the finding and the proposal give one answer."""

from __future__ import annotations

from dataclasses import dataclass

from open_axis.maintainability.analysis import Snapshot
from open_axis.roles.classify import VIEW, Settings
from open_axis.roles.folders import Conventions, Destination
from open_axis.roles.javascript import COMPONENT, STYLE
from open_axis.roles.mixed import mixed_of
from open_axis.roles.placed import by_directory


@dataclass(frozen=True)
class Separation:
    """The sides that leave a mixed directory, each with its destination, and what stays: its
    views, its styles, and the subdirectory for what the views share."""

    leaving: tuple[tuple[Destination, frozenset[str]], ...]
    views: frozenset[str]
    styles: frozenset[str]
    shared: Destination


def separation(snapshot: Snapshot, settings: Settings, directory: str) -> Separation | None:
    """How a directory's roles come apart; ``None`` when it does not mix them."""
    placed = by_directory(snapshot, settings)
    mixed = mixed_of(snapshot, directory, placed.get(directory, []), settings)
    if mixed is None:
        return None
    conventions = Conventions.of(placed, settings)
    staying = mixed.sides[mixed.staying] if mixed.staying == VIEW else []
    return Separation(
        leaving=tuple(
            (conventions.destination(directory, side), frozenset(item.path for item in items))
            for side, items in mixed.leaving.items()
        ),
        views=frozenset(item.path for item in staying if item.role == COMPONENT),
        styles=frozenset(item.path for item in staying if item.role == STYLE),
        shared=conventions.subdirectory(directory, VIEW),
    )
