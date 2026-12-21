"""`maintainability/mixed-role-file`: a module whose exports span families of roles, such as hooks
next to pure formatters and an API write (SPEC §9.2.9, §10.2).

The families are React code (component, hook, style), pure logic, and I/O (adapter); types and
constants belong to none. A module's own family is that of its role. It is mixed when it exports at
least two declarations of another family: one helper next to a component is common, a module of
them is two modules.
"""

from __future__ import annotations

from pathlib import PurePosixPath

from open_axis.core.findings import Finding, Location, Measure, fingerprint
from open_axis.maintainability.analysis import Snapshot
from open_axis.roles.classify import FileRole, role_of_exports
from open_axis.roles.javascript import ADAPTER, COMPONENT, HOOK, LOGIC, STYLE, Export

RULE = "maintainability/mixed-role-file"
PROPERTY = "file_roles"
REACT, PURE, IO = "React code", "pure logic", "I/O"
FAMILIES = {COMPONENT: REACT, HOOK: REACT, STYLE: REACT, LOGIC: PURE, ADAPTER: IO}
MIN_OTHERS = 2  # exports of another family that make a module mixed
NAMES_SHOWN = 4
_ADVICE = {
    PURE: "move the pure logic into a module of its own, where it is tested without {without}",
    IO: "move the I/O into an adapter module",
    REACT: "move the React code into a module of its own, next to the views that use it",
}


def families(exports: tuple[Export, ...]) -> dict[str, list[Export]]:
    """A module's exports by family, in the order of their lines."""
    found: dict[str, list[Export]] = {}
    for item in exports:
        family = FAMILIES.get(item.role)
        if family is not None:
            found.setdefault(family, []).append(item)
    return found


def own_family(exports: tuple[Export, ...]) -> str | None:
    return FAMILIES.get(role_of_exports(exports))


def others(exports: tuple[Export, ...]) -> dict[str, list[Export]]:
    """The exports outside the module's own family, when there are enough to make it mixed."""
    own = own_family(exports)
    found = {family: items for family, items in families(exports).items() if family != own}
    return found if sum(map(len, found.values())) >= MIN_OTHERS else {}


def findings(snapshot: Snapshot, roles: dict[str, FileRole]) -> list[Finding]:
    """One finding per production module whose exports span families."""
    return [
        _finding(snapshot, item)
        for path, item in roles.items()
        if item.code and others(item.exports)
    ]


def _finding(snapshot: Snapshot, item: FileRole) -> Finding:
    spread = families(item.exports)
    outside = [export for exports in others(item.exports).values() for export in exports]
    outside.sort(key=lambda export: (export.line, export.name))
    total = snapshot.volume().loc
    component = snapshot.component_of(item.path)
    return Finding(
        fingerprint=fingerprint(RULE, item.path),
        rule=RULE,
        model="maintainability",
        prop=PROPERTY,
        severity="medium" if len(spread) > 2 else "low",  # noqa: PLR2004 all three families
        location=Location(item.path, outside[0].line, outside[0].line, outside[0].name, component),
        related=tuple(
            Location(item.path, export.line, export.line, export.name, component)
            for export in outside[1:][:NAMES_SHOWN]
        ),
        measure=Measure("export_families", len(spread), 1),
        weight=snapshot.module_loc().get(item.path, 0) / total if total else 0.0,
        message=message(item),
    )


def message(item: FileRole) -> str:
    """What the module exports, by family, and what to move."""
    spread = families(item.exports)
    listed = "; ".join(f"{family} ({_names(exports)})" for family, exports in spread.items())
    without = " or ".join(family for family in spread if family != PURE)
    advice = "; ".join(_ADVICE[family].format(without=without) for family in others(item.exports))
    name = PurePosixPath(item.path).name
    return f"{name} exports {listed}. Split it: {advice}."


def _names(exports: list[Export]) -> str:
    names = [export.name or "default" for export in exports]
    more = len(names) - NAMES_SHOWN
    return ", ".join(names[:NAMES_SHOWN]) + (f" and {more} more" if more > 0 else "")
