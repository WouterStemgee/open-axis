"""`architecture/mixed-roles`: a directory whose files sit on two sides, such as React components
next to hooks and pure logic (SPEC §9.2.9, §10.2).

A directory is checked when it holds at least `roles.min_files` code files directly. Each file
with a role that is not neutral counts on its side: `view` (component, style), `model` (hook,
logic, adapter), or a side of its own. A model file that uses a view of the directory counts on
neither: it puts the views together, and the model side would depend on them if it moved. The
directory is mixed when two sides or more hold at least `roles.min_minority` files each. The largest
side stays (the view side on a tie); the files of the other sides are the ones to move, to where
[folders](folders.py) says.

In the change check, a directory is reported when the change gave it more files to move than it
had, and as better when it has fewer (SPEC §11.3).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import PurePosixPath
from typing import Any

from open_axis.core.area import Area
from open_axis.core.findings import Finding, Location, Measure, fingerprint
from open_axis.maintainability.analysis import Snapshot
from open_axis.roles.classify import MODEL, VIEW, FileRole, Settings
from open_axis.roles.folders import Conventions, Destination, sides_of
from open_axis.roles.javascript import COMPONENT, STYLE
from open_axis.roles.placed import Placed, by_directory
from open_axis.roles.touched import Found, Touched

RULE = "architecture/mixed-roles"
PROPERTY = "file_roles"
RELATED_LIMIT = 5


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
    def files(self) -> list[str]:
        """The paths of its files with a side."""
        return sorted(item.path for items in self.sides.values() for item in items)

    @property
    def leaving(self) -> dict[str, list[FileRole]]:
        """The files of each side that does not stay."""
        return {side: items for side, items in self.sides.items() if side != self.staying}

    @property
    def moving(self) -> list[FileRole]:
        return sorted(
            (item for items in self.leaving.values() for item in items),
            key=lambda item: item.path,
        )


def mixed_directories(snapshot: Snapshot, placed: Placed, settings: Settings) -> list[Mixed]:
    """The directories that mix sides, by path."""
    found = (mixed_of(snapshot, path, files, settings) for path, files in placed.items())
    return [mixed for mixed in found if mixed is not None]


def mixed_of(
    snapshot: Snapshot, directory: str, files: list[FileRole], settings: Settings
) -> Mixed | None:
    """The directory as mixed, from its files with a role, or ``None`` when it does not mix."""
    code_files = sum(1 for item in files if item.code)
    if code_files < settings.min_files:
        return None
    sides = _apart(snapshot, sides_of(files, settings))
    large = [side for side, items in sides.items() if len(items) >= settings.min_minority]
    return Mixed(directory, code_files, sides) if len(large) >= 2 else None  # noqa: PLR2004


def _apart(snapshot: Snapshot, sides: dict[str, list[FileRole]]) -> dict[str, list[FileRole]]:
    """The sides without the model files that use a view beside them."""
    if VIEW not in sides or MODEL not in sides:
        return sides
    views = {item.path for item in sides[VIEW]}
    uses = _uses(snapshot)
    pure = [item for item in sides[MODEL] if not views & uses.get(item.path, set())]
    kept = {**sides, MODEL: pure}
    return {side: items for side, items in kept.items() if items}


def _uses(snapshot: Snapshot) -> dict[str, set[str]]:
    """The modules each module depends on."""

    def compute() -> dict[str, set[str]]:
        found: dict[str, set[str]] = {}
        for edge in snapshot.graph().graph_edges():
            found.setdefault(edge.source, set()).add(edge.target)
        return found

    return snapshot.remembered("module_uses", compute)


def findings(snapshot: Snapshot, placed: Placed, settings: Settings) -> list[Finding]:
    """One finding per mixed directory, weighted by the LOC of the files to move."""
    conventions = Conventions.of(placed, settings)
    return [
        finding(snapshot, mixed, conventions)
        for mixed in mixed_directories(snapshot, placed, settings)
    ]


def severity(snapshot: Snapshot, mixed: Mixed) -> str:
    """`medium` when the directory also holds more code files than the code-breakdown limit."""
    return "medium" if mixed.code_files > snapshot.model.loose_file_limit else "low"


def finding(snapshot: Snapshot, mixed: Mixed, conventions: Conventions) -> Finding:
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
    others = list(mixed.leaving)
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
    """Where one side's files go, and what in the repository that follows."""
    found = conventions.destination(directory, side)
    if found.home is not None:
        return (
            f"the {side} files into {found.path}/, where this repository keeps them ({found.home})"
        )
    if found.exists:
        return f"the {side} files into its subdirectory {found.name}/"
    used = f", a name this repository already uses ({found.example})" if found.example else ""
    return f"the {side} files into a subdirectory such as {found.name}/{used}"


