"""Third-party code copied into the repository instead of declared (SPEC §9.5.1)."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import PurePosixPath

from open_axis.inventory import Dependency
from open_axis.maintainability.analysis import LIBRARY_CATEGORIES, Snapshot

# Build-tool launchers checked in on purpose: not third-party code the system uses.
_TOOLING = frozenset({"gradle-wrapper.jar", "maven-wrapper.jar"})
_JAR = re.compile(r"^(?P<name>[A-Za-z][\w.-]*?)-(?P<version>\d[\w.]*)\.jar$")
_JS_HEADER = re.compile(
    r"^/\*[!*]?\s*(?:@license\s+)?(?P<name>[A-Za-z][\w.\-]{1,40})\s+(?:JavaScript Library\s+)?"
    r"v?(?P<version>\d+\.\d+(?:\.\d+)?)"
)


def unmanaged(files: Mapping[str, Sequence[str] | None]) -> list[Dependency]:
    """Third-party files copied into the repository: `.jar` and `.dll` files, and JavaScript
    libraries recognised by their header comment (SPEC §9.5.1)."""
    found = []
    for path, lines in sorted(files.items()):
        name = PurePosixPath(path).name
        if name in _TOOLING:
            continue
        if name.endswith(".jar"):
            match = _JAR.match(name)
            found.append(
                Dependency(
                    "generic",
                    match["name"] if match else name.removesuffix(".jar"),
                    match["version"] if match else None,
                    path,
                    managed=False,
                )
            )
        elif name.endswith(".dll"):
            found.append(
                Dependency("generic", name.removesuffix(".dll"), None, path, managed=False)
            )
        elif name.endswith(".js") and lines:
            header = next((line for line in lines[:5] if line.strip()), "")
            match = _JS_HEADER.match(header.strip())
            if match:
                found.append(
                    Dependency(
                        "generic", match["name"].lower(), match["version"], path, managed=False
                    )
                )
    return found


# Build output and dependency folders: binaries there are not copies someone checked in.
_BUILD_FOLDERS = frozenset(
    {"node_modules", ".venv", "venv", "target", "build", "dist", ".gradle", "bin", "obj", ".git"}
)


def unmanaged_candidates(snapshot: Snapshot) -> list[str]:
    """Paths that may hold copied third-party code: production or vendored files outside
    dependency and build folders."""
    return [
        path
        for path, item in snapshot.files.items()
        if path.endswith((".jar", ".dll", ".js"))
        and item.file.category in LIBRARY_CATEGORIES
        and not _BUILD_FOLDERS.intersection(PurePosixPath(path).parts[:-1])
    ]


def head_lines(snapshot: Snapshot, path: str) -> list[str] | None:
    """The first lines of a file, from the analysed text or the stored head of a script."""
    item = snapshot.files.get(path)
    if item is not None and item.lines:
        return list(item.lines[:5])
    head = snapshot.script_heads.get(path)
    return head.decode("utf-8", "replace").splitlines()[:5] if head else None
