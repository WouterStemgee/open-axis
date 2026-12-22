"""File roles and the findings on them (SPEC §9.2.9, ADR 0025).

Every file gets a role from its path and source text ([classify](classify.py)). Three rules read
the roles: a directory that mixes view and model files (`architecture/mixed-roles`), a module
whose exports span roles (`maintainability/mixed-role-file`), and a file named in another casing
than its siblings of the same role (`maintainability/file-name-casing`).
"""

from __future__ import annotations

from open_axis.core.findings import Finding
from open_axis.maintainability.analysis import Snapshot
from open_axis.roles import casing, mixed, modules
from open_axis.roles.classify import Settings
from open_axis.roles.placed import by_directory, file_roles


def directory_findings(snapshot: Snapshot, settings: Settings) -> list[Finding]:
    """The directories that mix roles: a rule of the architecture model."""
    return mixed.findings(snapshot, by_directory(snapshot, settings), settings)


def file_findings(snapshot: Snapshot, settings: Settings) -> list[Finding]:
    """The rules of the maintainability model on roles: modules that mix them, and file names."""
    return [
        *modules.findings(snapshot, file_roles(snapshot, settings)),
        *casing.findings(by_directory(snapshot, settings)),
    ]