def view(snapshot: Snapshot, settings: Settings, area: Area) -> dict[str, Any]:
    """The mixed directories of an area, most files to move first, with where each side to move
    goes (SPEC §12.6)."""
    placed = by_directory(snapshot, settings)
    conventions = Conventions.of(placed, settings)
    found = sorted(
        (
            mixed
            for mixed in mixed_directories(snapshot, placed, settings)
            if area.holds(mixed.path)
        ),
        key=lambda mixed: (-len(mixed.moving), mixed.path),
    )
    return {
        "mixed_roles": [
            {
                "id": fingerprint(RULE, mixed.path),
                "path": mixed.path,
                "severity": severity(snapshot, mixed),
                "code_files": mixed.code_files,
                "sides": {side: len(items) for side, items in mixed.sides.items()},
                "move": [item.path for item in mixed.moving],
                "destinations": {
                    side: conventions.destination(mixed.path, side).path for side in mixed.leaving
                },
            }
            for mixed in found
        ]
    }


# -- for split proposals (SPEC §9.2.8) ----------------------------------------------------------


@dataclass(frozen=True)
class Separation:
    """What a split proposal starts from, so that it and the finding give one answer: the sides
    that leave a mixed directory, each with its destination, and what stays: its views, its
    styles, and the subdirectory for what the views share."""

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


# -- the change check (SPEC §11.3, ADR 0028) ---------------------------------------------------


@dataclass(frozen=True)
class _Compared:
    """One directory a change touched, mixed or not on each side."""

    path: str
    before: Mixed | None
    after: Mixed | None

    @property
    def counts(self) -> tuple[int, int]:
        """The files to move before and after the change."""
        before, after = (len(side.moving) if side else 0 for side in (self.before, self.after))
        return before, after

    @property
    def worse(self) -> Mixed | None:
        """The directory after the change, when it has more files to move than before."""
        return self.after if self.counts[1] > self.counts[0] else None

    @property
    def better(self) -> Mixed | None:
        """The directory before the change, when it had more files to move than after."""
        return self.before if self.counts[0] > self.counts[1] else None

    @property
    def change(self) -> str:
        if self.worse is not None:
            return "introduced" if self.before is None else "worsened"
        return "fixed" if self.after is None else "improved"

    @property
    def measure(self) -> Measure:
        before, after = self.counts
        return Measure("files_to_move", after, 0, base_value=before)

    @property
    def message(self) -> str:
        """What a change that made the directory better did."""
        before, after = self.counts
        if self.after is None:
            return f"Directory {self.path} no longer mixes roles (it had {before} files to move)."
        return f"Directory {self.path} mixes fewer roles: {after} files to move (was {before})."


@dataclass(frozen=True)
class _Advice:
    """Where the files of a directory a change made mix roles go: read from the whole working
    side, so only when a finding needs it."""

    touched: Touched

    @cached_property
    def conventions(self) -> Conventions:
        touched = self.touched
        return Conventions.of(by_directory(touched.sides[1], touched.settings), touched.settings)


def change_findings(touched: Touched) -> Found:
    """Directories the change made mix sides, or mix more files, and those it made mix fewer,
    located at the files the change touched there."""
    found = _compared(touched)
    advice = _Advice(touched)
    return (
        [_worse(advice, (item, mixed)) for item in found if (mixed := item.worse)],
        [_better(touched, (item, mixed)) for item in found if (mixed := item.better)],
    )


def _compared(touched: Touched) -> list[_Compared]:
    """The directories the change touched, by path."""
    base, work = touched.placed
    return [
        _Compared(
            path,
            mixed_of(touched.sides[0], path, base.get(path, []), touched.settings),
            mixed_of(touched.sides[1], path, work.get(path, []), touched.settings),
        )
        for path in sorted(touched.directories)
    ]


def _worse(advice: _Advice, found: tuple[_Compared, Mixed]) -> Finding:
    """The standing finding, with its advice on where to move the files, located at the changed
    files among those to move."""
    item, after = found
    paths = _located(advice.touched.changed(1), after)
    return replace(
        finding(advice.touched.sides[1], after, advice.conventions),
        location=_at(paths[0], item.path),
        related=tuple(_at(path, item.path) for path in paths[1:][:RELATED_LIMIT]),
        measure=item.measure,
        change=item.change,
    )


def _better(touched: Touched, found: tuple[_Compared, Mixed]) -> Finding:
    """Located at the changed files among those that had to move."""
    item, before = found
    paths = _located(touched.changed(0), before)
    return Finding(
        fingerprint=fingerprint(RULE, item.path),
        rule=RULE,
        model="architecture",
        prop=PROPERTY,
        severity=severity(touched.sides[0], before),
        location=_at(paths[0], item.path),
        related=tuple(_at(path, item.path) for path in paths[1:][:RELATED_LIMIT]),
        measure=item.measure,
        change=item.change,
        message=item.message,
    )


def _located(changed: set[str], found: Mixed) -> list[str]:
    """The changed files among those to move, else the changed files with a side, else the
    files to move."""
    moving = [item.path for item in found.moving]
    return _among(moving, changed) or _among(found.files, changed) or moving


def _among(paths: list[str], changed: set[str]) -> list[str]:
    return [path for path in paths if path in changed]
