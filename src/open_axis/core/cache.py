"""User cache and state directories (SPEC §17)."""

from __future__ import annotations

import os
import sys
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
