"""`architecture/mixed-roles`: a directory whose files sit on two sides, such as React components
next to hooks and pure logic (SPEC §9.2.9, §10.2).

A directory is checked when it holds at least `roles.min_files` code files directly. Each file
with a role that is not neutral counts on its side: `view` (component, style), `model` (hook,
logic, adapter), or a side of its own. The directory is mixed when two sides or more hold at least
`roles.min_minority` files each. The largest side stays (the view side on a tie); the files of the
other sides are the ones to move.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from open_axis.architecture import breakdown
from open_axis.core.findings import Finding, Location, Measure, fingerprint
from open_axis.maintainability.analysis import Snapshot
from open_axis.roles.classify import MODEL, VIEW, FileRole, Settings
from open_axis.roles.homes import Homes
from open_axis.roles.placed import Placed

RULE = "architecture/mixed-roles"
PROPERTY = "file_roles"
RELATED_LIMIT = 5
# Directory names that hold one side, most common first: the name to suggest when the repository
# uses none of them for a directory of that side.
NAMES = {
    MODEL: ("model", "models", "hooks", "state", "logic", "domain", "services", "lib", "utils"),
    VIEW: ("ui", "components", "views", "parts", "widgets"),
}


@dataclass(frozen=True)
class Mixed:
    """A directory with files on two sides or more."""

    path: str
    code_files: int
    sides: dict[str, list[FileRole]]

    @property
    def staying(self) -> str:
        """The side that stays: the largest, the view side on a tie."""
        return max(sorted(self.sides), key=lambda side: (len(self.sides[side]), side == VIEW))

    @property
    def moving(self) -> list[FileRole]:
        return sorted(
            (item for side, items in self.sides.items() if side != self.staying for item in items),
            key=lambda item: item.path,
        )


def mixed_directories(placed: Placed, settings: Settings) -> list[Mixed]:
    """The directories that mix sides, by path."""
    found = (_mixed(directory, files, settings) for directory, files in placed.items())
    return [mixed for mixed in found if mixed is not None]


def _mixed(directory: str, files: list[FileRole], settings: Settings) -> Mixed | None:
    code_files = sum(1 for item in files if item.code)
    sides = _sides(files, settings)
    large = [side for side, items in sides.items() if len(items) >= settings.min_minority]
    if code_files < settings.min_files or len(large) < 2:  # noqa: PLR2004 two sides
        return None
    return Mixed(directory, code_files, sides)


def _sides(files: list[FileRole], settings: Settings) -> dict[str, list[FileRole]]:
    sides: dict[str, list[FileRole]] = {}
    for item in files:
        side = settings.side(item.role)
        if side is not None:
            sides.setdefault(side, []).append(item)
    return dict(sorted(sides.items()))


@dataclass(frozen=True)
class Conventions:
    """How the repository names and places each side's directories."""

    names: dict[str, tuple[str, str]]
    homes: Homes

    @classmethod
    def of(cls, placed: Placed, settings: Settings) -> Conventions:
        return cls(_names_in_use(placed, settings), Homes.of(placed, settings))


def findings(snapshot: Snapshot, placed: Placed, settings: Settings) -> list[Finding]:
    """One finding per mixed directory, weighted by the LOC of the files to move."""
    conventions = Conventions.of(placed, settings)
    return [_finding(snapshot, mixed, conventions) for mixed in mixed_directories(placed, settings)]


def severity(snapshot: Snapshot, mixed: Mixed) -> str:
    """`medium` when the directory also holds more code files than the code-breakdown limit."""
    return "medium" if mixed.code_files > breakdown.limit(snapshot.model) else "low"


