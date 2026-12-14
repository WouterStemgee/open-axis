"""Code breakdown in the change check: a change that adds loose files to a directory over the
limit, or takes loose files from one (SPEC §9.2.4, §11.3).

A directory's loose files are the source files directly in it, which no subdirectory holds.
Defined components are not measured. Agents add files one at a time, so the check warns at the
file that pushed a directory over the limit, or added to one already over it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from open_axis.core.findings import Finding, Location, Measure, fingerprint
from open_axis.core.git import Change, FileChange
from open_axis.core.layout import DIRECTORY, tree
from open_axis.core.model import Model
from open_axis.core.rating import stars
from open_axis.maintainability.analysis import Snapshot

RULE = "architecture/code-breakdown"
PROPERTY = "code_breakdown"
RELATED_LIMIT = 5
_LOW_STARS = 3  # from three stars down to the limit the finding is low; below it, medium

Loose = dict[str, set[str]]  # directory -> its loose files


def loose_files(snapshot: Snapshot) -> Loose:
    """The loose files of every directory component of a snapshot."""
    placed = tree(snapshot.layout, snapshot.module_loc())
    loose: Loose = {}
    for module, chain in placed.chains.items():
        if placed.kind_of(chain[-1]) == DIRECTORY:
            loose.setdefault(chain[-1], set()).add(module)
    return loose


@dataclass
class _Moves:
    """The loose files a change put into each directory and took out of it."""

    added: dict[str, list[str]] = field(default_factory=dict)
    removed: dict[str, list[str]] = field(default_factory=dict)

    @classmethod
    def of(cls, change: Change, sides: tuple[Loose, Loose]) -> _Moves:
        base, work = (_directory_of(loose) for loose in sides)
        moves = cls()
        for item in change.files:
            moves.take(item, (base, work))
        return moves

    def take(self, item: FileChange, directories: tuple[dict[str, str], dict[str, str]]) -> None:
        """Record a changed file that left one directory's loose files or joined another's."""
        old = item.base_path or item.path
        before = directories[0].get(old)
        after = None if item.status == "deleted" else directories[1].get(item.path)
        if before != after:
            _put(self.removed, (before, old))
            _put(self.added, (after, item.path))

    def directories(self) -> list[str]:
        return sorted({*self.added, *self.removed})


def _directory_of(loose: Loose) -> dict[str, str]:
    return {file: directory for directory, files in loose.items() for file in files}


def _put(by_directory: dict[str, list[str]], entry: tuple[str | None, str]) -> None:
    directory, path = entry
    if directory is not None:
        by_directory.setdefault(directory, []).append(path)


@dataclass(frozen=True)
class _Count:
    """One directory's loose files on both sides of a change, and the model that rates them."""

    directory: str
    before: int
    after: int
    model: Model

    @property
    def limit(self) -> int:
        return int(self.model.architecture_limits[PROPERTY][0])

    @property
    def severity(self) -> str:
        """`low` while the directory still rates three stars or more, `medium` below."""
        value = self.before if self.better else self.after
        rated = stars(self.model.rate_architecture(PROPERTY, value))
        return "low" if rated >= _LOW_STARS else "medium"

    @property
    def worse(self) -> bool:
        return self.after > self.limit and self.after > self.before

    @property
    def better(self) -> bool:
        return self.before > self.limit and self.after < self.before

    @property
    def change(self) -> str:
        if self.worse:
            return "introduced" if self.before <= self.limit else "worsened"
        return "fixed" if self.after <= self.limit else "improved"


def findings(
    change: Change, sides: tuple[Snapshot, Snapshot]
) -> tuple[list[Finding], list[Finding]]:
    """Directories the change made worse (more loose files than the limit, and more than
    before) and directories it made better (fewer loose files, from over the limit)."""
    loose = (loose_files(sides[0]), loose_files(sides[1]))
    moves = _Moves.of(change, loose)
    worse: list[Finding] = []
    better: list[Finding] = []
    for directory in moves.directories():
        before, after = (len(side.get(directory, ())) for side in loose)
        count = _Count(directory, before, after, sides[1].model)
        if count.worse:
            worse.append(_finding(count, moves.added[directory]))
        elif count.better:
            better.append(_finding(count, moves.removed[directory]))
    return worse, better


def _finding(count: _Count, files: list[str]) -> Finding:
    """The finding for one directory, located at the first file the change added or removed."""
    paths = sorted(files)
    return Finding(
        fingerprint=fingerprint(RULE, count.directory),
        rule=RULE,
        model="architecture",
        prop=PROPERTY,
        severity=count.severity,
        location=_at(paths[0], count.directory),
        related=tuple(_at(path, count.directory) for path in paths[1:][:RELATED_LIMIT]),
        measure=Measure("loose_files", count.after, count.limit, base_value=count.before),
        change=count.change,
        message=_message(count),
    )


def _at(path: str, directory: str) -> Location:
    return Location(path, 1, 1, None, directory)


def _message(count: _Count) -> str:
    held = (
        f"Directory {count.directory} holds {count.after} loose files (was {count.before}); "
        f"the guideline is at most {count.limit}."
    )
    if not count.worse:
        return held
    return (
        f"{held} Group its files into subdirectories by purpose: "
        f"`open-axis architecture split {count.directory}` proposes a grouping."
    )
