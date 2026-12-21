"""Where a repository keeps each side's files: in a directory per role next to the views (role
first: `src/hooks` beside `src/components`), or in a subdirectory of each feature (feature first:
`components/plan/model`). The advice of `architecture/mixed-roles` follows the repository's own
layout (SPEC §9.2.9).

A **home** of a side is a directory named for that side's role (`hooks`, `model`, `state`, …
for the model side; `components`, `views` for the view side) whose files, at any depth, are all
on that side, at least two of them. A home is **role first** for a mixed directory when it sits
beside one of that directory's ancestors. The repository **nests** a side when it has a home of
that side anywhere else: inside a feature, or inside the mixed directory itself. Advice points to
a role-first home only when the repository does not nest that side.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import PurePosixPath

from open_axis.roles.classify import MODEL, VIEW, Settings
from open_axis.roles.placed import Placed

# Directory names that hold one role of a side across features.
HOME_NAMES = {
    MODEL: frozenset({"hooks", "model", "models", "state", "store", "stores", "logic"}),
    VIEW: frozenset({"components", "views"}),
}
MIN_FILES = 2  # one file makes no convention


@dataclass(frozen=True)
class Homes:
    """The sides of the files at or below each directory."""

    below: dict[str, Counter[str]]

    @classmethod
    def of(cls, placed: Placed, settings: Settings) -> Homes:
        below: dict[str, Counter[str]] = defaultdict(Counter)
        for directory, files in placed.items():
            sides = Counter(side for item in files if (side := settings.side(item.role)))
            for ancestor in _self_and_ancestors(directory):
                below[ancestor].update(sides)
        return cls(dict(below))

    def target(self, directory: str, side: str) -> tuple[str, str] | None:
        """Where to move a mixed directory's files of one side, and the role-first home it is
        in; ``None`` when the repository keeps no such home or nests that side."""
        homes = [home for home in sorted(self.below) if self._is_home(home, side)]
        if not homes or not all(_beside_ancestor(home, directory) for home in homes):
            return None
        home = max(homes, key=lambda item: (sum(self.below[item].values()), item))
        return self._inside(home, directory), home

    def _is_home(self, directory: str, side: str) -> bool:
        counts = self.below[directory]
        name = PurePosixPath(directory).name
        return (
            name in HOME_NAMES.get(side, ())
            and set(counts) == {side}
            and (counts[side] >= MIN_FILES)
        )

    def _inside(self, home: str, directory: str) -> str:
        """The feature's own subdirectory of a home that has subdirectories, else the home."""
        parts = PurePosixPath(directory).relative_to(_parent(home)).parts
        nested = any(other.startswith(f"{home}/") for other in self.below)
        return f"{home}/{parts[1]}" if nested and len(parts) > 1 else home


def _beside_ancestor(home: str, directory: str) -> bool:
    """Whether a home sits beside one of the directory's ancestors (or the directory itself)."""
    parent = _parent(home)
    return parent != directory and (parent in ("", ".") or directory.startswith(f"{parent}/"))


def _parent(directory: str) -> str:
    return PurePosixPath(directory).parent.as_posix()


def _self_and_ancestors(directory: str) -> Iterator[str]:
    path = PurePosixPath(directory)
    yield path.as_posix()
    yield from (parent.as_posix() for parent in path.parents if parent.as_posix() != ".")
