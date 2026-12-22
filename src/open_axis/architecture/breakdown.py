"""Code breakdown findings: every directory over the limit of loose files, and in the change
check a change that adds loose files to such a directory, or takes loose files from one
(SPEC §9.2.4, §10.2, §11.3).

A directory's loose files are the source files directly in it, which no subdirectory holds.
Translation catalogues are not counted: a catalogue per part of the application is a list, and
grouping it helps nobody. Defined components are not measured. Agents add files one at a time, so
the check warns at the file that pushed a directory over the limit, or added to one already over
it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from open_axis.core.area import Area
from open_axis.core.findings import Finding, Location, Measure, fingerprint
from open_axis.core.git import Change, FileChange
from open_axis.core.layout import DIRECTORY, tree
from open_axis.core.model import Model
from open_axis.core.rating import stars
from open_axis.maintainability.analysis import Snapshot
from open_axis.roles.classify import is_catalogue

RULE = "architecture/code-breakdown"
PROPERTY = "code_breakdown"
RELATED_LIMIT = 5
_LOW_STARS = 3  # from three stars down to the limit the finding is low
_MEDIUM_STARS = 2  # two stars: medium; one star: high

Loose = dict[str, set[str]]  # directory -> its loose files


def loose_files(snapshot: Snapshot) -> Loose:
    """The loose files of every directory component of a snapshot."""
    placed = tree(snapshot.layout, snapshot.module_loc())
    loose: Loose = {}
    for module, chain in placed.chains.items():
        if placed.kind_of(chain[-1]) == DIRECTORY and not is_catalogue(module):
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
        return self.model.loose_file_limit

    @property
    def severity(self) -> str:
        return severity(self.model, self.before if self.better else self.after)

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


def severity(model: Model, loose: int) -> str:
    """`low` while a directory rates three stars or more, `medium` at two, `high` at one."""
    rated = stars(model.rate_architecture(PROPERTY, loose))
    if rated >= _LOW_STARS:
        return "low"
    return "medium" if rated >= _MEDIUM_STARS else "high"


def standing_findings(snapshot: Snapshot) -> list[Finding]:
    """One finding for every directory with more loose files than the limit, weighted by the
    LOC of its loose files (SPEC §10.2)."""
    model = snapshot.model
    module_loc = snapshot.module_loc()
    total = snapshot.volume().loc
    found = []
    for directory, files in sorted(loose_files(snapshot).items()):
        if len(files) > model.loose_file_limit:
            weight = sum(module_loc.get(path, 0) for path in files) / total if total else 0.0
            found.append(_standing(directory, sorted(files), model, weight))
    return found


def flat_view(snapshot: Snapshot, area: Area) -> dict[str, Any]:
    """The directories of an area over the limit of loose files, most loose files first
    (SPEC §12.6)."""
    model = snapshot.model
    counts = sorted(
        (-len(files), directory)
        for directory, files in loose_files(snapshot).items()
        if len(files) > model.loose_file_limit and area.holds(directory)
    )
    return {
        "loose_file_limit": model.loose_file_limit,
        "flat": [
            {
                "id": fingerprint(RULE, directory),
                "path": directory,
                "loose_files": -count,
                "severity": severity(model, -count),
            }
            for count, directory in counts
        ],
    }


def _standing(directory: str, files: list[str], model: Model, weight: float) -> Finding:
    count = len(files)
    return Finding(
        fingerprint=fingerprint(RULE, directory),
        rule=RULE,
        model="architecture",
        prop=PROPERTY,
        severity=severity(model, count),
        location=_at(files[0], directory),
        related=tuple(_at(path, directory) for path in files[1:][:RELATED_LIMIT]),
        measure=Measure("loose_files", count, model.loose_file_limit),
        weight=weight,
        message=(
            f"Directory {directory} holds {count} loose files; the guideline is at most "
            f"{model.loose_file_limit}. Group its files into subdirectories by purpose: "
            f"`open-axis architecture split {directory}` proposes a grouping."
        ),
    )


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
