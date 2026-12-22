"""Reading and writing inside the analysed repository (SPEC §16.4, §16.8).

A repository can contain symbolic links, tracked ones included, that lead anywhere on the disk.
Every write into the repository goes through this module, which refuses a path that passes a link
or ends up outside the repository, and so do reads whose text reaches a report or an agent.
"""

# open-axis: accept maintainability/module-coupling -- every writer uses this one check on purpose

from __future__ import annotations

import os
from pathlib import Path

_NO_FOLLOW = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)


class UnsafePathError(ValueError):
    """A path of the repository that passes a symbolic link or leads outside it."""


def inside(repo: Path, relative: Path) -> Path | None:
    """A path of the repository, or ``None`` when it, or a directory on the way to it, is a
    symbolic link, or when it leads outside the repository. It does not have to exist."""
    current = repo
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            return None
    return current if current.resolve().is_relative_to(repo.resolve()) else None


def checked(repo: Path, relative: Path) -> Path:
    """Like `inside`, but an unsafe path is an ``UnsafePathError``."""
    target = inside(repo, relative)
    if target is None:
        raise UnsafePathError(
            f"{relative.as_posix()} is a symbolic link, passes one or leads outside the "
            "repository; Open Axis does not write through it"
        )
    return target


def read(repo: Path, relative: Path, limit: int = -1) -> bytes | None:
    """At most `limit` bytes of a file of the repository (-1: all), or ``None`` when it is not a
    regular file or not safely inside the repository."""
    target = inside(repo, relative)
    if target is None or not target.is_file():
        return None
    with target.open("rb") as handle:
        return handle.read(limit)


def write(repo: Path, relative: Path, text: str) -> Path:
    """Write a file of the repository, replacing it at once."""
    target = checked(repo, relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    replace(target, text)
    return target


def append(repo: Path, relative: Path, text: str) -> None:
    """Add text to a file of the repository on a line of its own: a last line without a newline
    is ended first. What the file held stays byte for byte."""
    target = checked(repo, relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(target, os.O_RDWR | os.O_CREAT | os.O_APPEND | _NO_FOLLOW, 0o644)
    with os.fdopen(descriptor, "ab+") as handle:
        if handle.seek(0, os.SEEK_END):
            handle.seek(-1, os.SEEK_END)
            text = text if handle.read(1) == b"\n" else f"\n{text}"
        # A lone surrogate (an argument that was not UTF-8) becomes its JSON escape.
        handle.write(text.encode("utf-8", "backslashreplace"))


def replace(target: Path, text: str) -> None:
    """Write a file through a temporary one beside it, so a failure never leaves a broken file
    and a link at the target is replaced, not followed."""
    temporary = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NO_FOLLOW
    try:
        with os.fdopen(os.open(temporary, flags, 0o644), "wb") as handle:
            handle.write(text.encode("utf-8", "backslashreplace"))
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
