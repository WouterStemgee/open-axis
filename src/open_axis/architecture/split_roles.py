"""Role groups for split proposals: logic apart from views (SPEC §9.2.8, ADR 0025).

A directory of a user interface mixes **views** (components in `.tsx`, `.jsx`, `.vue` or `.svelte`
files) with the **logic** they share (plain scripts and hooks) and the **ui** pieces every view uses
(styles, and views that much of the directory uses). People who restructure such a directory move
the logic into one folder (`model/`), the shared ui pieces into another (`ui/`), and the views
into folders per part. This module finds those roles where they are obvious and names their
folders the way the repository already names them.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from posixpath import basename, splitext

VIEW = "view"
MODEL = "model"
UI = "ui"
VIEW_SUFFIXES = frozenset({".tsx", ".jsx", ".vue", ".svelte"})
SCRIPT_SUFFIXES = frozenset({".ts", ".js", ".mjs", ".cjs", ".mts", ".cts"})
STYLE_WORDS = frozenset({"style", "styles", "theme"})
MIN_FILES = 2  # a role is obvious from this many views and this many other files
# The folder names each role group may take: the one the repository uses most, else the first.
FOLDER_NAMES = {MODEL: ("model", "models", "logic", "domain"), UI: ("ui", "views", "view")}
_HOOK = re.compile(r"use[A-Z0-9]")
_WORD = re.compile(r"[A-Za-z][a-z0-9]*")


@dataclass(frozen=True)
class Roles:
    """What role groups read: the candidate files, the references between the component's
    units, and the files much of the component uses."""

    files: list[str]
    references: Iterable[tuple[str, str]]
    shared: set[str]


def role_of(file: str) -> str | None:
    """A file's role by its name: a view, logic (model) or a style (ui); None when it is no
    script of a user interface."""
    name, suffix = splitext(basename(file))
    if suffix not in VIEW_SUFFIXES | SCRIPT_SUFFIXES:
        return None
    if _last_word(name) in STYLE_WORDS:
        return UI
    if _HOOK.match(name) or suffix in SCRIPT_SUFFIXES:
        return MODEL
    return VIEW


def _last_word(name: str) -> str:
    found = _WORD.findall(name)
    return found[-1].lower() if found else ""


def role_groups(roles: Roles) -> dict[str, list[str]]:
    """The model and ui groups of a directory whose roles are obvious: at least two views, at
    least two other files, and every file a script of a user interface. Logic and styles that
    reference no view, and shared views that reference no other views, join their role's group;
    a role group needs two files. Empty when roles are not obvious."""
    found = _Found({file: role_of(file) for file in roles.files}, _uses(roles.references))
    if not found.obvious():
        return {}
    ui = found.ui(roles.shared)
    model = found.pure(found.of_role(MODEL), found.views | set(ui))  # these would close a cycle
    groups = {MODEL: model, UI: ui}
    return {role: sorted(files) for role, files in groups.items() if len(files) >= MIN_FILES}


@dataclass(frozen=True)
class _Found:
    """The role of each file, and the files each one references."""

    roles: dict[str, str | None]
    uses: Mapping[str, set[str]]

    @property
    def views(self) -> set[str]:
        return set(self.of_role(VIEW))

    def of_role(self, role: str) -> list[str]:
        return [file for file, found in self.roles.items() if found == role]

    def obvious(self) -> bool:
        """Whether every file has a role, and at least two are views and two are not."""
        views = len(self.of_role(VIEW))
        others = len(self.roles) - views
        return None not in self.roles.values() and min(views, others) >= MIN_FILES

    def pure(self, files: list[str], apart: set[str]) -> list[str]:
        """The files that reference none of those set apart."""
        return [file for file in files if not self.uses[file] & apart]

    def ui(self, shared: set[str]) -> list[str]:
        """Styles that use no view, and shared views that use no view outside the ui group."""
        views = self.views
        chosen = (views & shared) - _kin(views)
        while leaving := chosen - set(self.pure(sorted(chosen), views - chosen)):
            chosen -= leaving
        return [*self.pure(self.of_role(UI), views), *chosen]


def _kin(views: set[str]) -> set[str]:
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


def folder_name(role: str, folders: Mapping[str, int]) -> str:
    """The name of a role's folder: the one of its names the repository uses most for
    directories, the first on a tie."""
    names = FOLDER_NAMES[role]
    return max(names, key=lambda name: (folders.get(name, 0), -names.index(name)))


def spelled(name: str, folders: Mapping[str, int]) -> str:
    """A group name written as the repository writes a directory of that name, a plural `s`
    ignored: `report` becomes `reports` where the repository has `reports/` and no `report/`."""
    if name in folders:
        return name
    same = [folder for folder in folders if folder.removesuffix("s") == name.removesuffix("s")]
    return max(same, key=lambda folder: (folders[folder], folder), default=name)
