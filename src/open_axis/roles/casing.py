"""`maintainability/file-name-casing`: a file named in another casing than its siblings of the
same role, such as one kebab-case component among PascalCase ones (SPEC §9.2.9, §10.2).

A file name's stem (the name up to its first dot) has a casing when it says so unambiguously:
PascalCase (`Overview`, `TobBlock`), camelCase (`useTaxData`), kebab-case (`export-lines`) or
snake_case (`export_lines`). A single lower-case word (`model`) fits several and counts for none,
and neither do framework file names (`not-found`, `global-error`). Within one directory and one
role, when at least three files share a casing and they are at least three quarters of the files
with one, each other file is an outlier. Tests, stories and catalogues are not compared: their
names follow what they test, show or translate.

In the change check, a changed file that breaks its siblings' casing and did not at the base is
introduced; one that broke it and no longer does is fixed (SPEC §11.3).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import replace
from pathlib import PurePosixPath

from open_axis.core.findings import Finding, Location, Measure, fingerprint
from open_axis.roles.classify import I18N, STORY, TEST, FileRole
from open_axis.roles.javascript import COMPONENT, HOOK, HOOK_NAME
from open_axis.roles.placed import Placed
from open_axis.roles.touched import Found, Touched

RULE = "maintainability/file-name-casing"
PROPERTY = "file_name_casing"
PASCAL, CAMEL, KEBAB, SNAKE = "PascalCase", "camelCase", "kebab-case", "snake_case"
MIN_SHARED = 3
SHARE = 0.75
_NOT_COMPARED = frozenset({TEST, STORY, I18N})
_CASINGS = (
    (PASCAL, re.compile(r"^[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]*)*$")),
    (CAMEL, re.compile(r"^[a-z][a-z0-9]*(?:[A-Z][a-z0-9]*)+$")),
    (KEBAB, re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)+$")),
    (SNAKE, re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$")),
)
# Names a framework gives files, whatever the project's own casing (Next.js app router).
FRAMEWORK_NAMES = frozenset(
    {
        "global-error",
        "not-found",
        "global-not-found",
        "opengraph-image",
        "twitter-image",
        "apple-icon",
    }
)
_WORDS = re.compile(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])")


def stem(path: str) -> str:
    return PurePosixPath(path).name.split(".")[0]


def casing(name: str) -> str | None:
    """The casing a file name's stem is written in, or ``None`` when it is not clear."""
    if name in FRAMEWORK_NAMES:
        return None
    return next((label for label, pattern in _CASINGS if pattern.match(name)), None)


def outliers(files: list[FileRole]) -> list[tuple[FileRole, str, int]]:
    """Files in another casing than the one most files of their role in the directory share,
    each with that casing and how many share it."""
    kinds = {item.path: _kind(item) for item in files}
    return [
        outlier
        for kind in sorted(set(kinds.values()) - _NOT_COMPARED)
        for outlier in _outliers([item for item in files if kinds[item.path] == kind])
    ]


def _kind(item: FileRole) -> str:
    """The files a name is compared with: those of its role, but a file named after a hook with
    hooks, also when what the hook returns makes it a view."""
    return HOOK if HOOK_NAME.match(stem(item.path)) and item.role == COMPONENT else item.role


def _outliers(files: list[FileRole]) -> list[tuple[FileRole, str, int]]:
    """The outliers among files of one role."""
    known = [(item, label) for item in files if (label := casing(stem(item.path))) is not None]
    counts = Counter(label for _, label in known)
    if not counts:
        return []
    common, shared = max(sorted(counts.items()), key=lambda pair: pair[1])
    if shared < MIN_SHARED or shared < SHARE * len(known):
        return []
    return [(item, common, shared) for item, label in known if label != common]


def renamed(path: str, target: str) -> str:
    """The file name written in another casing: `tob-declaration.tsx` → `TobDeclaration.tsx`."""
    name = PurePosixPath(path).name
    words: list[str] = [str(word).lower() for word in _WORDS.findall(stem(path))]
    rest = name[len(stem(path)) :]
    joined = {
        PASCAL: "".join(word.capitalize() for word in words),
        CAMEL: words[0] + "".join(word.capitalize() for word in words[1:]),
        KEBAB: "-".join(words),
        SNAKE: "_".join(words),
    }
    return joined[target] + rest


def findings(placed: Placed) -> list[Finding]:
    """One `low` finding per outlier."""
    return [
        finding(directory, outlier)
        for directory, files in placed.items()
        for outlier in outliers(files)
    ]


def finding(directory: str, outlier: tuple[FileRole, str, int]) -> Finding:
    item, common, shared = outlier
    name = PurePosixPath(item.path).name
    return Finding(
        fingerprint=fingerprint(RULE, item.path),
        rule=RULE,
        model="maintainability",
        prop=PROPERTY,
        severity="low",
        location=Location(item.path, 1, 1, None, directory),
        measure=Measure("siblings_in_casing", shared, 0),
        message=(
            f"{name} is a {item.role} named in {casing(stem(item.path))}; the {shared} other "
            f"{item.role} files in {directory} are named in {common}. "
            f"Rename it {renamed(item.path, common)}."
        ),
    )


# -- the change check (SPEC §11.3, ADR 0028) ---------------------------------------------------

Outlier = tuple[str, tuple[FileRole, str, int]]  # its directory; the file, common casing, count
Outliers = dict[str | None, Outlier]  # by path


def _by_path(placed: Placed) -> Outliers:
    return {
        outlier[0].path: (directory, outlier)
        for directory, files in placed.items()
        for outlier in outliers(files)
    }


def change_findings(touched: Touched) -> Found:
    """Introduced at a changed file that now breaks its siblings' casing, fixed at one that
    broke it at the base and no longer does."""
    found = (_by_path(touched.placed[0]), _by_path(touched.placed[1]))
    return _introduced(touched, found), _fixed(touched, found)


def _introduced(touched: Touched, found: tuple[Outliers, Outliers]) -> list[Finding]:
    was, now = found
    return [
        replace(finding(*now[after]), change="introduced")
        for before, after in touched.paths
        if after in now and before not in was
    ]


def _fixed(touched: Touched, found: tuple[Outliers, Outliers]) -> list[Finding]:
    was, now = found
    return [
        _fixed_at(was[before], after)
        for before, after in touched.paths
        if before in was and after not in now
    ]


def _fixed_at(outlier: Outlier, path: str | None) -> Finding:
    """The standing finding at the base, located at the file's new name."""
    directory, (item, common, _shared) = outlier
    name = PurePosixPath(item.path).name
    return replace(
        finding(*outlier),
        location=Location(path or item.path, 1, 1, None, directory),
        change="fixed",
        message=(
            f"{name} no longer breaks the {common} names of the {item.role} files in {directory}."
        ),
    )