def _finding(snapshot: Snapshot, mixed: Mixed, conventions: Conventions) -> Finding:
    moving = mixed.moving
    loc = snapshot.module_loc()
    total = snapshot.volume().loc
    weight = sum(loc.get(item.path, 0) for item in moving) / total if total else 0.0
    return Finding(
        fingerprint=fingerprint(RULE, mixed.path),
        rule=RULE,
        model="architecture",
        prop=PROPERTY,
        severity=severity(snapshot, mixed),
        location=_at(moving[0].path, mixed.path),
        related=tuple(_at(item.path, mixed.path) for item in moving[1:][:RELATED_LIMIT]),
        measure=Measure("files_to_move", len(moving), 0),
        weight=weight,
        message=message(mixed, conventions),
    )


def _at(path: str, directory: str) -> Location:
    return Location(path, 1, 1, None, directory)


def message(mixed: Mixed, conventions: Conventions) -> str:
    """What the directory mixes, and where its other files could go."""
    staying = mixed.staying
    others = [side for side in mixed.sides if side != staying]
    files = ", ".join(PurePosixPath(item.path).name for item in mixed.moving)
    held = f"Directory {mixed.path} holds {_counted(mixed, staying)} files"
    mixes = " and ".join(f"{_counted(mixed, side)} files" for side in others)
    advice = " and ".join(_advice(mixed.path, side, conventions) for side in others)
    return f"{held} next to {mixes}: {files}. Move {advice}."


def _counted(mixed: Mixed, side: str) -> str:
    roles = Counter(item.role for item in mixed.sides[side])
    detail = ", ".join(f"{count} {role}" for role, count in sorted(roles.items()))
    return f"{side} ({detail})"


def _advice(directory: str, side: str, conventions: Conventions) -> str:
    """Where one side's files go: the role-first home the repository keeps for that side, or
    else a subdirectory named after a directory the repository already has."""
    found = conventions.homes.target(directory, side)
    if found is not None:
        target, home = found
        return f"the {side} files into {target}/, where this repository keeps them ({home})"
    name, example = conventions.names.get(side, (NAMES.get(side, (side,))[0], ""))
    used = f", a name this repository already uses ({example})" if example else ""
    return f"the {side} files into a subdirectory such as {name}/{used}"


def _names_in_use(placed: Placed, settings: Settings) -> dict[str, tuple[str, str]]:
    """For each side, the most common directory name that holds only files of that side, with the
    first directory of that name."""
    seen: dict[str, list[str]] = {}
    for directory, files in placed.items():
        side = _single_side(files, settings)
        if side in NAMES and PurePosixPath(directory).name in NAMES[side]:
            seen.setdefault(side, []).append(directory)
    return {side: _most_used(side, directories) for side, directories in seen.items()}


def _most_used(side: str, directories: list[str]) -> tuple[str, str]:
    counts = Counter(PurePosixPath(directory).name for directory in directories)
    name = max(
        NAMES[side], key=lambda candidate: (counts[candidate], -NAMES[side].index(candidate))
    )
    return name, next(item for item in directories if PurePosixPath(item).name == name)


def _single_side(files: list[FileRole], settings: Settings) -> str | None:
    """The one side all of a directory's files are on, when it has at least two of them."""
    sides = _sides(files, settings)
    if len(sides) != 1:
        return None
    side, items = next(iter(sides.items()))
    return side if len(items) >= 2 else None  # noqa: PLR2004 one file makes no convention


def view(snapshot: Snapshot, settings: Settings, placed: Placed) -> dict[str, Any]:
    """The mixed directories among `placed`, most files to move first (SPEC §12.6)."""
    found = sorted(
        mixed_directories(placed, settings), key=lambda mixed: (-len(mixed.moving), mixed.path)
    )
    return {
        "mixed_roles": [
            {
                "path": mixed.path,
                "severity": severity(snapshot, mixed),
                "code_files": mixed.code_files,
                "sides": {side: len(items) for side, items in mixed.sides.items()},
                "move": [item.path for item in mixed.moving],
            }
            for mixed in found
        ]
    }


def at_or_below(directory: str, prefix: str) -> bool:
    return prefix in ("", ".") or directory == prefix or directory.startswith(f"{prefix}/")
