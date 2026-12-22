"""Where the files of a side go, by how the repository already places and names such files
(SPEC §9.2.9). `architecture/mixed-roles` and split proposals (SPEC §9.2.8) both ask here, so they
give one answer for a directory.

A repository keeps each side's files in a directory per role next to the views (role first:
`src/hooks` beside `src/components`), or in a subdirectory of each feature (feature first:
`components/plan/model`).

A **home** of a side is a directory named for that side's role (`hooks`, `model`, `state`, …
for the model side; `components`, `views` for the view side) whose files, at any depth, are all
on that side, at least two of them. A home is **role first** for a mixed directory when it sits
beside one of that directory's ancestors. The repository **nests** a side when it has a home of
that side anywhere else: inside a feature, or inside the mixed directory itself. Files go to a
role-first home only when the repository does not nest that side, and else to a subdirectory.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import PurePosixPath

from open_axis.roles.classify import MODEL, VIEW, FileRole, Settings
from open_axis.roles.placed import Placed

# Directory names that hold one side, most common first: the name for a subdirectory when the
# repository uses none of them for a directory of that side.
NAMES = {
    MODEL: (
        *("model", "models", "hooks", "state", "store", "stores", "logic"),
        *("domain", "services", "lib", "utils"),
    ),
    VIEW: ("ui", "components", "views", "view", "parts", "widgets"),
}
# Names that say too little about a role for a directory of that name to be a home across features.
_GENERAL = frozenset({"domain", "services", "lib", "utils", "ui", "view", "parts", "widgets"})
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
            name in NAMES.get(side, ())
            and name not in _GENERAL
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


@dataclass(frozen=True)
class Destination:
    """Where files go: a directory, and the directory of the repository it follows, if any. `home`
    is set when it is in a role-first home; `exists` when it is a directory already."""

    path: str
    example: str = ""
    home: str | None = None
    exists: bool = False

    @property
    def name(self) -> str:
        return PurePosixPath(self.path).name


@dataclass(frozen=True)
class Conventions:
    """How the repository names and places each side's directories."""

    named: dict[str, dict[str, list[str]]]  # side -> name -> the directories of that name
    homes: Homes

    @classmethod
    def of(cls, placed: Placed, settings: Settings) -> Conventions:
        named: dict[str, dict[str, list[str]]] = {side: defaultdict(list) for side in NAMES}
        for directory, files in placed.items():
            side, name = single_side(files, settings), PurePosixPath(directory).name
            if side is not None and name in NAMES.get(side, ()):
                named[side][name].append(directory)
        return cls(named, Homes.of(placed, settings))

    def destination(self, directory: str, side: str) -> Destination:
        """Where a directory's files of one side go: the role-first home the repository keeps for
        that side, or else a subdirectory."""
        found = self.homes.target(directory, side)
        if found is None:
            return self.subdirectory(directory, side)
        target, home = found
        return Destination(target, home=home, exists=target in self.homes.below)

    def subdirectory(self, directory: str, side: str) -> Destination:
        """A subdirectory for one side, named as most of the repository's directories of that side
        are; never after the directory it is in."""
        used = self.named.get(side, {})
        own = PurePosixPath(directory).name
        names = [name for name in NAMES.get(side, (side,)) if name != own]
        name = max(names, key=lambda item: (len(used.get(item, ())), -names.index(item)))
        path = name if directory == "." else f"{directory}/{name}"
        example = next(iter(used.get(name, ())), "")
        return Destination(path, example, exists=path in self.homes.below)


def sides_of(files: list[FileRole], settings: Settings) -> dict[str, list[FileRole]]:
    """Files by the side they count on, without the neutral ones."""
    sides: dict[str, list[FileRole]] = defaultdict(list)
    for item in files:
        side = settings.side(item.role)
        if side is not None:
            sides[side].append(item)
    return dict(sorted(sides.items()))


def single_side(files: list[FileRole], settings: Settings) -> str | None:
    """The one side all of a directory's files are on, when it has at least two of them."""
    sides = sides_of(files, settings)
    if len(sides) != 1:
        return None
    side, items = next(iter(sides.items()))
    return side if len(items) >= MIN_FILES else None
