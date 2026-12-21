"""The Swift module each file belongs to (SPEC §9.2.1).

A file belongs to the root nearest above it: a Swift package (a directory with `Package.swift`) or
an Xcode project (a directory with an `*.xcodeproj`).

- In a package, the module is the target whose directory holds the file: a target's `path:` in
  `Package.swift`, else `Sources/<name>` (`Tests/<name>` for a test target). A file in
  `Sources/<name>/` belongs to target `<name>` even when the manifest does not say so plainly.
  Other files of the package belong to no module.
- In an Xcode project, the module is the folder directly below the project's directory, named
  after the folder (`App/` and everything below it); files beside the project form one module.
- Elsewhere, the module is the file's directory.

Package manifests are read as text: they are never run.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass

from open_axis.dependencies.swift.text import blank

_TARGET = re.compile(r"\.(target|executableTarget|testTarget|macro)\s*\(")
_NAME = re.compile(r'\bname\s*:\s*"([^"]+)"')
_PATH = re.compile(r'\bpath\s*:\s*"([^"]+)"')
_PACKAGE = "Package.swift"
_PROJECT = ".xcodeproj/project.pbxproj"


@dataclass(frozen=True, order=True)
class Target:
    """A Swift module: the name other modules import it by, and its directory."""

    name: str
    directory: str


def targets(paths: Iterable[str], config_files: Mapping[str, bytes]) -> dict[str, Target]:
    """The module of each Swift file that belongs to one."""
    roots = _Roots(_packages(config_files), _projects(config_files))
    found = {path: roots.target(path) for path in paths}
    return {path: target for path, target in found.items() if target is not None}


def _packages(config_files: Mapping[str, bytes]) -> dict[str, list[Target]]:
    """The directory of each `Package.swift`, with the targets it declares."""
    return {
        posixpath.dirname(path): _declared(posixpath.dirname(path), data)
        for path, data in config_files.items()
        if posixpath.basename(path) == _PACKAGE
    }


def _projects(config_files: Mapping[str, bytes]) -> set[str]:
    """The directories that hold an Xcode project."""
    return {
        posixpath.dirname(posixpath.dirname(path))
        for path in config_files
        if path.endswith(_PROJECT)
    }


@dataclass(frozen=True)
class _Roots:
    """The repository's Swift packages, with their declared targets, and Xcode projects."""

    packages: Mapping[str, list[Target]]
    projects: set[str]

    def target(self, path: str) -> Target | None:
        root = self._root(path)
        if root is None:
            folder = posixpath.dirname(path)
            return Target(posixpath.basename(folder), folder)
        if root in self.packages:
            return _declared_target(path, self.packages[root]) or _conventional(path, root)
        return _project_target(path, root)

    def _root(self, path: str) -> str | None:
        """The nearest directory above the file that holds a package or a project."""
        roots = (folder for folder in _ancestors(path) if folder in self.packages)
        found = (folder for folder in _ancestors(path) if folder in self.projects)
        return max((*roots, *found), key=len, default=None)


def _declared_target(path: str, declared: list[Target]) -> Target | None:
    """The declared target with the deepest directory above the file."""
    above = [target for target in declared if _inside(path, target.directory)]
    return max(above, key=lambda target: len(target.directory)) if above else None


def _conventional(path: str, root: str) -> Target | None:
    """`Sources/<name>/...`: target `<name>`, also when the manifest does not say so plainly."""
    parts = _relative(path, root).split("/")
    if len(parts) > 2 and parts[0] == "Sources":  # noqa: PLR2004 - Sources/<name>/<file>
        return Target(parts[1], _join(root, f"Sources/{parts[1]}"))
    return None


def _project_target(path: str, root: str) -> Target:
    parts = _relative(path, root).split("/")
    if len(parts) == 1:
        return Target(posixpath.basename(root), root)
    return Target(parts[0], _join(root, parts[0]))


def _declared(root: str, data: bytes) -> list[Target]:
    """The targets a manifest declares, with their directories; calls nested inside a target
    (`.target(name:)` as a dependency) are not targets."""
    text = data.decode("utf-8-sig", "replace")
    code = blank(text)
    found: list[Target] = []
    position = 0
    while (match := _TARGET.search(code, position)) is not None:
        position = _closing(code, match.end())
        target = _target_call(match.group(1), text[match.end() : position])
        if target is not None:
            found.append(Target(target.name, _join(root, target.directory)))
    return found


def _target_call(kind: str, arguments: str) -> Target | None:
    """The target a `.target(...)` call declares, its directory relative to the package."""
    name = _NAME.search(arguments)
    if name is None:
        return None
    path = _PATH.search(arguments)
    if path is not None:
        return Target(name.group(1), posixpath.normpath(path.group(1)))
    folder = "Tests" if kind == "testTarget" else "Sources"
    return Target(name.group(1), f"{folder}/{name.group(1)}")


def _closing(code: str, start: int) -> int:
    """The index just after the parenthesis that closes the call whose arguments start here."""
    depth = 1
    for index in range(start, len(code)):
        depth += {"(": 1, ")": -1}.get(code[index], 0)
        if depth == 0:
            return index + 1
    return len(code)


def _ancestors(path: str) -> Iterator[str]:
    """The directories above a file, nearest first, ending with the repository root `""`."""
    folder = posixpath.dirname(path)
    while folder:
        yield folder
        folder = posixpath.dirname(folder)
    yield ""


def _inside(path: str, directory: str) -> bool:
    return not directory or path.startswith(directory + "/")


def _relative(path: str, root: str) -> str:
    return path[len(root) + 1 :] if root else path


def _join(root: str, relative: str) -> str:
    """A repository-relative directory; the repository root is `""`."""
    joined = posixpath.normpath(posixpath.join(root, relative))
    return "" if joined == posixpath.curdir else joined
