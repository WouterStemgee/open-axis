"""The roles of a snapshot's files, and the directories that hold them (SPEC §9.2.9)."""

from __future__ import annotations

from collections import defaultdict

from open_axis.core.layout import DIRECTORY, tree
from open_axis.maintainability.analysis import AnalysedFile, Snapshot
from open_axis.roles.classify import FileRole, Settings, classify

Placed = dict[str, list[FileRole]]  # directory -> the files with a role directly in it


def file_roles(snapshot: Snapshot, settings: Settings) -> dict[str, FileRole]:
    """The role of every file of a snapshot that has one, by path."""
    known: dict[Settings, dict[str, FileRole]] = snapshot.remembered("roles", dict)
    if settings not in known:
        known[settings] = {
            path: found
            for path, item in sorted(snapshot.files.items())
            if (found := role_of(item, settings)) is not None
        }
    return known[settings]


def _source(lines: tuple[str, ...]) -> str | None:
    return "\n".join(lines) if lines else None


def by_directory(snapshot: Snapshot, settings: Settings) -> Placed:
    """The files with a role in each directory component, each in the directory that holds it
    as a loose file. Defined components are not directories, so their files are left out."""
    roles = file_roles(snapshot, settings)
    placed = tree(snapshot.layout, roles)
    found: Placed = defaultdict(list)
    for path, chain in placed.chains.items():
        if placed.kind_of(chain[-1]) == DIRECTORY:
            found[chain[-1]].append(roles[path])
    return dict(sorted(found.items()))


def directory_of(snapshot: Snapshot) -> dict[str, str]:
    """The directory component that holds each file of a snapshot as a loose file; files of
    defined components are left out."""

    def compute() -> dict[str, str]:
        placed = tree(snapshot.layout, snapshot.files)
        return {
            path: chain[-1]
            for path, chain in placed.chains.items()
            if placed.kind_of(chain[-1]) == DIRECTORY
        }

    return snapshot.remembered("directory_of", compute)


def role_of(item: AnalysedFile, settings: Settings) -> FileRole | None:
    """The role of one analysed file, or ``None`` when it has none."""
    return classify(item.file, _source(item.lines), settings)
