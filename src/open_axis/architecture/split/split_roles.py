"""Role groups for split proposals: logic apart from views (SPEC §9.2.8, ADR 0026, ADR 0038).

A directory of a user interface mixes views with the logic they share and the pieces every view
uses (styles, small shared views). People who restructure such a directory move the logic into one
folder (`model/`), the shared pieces into another (`ui/`), and the views into folders per part.
Which files are views and which are logic, and where the ones that leave go, is what the file roles
say (`roles.separate`): the same answer as the `architecture/mixed-roles` finding.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from posixpath import basename, splitext

from open_axis.roles.folders import Destination
from open_axis.roles.separate import Separation

MIN_FILES = 2  # one file makes no role group
_WORD = re.compile(r"[A-Za-z][a-z0-9]*")


@dataclass(frozen=True)
class RoleGroup:
    """Files that leave together because of their role, and the directory they go to."""

    path: str
    name: str
    files: list[str]

    @classmethod
    def of(cls, destination: Destination, files: Iterable[str]) -> RoleGroup:
        """Named after its directory, or after the role-first home it is in (`hooks` for
        `src/hooks/taxes`)."""
        name = basename(destination.home) if destination.home else destination.name
        return cls(destination.path, name, sorted(files))


@dataclass(frozen=True)
class Roles:
    """What role groups read: the candidate files, the references between the component's
    units, and the files much of the component uses."""

    files: list[str]
    references: Iterable[tuple[str, str]]
    shared: set[str]


def role_groups(roles: Roles, separation: Separation | None) -> list[RoleGroup]:
    """The groups of a directory that mixes roles: each side that leaves it, and what its views
    share. Each needs two files. None when it does not mix roles."""
    if separation is None:
        return []
    candidates = set(roles.files)
    groups = [RoleGroup.of(place, files & candidates) for place, files in separation.leaving]
    shared = _shared(roles, (separation.views & candidates, separation.styles & candidates))
    groups.append(RoleGroup.of(separation.shared, shared))
    return [group for group in groups if len(group.files) >= MIN_FILES]


def _shared(roles: Roles, staying: tuple[frozenset[str], frozenset[str]]) -> set[str]:
    """Styles that use no view, and shared views that use no view outside this group: moving
    others would close a cycle."""
    views, styles = staying
    uses = _uses(roles.references)
    chosen = (views & roles.shared) - _kin(views)
    while leaving := {file for file in chosen if uses[file] & (views - chosen)}:
        chosen -= leaving
    return {file for file in styles if not uses[file] & views} | chosen


def _kin(views: Iterable[str]) -> set[str]:
    """Views whose names start with the same word as another view's: they belong to one part."""
    first = Counter(_first_word(file) for file in views)
    return {file for file in views if first[_first_word(file)] > 1}


def _first_word(file: str) -> str:
    found = _WORD.findall(splitext(basename(file))[0])
    return found[0].lower() if found else ""


def _uses(references: Iterable[tuple[str, str]]) -> defaultdict[str, set[str]]:
    uses: defaultdict[str, set[str]] = defaultdict(set)
    for source, target in references:
        uses[source].add(target)
    return uses


def spelled(name: str, folders: Mapping[str, int]) -> str:
    """A group name written as the repository writes a directory of that name, a plural `s`
    ignored: `report` becomes `reports` where the repository has `reports/` and no `report/`."""
    if name in folders:
        return name
    same = [folder for folder in folders if folder.removesuffix("s") == name.removesuffix("s")]
    return max(same, key=lambda folder: (folders[folder], folder), default=name)
