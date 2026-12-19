"""User cache and state directories (SPEC §17)."""

from __future__ import annotations

import hashlib
import os
import sys
from functools import cache
from pathlib import Path


def _platform_dir(kind: str) -> Path:
    if sys.platform == "win32":
        return (
            Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
            / "open-axis"
            / kind
        )
    if sys.platform == "darwin" and kind == "cache":
        return Path.home() / "Library" / "Caches" / "open-axis"
    variable, fallback = (
        ("XDG_CACHE_HOME", ".cache") if kind == "cache" else ("XDG_STATE_HOME", ".local/state")
    )
    return Path(os.environ.get(variable) or Path.home() / fallback) / "open-axis"


def cache_dir() -> Path:
    """The user cache directory, overridable with ``OPEN_AXIS_CACHE_DIR``."""
    override = os.environ.get("OPEN_AXIS_CACHE_DIR")
    return Path(override) if override else _platform_dir("cache")


def state_dir() -> Path:
    """The user state directory, overridable with ``OPEN_AXIS_STATE_DIR``."""
    override = os.environ.get("OPEN_AXIS_STATE_DIR")
    return Path(override) if override else _platform_dir("state")


@cache
def source_fingerprint(directory: Path) -> str:
    """A hash of the Python source under ``directory``, names included.

    Cache keys carry it beside the version, because every development build has the same version:
    without it, a fix to an extractor would read back facts that the code before the fix cached.
    """
    digest = hashlib.sha256()
    for path in sorted(directory.rglob("*.py"), key=lambda p: p.relative_to(directory).as_posix()):
        digest.update(f"{path.relative_to(directory).as_posix()}\0".encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:16]
