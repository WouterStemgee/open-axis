"""`maintainability/file-name-casing`: a file named in another casing than its siblings of the
same role, such as one kebab-case component among PascalCase ones (SPEC §9.2.9, §10.2).

A file name's stem (the name up to its first dot) has a casing when it says so unambiguously:
PascalCase (`Overview`, `TobBlock`), camelCase (`useTaxData`), kebab-case (`export-lines`) or
snake_case (`export_lines`). A single lower-case word (`model`) fits several and counts for none,
and neither do framework file names (`not-found`, `global-error`). Within one directory and one
role, when at least three files share a casing and they are at least three quarters of the files
with one, each other file is an outlier. Tests, stories and catalogues are not compared: their
names follow what they test, show or translate.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import PurePosixPath

from open_axis.core.findings import Finding, Location, Measure, fingerprint
from open_axis.roles.classify import I18N, STORY, TEST, FileRole
from open_axis.roles.placed import Placed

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
    roles = sorted({item.role for item in files} - _NOT_COMPARED)
    return [
        outlier
        for role in roles
        for outlier in _outliers([item for item in files if item.role == role])
    ]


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
        _finding(directory, outlier)
        for directory, files in placed.items()
        for outlier in outliers(files)
    ]


def _finding(directory: str, outlier: tuple[FileRole, str, int]) -> Finding:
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
