"""`maintainability/mixed-role-file`: a module whose exports span families of roles, such as hooks
next to pure formatters and an API write (SPEC §9.2.9, §10.2).

The families are React code (component, hook, style), pure logic, and I/O (adapter); types and
constants belong to none. A module's own family is that of its role. An export of another family
that the module's own exports use is their helper: the parser and the cache key of a query belong
beside it. The module is mixed when at least three of its exports are of another family and no
helpers: they are a module of their own.

In the change check, a changed module is reported when its exports spread over more families than
before, or put more declarations outside its own family, and as better when they spread less
(SPEC §11.3).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import PurePosixPath

from open_axis.core.findings import Finding, Location, Measure, fingerprint
from open_axis.maintainability.analysis import Snapshot
from open_axis.roles.classify import FileRole, role_of_exports
from open_axis.roles.javascript import ADAPTER, COMPONENT, HOOK, LOGIC, STYLE, Export
from open_axis.roles.touched import Found, Touched

RULE = "maintainability/mixed-role-file"
PROPERTY = "file_roles"
REACT, PURE, IO = "React code", "pure logic", "I/O"
FAMILIES = {COMPONENT: REACT, HOOK: REACT, STYLE: REACT, LOGIC: PURE, ADAPTER: IO}
MIN_OTHERS = 3  # exports of another family, helpers left out, that make a module mixed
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
    """The exports outside the module's own family that its own do not use, when there are enough
    to make it mixed."""
    own = own_family(exports)
    helpers = {name for item in exports if FAMILIES.get(item.role) == own for name in item.uses}
    apart = tuple(item for item in exports if item.name not in helpers)
    found = {family: items for family, items in families(apart).items() if family != own}
    return found if sum(map(len, found.values())) >= MIN_OTHERS else {}


def spread_of(exports: tuple[Export, ...]) -> dict[str, list[Export]]:
    """What a mixed module holds: its own family, then the others without their helpers."""
    own = own_family(exports)
    return {family: items for family, items in families(exports).items() if family == own} | others(
        exports
    )


def findings(snapshot: Snapshot, roles: dict[str, FileRole]) -> list[Finding]:
    """One finding per production module whose exports span families."""
    return [
        finding(snapshot, item)
        for path, item in roles.items()
        if item.code and others(item.exports)
    ]


def finding(snapshot: Snapshot, item: FileRole) -> Finding:
    spread = spread_of(item.exports)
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
    spread = spread_of(item.exports)
    listed = [f"{family} ({_names(exports)})" for family, exports in spread.items()]
    without = " or ".join(family for family in spread if family != PURE)
    advice = "; ".join(_ADVICE[family].format(without=without) for family in others(item.exports))
    name = PurePosixPath(item.path).name
    return (
        f"{name} exports {listed[0]} and, not used by it, {' and '.join(listed[1:])}. "
        f"Split it: {advice}."
    )


def _names(exports: list[Export]) -> str:
    names = [export.name or "default" for export in exports]
    more = len(names) - NAMES_SHOWN
    return ", ".join(names[:NAMES_SHOWN]) + (f" and {more} more" if more > 0 else "")


# -- the change check (SPEC §11.3, ADR 0028) ---------------------------------------------------

Spread = tuple[int, int]  # families of exports, exports outside the module's own family


def spread(item: FileRole | None) -> Spread:
    """How far a module's exports spread over families; (0, 0) when it does not mix them."""
    outside = others(item.exports) if item is not None and item.code else {}
    if item is None or not outside:
        return 0, 0
    return len(spread_of(item.exports)), sum(map(len, outside.values()))


@dataclass(frozen=True)
class _Compared:
    """One changed module, as a role on each side, and its path in the work."""

    before: FileRole | None
    after: FileRole | None
    path: str | None

    @property
    def spreads(self) -> tuple[Spread, Spread]:
        return spread(self.before), spread(self.after)

    @property
    def worse(self) -> FileRole | None:
        before, after = self.spreads
        return self.after if after > before else None

    @property
    def better(self) -> FileRole | None:
        before, after = self.spreads
        return self.before if before > after else None

    @property
    def measure(self) -> Measure:
        before, after = self.spreads
        return Measure("export_families", after[0], 1, base_value=before[0])

    @property
    def message(self) -> str:
        """What a change that made the module better did."""
        before, after = self.spreads
        name = PurePosixPath(self.path or "").name
        if not after[0]:
            return f"{name} no longer mixes roles."
        return (
            f"{name} mixes fewer roles: {after[1]} exports outside its own family across "
            f"{after[0]} families (was {before[1]} across {before[0]})."
        )


def change_findings(touched: Touched) -> Found:
    """Changed modules whose exports the change spread over more families, or fewer."""
    found = _compared(touched)
    return (
        [_worse(touched, (item, role)) for item in found if (role := item.worse)],
        [_better(touched, (item, role)) for item in found if (role := item.better)],
    )


def _compared(touched: Touched) -> list[_Compared]:
    """The changed files, as roles on both sides."""
    return [
        _Compared(touched.role(0, before), touched.role(1, after), after or before)
        for before, after in touched.paths
    ]


def _worse(touched: Touched, found: tuple[_Compared, FileRole]) -> Finding:
    item, after = found
    change = "worsened" if item.spreads[0][0] else "introduced"
    return replace(finding(touched.sides[1], after), measure=item.measure, change=change)


def _better(touched: Touched, found: tuple[_Compared, FileRole]) -> Finding:
    """The standing finding at the base, located at the module in the work."""
    item, before = found
    standing = finding(touched.sides[0], before)
    component = standing.location.component
    return replace(
        standing,
        location=Location(item.path or before.path, 1, 1, None, component),
        related=(),
        measure=item.measure,
        change="improved" if item.spreads[1][0] else "fixed",
        message=item.message,
    )
