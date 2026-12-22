"""The maintainability check of a change: which units, clones and modules it made worse or better,
and the verdict on its changed code (SPEC §11.3, §11.4)."""

from __future__ import annotations

import math
from collections.abc import Callable, Collection
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from functools import cached_property
from typing import TypeVar

from open_axis.core.config import Config
from open_axis.core.findings import Finding, Location
from open_axis.core.git import Change, FileChange
from open_axis.core.model import UNIT_PROPERTIES
from open_axis.core.rating import Risk, risk_category
from open_axis.maintainability.analysis import (
    Snapshot,
    duplication_findings,
    module_finding,
    rated_facts,
    unit_finding,
)
from open_axis.maintainability.duplication import CloneClass
from open_axis.maintainability.maintainability import MaintainabilityRatings, metric_value
from open_axis.maintainability.units import Unit
from open_axis.sources.scope import Category

GROWTH = 1.25
SIMILARITY = 0.7
_T = TypeVar("_T")
MOVE_PAIRS = 10_000  # above this, units are paired across files only by name
MAINTAINABILITY_PROPERTIES = (*UNIT_PROPERTIES, "duplication", "module_coupling")


@dataclass(frozen=True)
class Judged:
    """The maintainability check of a change: findings by outcome, the verdict and the ratings."""

    worse: list[Finding]
    unchanged: list[Finding]
    better: list[Finding]
    verdict: tuple[str, bool, str]  # status, failed, detail
    ratings: dict[str, dict[str, float | None]]


def check(change: Change, sides: tuple[Snapshot, Snapshot], config: Config) -> Judged:
    """Compare both sides of a change and judge its changed code against the objectives."""
    base, work = sides
    include_tests = bool(config.get("scope", "check_tests"))
    comparison = compare(change, base, work, include_tests=include_tests)
    ratings = _ratings(change, base, work)
    return Judged(
        comparison.worse,
        comparison.unchanged,
        comparison.better,
        _verdict(ratings, config),
        _ratings_table(ratings),
    )


@dataclass
class _Comparison:
    worse: list[Finding] = field(default_factory=list)
    unchanged: list[Finding] = field(default_factory=list)
    better: list[Finding] = field(default_factory=list)


@dataclass(frozen=True)
class _Side:
    """One version of a changed file."""

    snapshot: Snapshot
    path: str
    units: list[Unit]
    lines: tuple[str, ...]


def _side(snapshot: Snapshot, path: str, *, include_tests: bool) -> _Side:
    item = snapshot.files.get(path)
    facts = rated_facts(item)
    if item is not None and facts is None and include_tests and item.file.category is Category.TEST:
        facts = item.facts
    if item is None or facts is None:
        return _Side(snapshot, path, [], ())
    return _Side(snapshot, path, list(facts.units), item.lines)


def compare(
    change: Change, base: Snapshot, work: Snapshot, *, include_tests: bool = False
) -> _Comparison:
    """Classify every unit and clone the change touched (SPEC §11.3)."""
    result = _Comparison()
    leftovers = _Leftovers()
    versions = _Versions(base, work, include_tests)
    for item in change.files:
        before, after = versions.of(item)
        leftovers.add(*_compare_file(change, before, after, result))
    leftovers.classify(change, result)
    _compare_duplication(change, base, work, result)
    _compare_coupling(change, base, work, result)
    return result


@dataclass(frozen=True)
class _Versions:
    """Both snapshots of a change, and whether test code is compared."""

    base: Snapshot
    work: Snapshot
    include_tests: bool

    @cached_property
    def unmeasured(self) -> frozenset[str]:
        return frozenset(self.work.unmeasured())

    def of(self, item: FileChange) -> tuple[_Side, _Side]:
        """The base and working versions of a changed file; both empty when the working one
        could not be read, so its units do not look removed."""
        if item.path in self.unmeasured:
            return _Side(self.base, item.path, [], ()), _Side(self.work, item.path, [], ())
        before = _side(self.base, item.base_path or item.path, include_tests=self.include_tests)
        if item.status == "deleted":
            return before, _Side(self.work, item.path, [], ())
        return before, _side(self.work, item.path, include_tests=self.include_tests)


def _deleted_modules(
    change: Change, base: Snapshot, fan_in: dict[str, int], result: _Comparison
) -> None:
    """A deleted module no longer carries its coupling: its finding is fixed."""
    for item in change.files:
        before = fan_in.get(item.path) if item.status == "deleted" else None
        finding = module_finding(base, item.path, before) if before is not None else None
        if finding is not None and before is not None:
            result.better.append(_with_change(finding, "fixed", before))


def _compare_coupling(change: Change, base: Snapshot, work: Snapshot, result: _Comparison) -> None:
    """Modules whose fan-in crossed a risk category because of the change (SPEC §11.3)."""
    edges = work.model.risk_edges["module_coupling"]
    base_fan_in = base.graph().fan_in()
    work_fan_in = work.graph().fan_in()
    renamed = {item.path: item.base_path for item in change.files if item.base_path}
    _deleted_modules(change, base, base_fan_in, result)
    for path, value in sorted(work_fan_in.items()):
        base_path = renamed.get(path, path)
        module = _Module(path, base_path, base_fan_in.get(base_path), value, edges)
        result.worse += _coupling_worse(module, work)
        result.better += _coupling_better(module, (base, work))


@dataclass(frozen=True)
class _Module:
    """A module's fan-in before and after the change, under its path on each side."""

    path: str
    base_path: str
    before: int | None
    after: int
    edges: tuple[int, int, int]

    @property
    def risks(self) -> tuple[Risk, Risk]:
        """The risk categories before (a new module's is low) and after the change."""
        return risk_category(self.before or 0, self.edges), risk_category(self.after, self.edges)


def _coupling_worse(module: _Module, work: Snapshot) -> list[Finding]:
    before, after = module.risks
    finding = module_finding(work, module.path, module.after) if after > before else None
    kind = "introduced" if before is Risk.LOW else "worsened"
    return _changed(finding, kind, module.before)


def _coupling_better(module: _Module, sides: tuple[Snapshot, Snapshot]) -> list[Finding]:
    """Fixed: the module's finding as it was. Improved: its finding as it is now."""
    before, after = module.risks
    if after >= before or module.before is None:
        return []
    if after is Risk.LOW:
        return _changed(
            module_finding(sides[0], module.base_path, module.before), "fixed", module.before
        )
    return _changed(module_finding(sides[1], module.path, module.after), "improved", module.before)


def _changed(finding: Finding | None, change: str, base_value: float | None) -> list[Finding]:
    """The finding, if any, with how the change affected it."""
    return [] if finding is None else [_with_change(finding, change, base_value)]


@dataclass(frozen=True)
class _Placed:
    """A unit in one version of a file."""

    side: _Side
    unit: Unit

    def tokens(self) -> list[str]:
        return _body(self.side.lines, self.unit)

    def pair_with(self, origin: _Placed | None, change: Change) -> _UnitPair:
        """This working-tree unit with the base unit it came from, if any."""
        before = origin.side if origin else self.side
        partner = origin.unit if origin else None
        changed = change.touches(self.side.path, self.unit.start_line, self.unit.end_line)
        return _UnitPair(before, self.side, self.unit, partner, changed)


def _compare_file(
    change: Change, before: _Side, after: _Side, result: _Comparison
) -> tuple[list[_Placed], list[_Placed]]:
    """Classify the units matched within one file; return the working-tree units left without a
    partner and the base units no working-tree unit matched."""
    matches = match_units(before.units, before.lines, after.units, after.lines)
    for index, unit in enumerate(after.units):
        if index in matches:
            origin = _Placed(before, before.units[matches[index]])
            _classify_all(_Placed(after, unit).pair_with(origin, change), result)
    new = [_Placed(after, unit) for unit in _except(after.units, matches)]
    gone = [_Placed(before, unit) for unit in _except(before.units, set(matches.values()))]
    return new, gone


def _except(items: list[_T], taken: Collection[int]) -> list[_T]:
    """The items whose index is not taken."""
    return [item for index, item in enumerate(items) if index not in taken]


@dataclass
class _Leftovers:
    """Units no unit matched within their own file: moved from another file, new, or removed."""

    added: list[_Placed] = field(default_factory=list)
    removed: list[_Placed] = field(default_factory=list)

    def add(self, new: list[_Placed], gone: list[_Placed]) -> None:
        self.added += new
        self.removed += gone

    def classify(self, change: Change, result: _Comparison) -> None:
        """Compare moved units with their old copies (SPEC §11.2); the rest are new or removed."""
        partners = _moved_partners(self.added, self.removed)
        for index, item in enumerate(self.added):
            origin = self.removed[partners[index]] if index in partners else None
            _classify_all(item.pair_with(origin, change), result)
        for item in _except(self.removed, set(partners.values())):
            _record_removed(item.side, item.unit, result)


@dataclass(frozen=True)
class _MoveRule:
    """A rule for pairing units across files; `named` rules only look at units of the same name."""

    match: Callable[[Unit, Unit], bool]
    named: bool = True


def _any_name(_unit: Unit, _other: Unit) -> bool:
    return True


def _moved_partners(added: list[_Placed], removed: list[_Placed]) -> dict[int, int]:
    """Pair new units with removed units of other files whose bodies are similar: the same
    signature first, then the same name, then (when at most `MOVE_PAIRS` pairs are possible) any
    name. Returns added index -> removed index."""
    search = _MoveSearch(added, removed)
    rules = _MOVE_RULES if len(added) * len(removed) <= MOVE_PAIRS else _NAMED_MOVE_RULES
    for rule in rules:
        for index in range(len(added)):
            search.pair(index, rule)
    return search.partners


class _MoveSearch:
    """Partners found so far; tokens and body similarities computed once, when needed."""

    def __init__(self, added: list[_Placed], removed: list[_Placed]) -> None:
        self.partners: dict[int, int] = {}
        self._added, self._removed = added, removed
        self._available = set(range(len(removed)))
        self._named: dict[str, list[int]] = {}
        for index, item in enumerate(removed):
            self._named.setdefault(item.unit.name, []).append(index)
        self._tokens: dict[tuple[bool, int], list[str]] = {}
        self._known: dict[tuple[int, int], float] = {}

    def pair(self, index: int, rule: _MoveRule) -> None:
        """Give a new unit its partner under `rule`: the most similar body at or above the
        threshold, then the first removed unit by path and line."""
        if index in self.partners:
            return
        kept = [(-ratio, self._at(other), other) for ratio, other in self._scored(index, rule)]
        if kept:
            chosen = min(kept)[2]
            self.partners[index] = chosen
            self._available.discard(chosen)

    def _scored(self, index: int, rule: _MoveRule) -> list[tuple[float, int]]:
        scored = [(self._ratio(index, other), other) for other in self._candidates(index, rule)]
        return [(ratio, other) for ratio, other in scored if ratio >= SIMILARITY]

    def _candidates(self, index: int, rule: _MoveRule) -> list[int]:
        unit = self._added[index].unit
        pool = self._named.get(unit.name, []) if rule.named else sorted(self._available)
        return [o for o in pool if o in self._available and rule.match(unit, self._removed[o].unit)]

    def _at(self, other: int) -> tuple[str, int]:
        item = self._removed[other]
        return item.side.path, item.unit.start_line

    def _ratio(self, index: int, other: int) -> float:
        if (index, other) not in self._known:
            ours, theirs = self._body(True, index), self._body(False, other)
            self._known[index, other] = _similarity(ours, theirs)
        return self._known[index, other]

    def _body(self, new: bool, index: int) -> list[str]:
        if (new, index) not in self._tokens:
            self._tokens[new, index] = (self._added if new else self._removed)[index].tokens()
        return self._tokens[new, index]


def _similarity(ours: list[str], theirs: list[str]) -> float:
    """The `SequenceMatcher` ratio of two token lists, or 0 when a cheap bound rules it out."""
    matcher = SequenceMatcher(None, ours, theirs, autojunk=False)
    if matcher.real_quick_ratio() < SIMILARITY or matcher.quick_ratio() < SIMILARITY:
        return 0.0
    return matcher.ratio()


def _classify_all(pair: _UnitPair, result: _Comparison) -> None:
    for prop in UNIT_PROPERTIES:
        _classify(pair, prop, result)


@dataclass(frozen=True)
class _UnitPair:
    """A working-tree unit, the base unit it matched (if any), and whether the change touched it."""

    before: _Side
    after: _Side
    unit: Unit
    partner: Unit | None
    changed: bool


def match_units(
    base: list[Unit], base_lines: tuple[str, ...], work: list[Unit], work_lines: tuple[str, ...]
) -> dict[int, int]:
    """Match working-tree units to base units (SPEC §11.2); returns work index -> base index.

    Distances compare a base unit's start line, moved through the diff between the two versions,
    with the working unit's start line, so code inserted above does not change the pairing.
    """
    moved = line_mapper(base_lines, work_lines)
    available = set(range(len(base)))
    matches: dict[int, int] = {}
    for rule in (_same_signature, _same_name, _similar_body(base_lines, work_lines)):
        for index, unit in enumerate(work):
            candidates = [other for other in sorted(available) if rule(unit, base[other])]
            if index in matches or not candidates:
                continue
            chosen = min(
                candidates,
                key=lambda other: (
                    abs(moved(base[other].start_line) - unit.start_line),
                    base[other].name,
                ),
            )
            matches[index] = chosen
            available.discard(chosen)
    return matches


def line_mapper(base_lines: tuple[str, ...], work_lines: tuple[str, ...]) -> Callable[[int], int]:
    """Map a base line number to where that line (or its gap) is in the working file."""
    blocks = SequenceMatcher(None, base_lines, work_lines, autojunk=False).get_matching_blocks()

    def moved(line: int) -> int:
        index = line - 1
        offset = 0
        for start, target, size in blocks:
            if start > index:
                break
            if index < start + size:
                return target + (index - start) + 1
            offset = (target + size) - (start + size)
        return line + offset

    return moved


def _same_signature(unit: Unit, other: Unit) -> bool:
    return unit.name == other.name and unit.parameters == other.parameters


def _same_name(unit: Unit, other: Unit) -> bool:
    return unit.name == other.name


_NAMED_MOVE_RULES = (_MoveRule(_same_signature), _MoveRule(_same_name))
_MOVE_RULES = (*_NAMED_MOVE_RULES, _MoveRule(_any_name, named=False))


def _similar_body(
    base_lines: tuple[str, ...], work_lines: tuple[str, ...]
) -> Callable[[Unit, Unit], bool]:
    def rule(unit: Unit, other: Unit) -> bool:
        ours = _body(work_lines, unit)
        theirs = _body(base_lines, other)
        return SequenceMatcher(None, ours, theirs, autojunk=False).ratio() >= SIMILARITY

    return rule


def _body(lines: tuple[str, ...], unit: Unit) -> list[str]:
    return " ".join(lines[unit.start_line - 1 : unit.end_line]).split()


def _classify(pair: _UnitPair, prop: str, result: _Comparison) -> None:
    """How the change affected one property of a working-tree unit: introduced, worsened or
    unchanged as its finding, or improved or fixed as its partner's."""
    finding = unit_finding(pair.after.snapshot, pair.after.path, pair.unit, prop)
    if pair.partner is None:
        result.worse += _changed(finding, "introduced", None)
        return
    measured = _Measured.of(pair, pair.partner, prop)
    if measured.risk < measured.base_risk:
        result.better += _improved(measured, finding)
    elif finding is not None and pair.changed:
        _record_changed(measured, finding, result)


def _record_changed(measured: _Measured, finding: Finding, result: _Comparison) -> None:
    """A changed unit's finding: worsened, or unchanged when it did not grow enough."""
    if measured.worsened:
        result.worse.append(_with_change(finding, "worsened", measured.base_value))
    else:
        result.unchanged.append(_with_change(finding, "unchanged", measured.base_value))


@dataclass(frozen=True)
class _Measured:
    """One property of a working-tree unit and its base partner: values and risk categories."""

    pair: _UnitPair
    partner: Unit
    prop: str
    value: int
    base_value: int
    edges: tuple[int, int, int]

    @classmethod
    def of(cls, pair: _UnitPair, partner: Unit, prop: str) -> _Measured:
        value, base_value = metric_value(pair.unit, prop), metric_value(partner, prop)
        edges = pair.after.snapshot.model.risk_edges[prop]
        return cls(pair, partner, prop, value, base_value, edges)

    @property
    def risk(self) -> Risk:
        return risk_category(self.value, self.edges)

    @property
    def base_risk(self) -> Risk:
        return risk_category(self.base_value, self.edges)

    @property
    def worsened(self) -> bool:
        """A higher risk category, or a value grown by more than a quarter."""
        return self.risk > self.base_risk or self.value > self.base_value * GROWTH


def _improved(measured: _Measured, finding: Finding | None) -> list[Finding]:
    """The unit's finding as it is now, improved, or (when it has none) its partner's, fixed."""
    if finding is not None:
        return [_with_change(finding, "improved", measured.base_value)]
    before = measured.pair.before
    found = unit_finding(before.snapshot, before.path, measured.partner, measured.prop)
    return _changed(found, "fixed", measured.base_value)


def _record_removed(before: _Side, unit: Unit, result: _Comparison) -> None:
    for prop in UNIT_PROPERTIES:
        finding = unit_finding(before.snapshot, before.path, unit, prop)
        if finding is not None:
            result.better.append(_with_change(finding, "fixed", metric_value(unit, prop)))


def _with_change(finding: Finding, change: str, base_value: float | None) -> Finding:
    measure = replace(finding.measure, base_value=base_value) if finding.measure else None
    return replace(finding, change=change, measure=measure)


def _compare_duplication(
    change: Change, base: Snapshot, work: Snapshot, result: _Comparison
) -> None:
    """Clone classes the change introduced or grew, and those it removed."""
    result.worse += _duplication_worse(change, base, work)
    result.better += _duplication_fixed(change, base, work)


def _duplication_worse(change: Change, base: Snapshot, work: Snapshot) -> list[Finding]:
    """Touched clone classes with a window the base did not have (introduced), or with more
    redundant lines than the base classes they share windows with (worsened)."""
    clones = _BaseClones.of(base)
    pairs = zip(duplication_findings(work), work.duplication.classes, strict=True)
    judged = [clones.judged(finding, clone) for finding, clone in pairs if _touched(change, clone)]
    return [_at_changed_copy(change, work, finding) for finding in judged if finding is not None]


COPIES_SHOWN = 3


def _at_changed_copy(change: Change, work: Snapshot, finding: Finding) -> Finding:
    """The finding at the copy the change wrote most of, naming the other copies (SPEC §11.3)."""
    copies = (finding.location, *finding.related)
    changed = max(copies, key=lambda copy: _changed_lines(change, copy))
    others = tuple(replace(copy, component=None) for copy in copies if copy is not changed)
    shown = [f"{copy.path}:{copy.start_line}" for copy in others[:COPIES_SHOWN]]
    more = len(others) - len(shown)
    places = ", ".join(shown) + (f" and {more} more" if more else "")
    return replace(
        finding,
        location=replace(changed, component=work.component_of(changed.path)),
        related=others,
        message=f"{finding.message} Also at {places}.",
    )


def _changed_lines(change: Change, place: Location) -> int:
    """How many lines of a place the change added or modified."""
    lines = change.lines.get(place.path, set())
    if lines is None:  # the whole file is new
        return place.end_line - place.start_line + 1
    return sum(place.start_line <= line <= place.end_line for line in lines)


def _touched(change: Change, clone: CloneClass) -> bool:
    return any(change.touches(i.path, i.start_line, i.end_line) for i in clone.instances)


@dataclass(frozen=True)
class _BaseClones:
    """The base's clone classes, and the class each duplicated window belongs to."""

    classes: list[CloneClass]
    owner: dict[str, int]

    @classmethod
    def of(cls, base: Snapshot) -> _BaseClones:
        classes = base.duplication.classes
        owner = {digest: i for i, clone in enumerate(classes) for digest in clone.window_hashes}
        return cls(classes, owner)

    def judged(self, finding: Finding, clone: CloneClass) -> Finding | None:
        if any(digest not in self.owner for digest in clone.window_hashes):
            return _with_change(finding, "introduced", None)
        before = self.redundant_before(clone)
        return _with_change(finding, "worsened", before) if clone.redundant_loc > before else None

    def redundant_before(self, clone: CloneClass) -> int:
        """The redundant lines of the base classes that share a window with `clone`."""
        shared = {self.owner[digest] for digest in clone.window_hashes}
        return sum(self.classes[index].redundant_loc for index in shared)


def _duplication_fixed(change: Change, base: Snapshot, work: Snapshot) -> list[Finding]:
    """Base clone classes in a changed file with no window left in the working tree."""
    windows = _windows(work)
    paths = {item.base_path or item.path for item in change.files}
    pairs = zip(duplication_findings(base), base.duplication.classes, strict=True)
    return [
        _with_change(finding, "fixed", None)
        for finding, clone in pairs
        if windows.isdisjoint(clone.window_hashes) and _in_any(clone, paths)
    ]


def _windows(snapshot: Snapshot) -> set[str]:
    """Every duplicated window of a snapshot."""
    return {digest for clone in snapshot.duplication.classes for digest in clone.window_hashes}


def _in_any(clone: CloneClass, paths: set[str]) -> bool:
    return any(instance.path in paths for instance in clone.instances)


@dataclass(frozen=True)
class _Ratings:
    system_at_base: MaintainabilityRatings | None
    changed_before: MaintainabilityRatings | None
    changed_after: MaintainabilityRatings | None
    new_and_changed: MaintainabilityRatings | None
    production_changed: bool


def _ratings(change: Change, base: Snapshot, work: Snapshot) -> _Ratings:
    modified = [item for item in change.files if item.status in ("modified", "renamed")]
    production_changed = _production_changed(change, base, work)
    return _Ratings(
        system_at_base=base.code_ratings(),
        changed_before=_rate_paths(base, [item.base_path or item.path for item in modified]),
        changed_after=_rate_paths(work, [item.path for item in modified]),
        new_and_changed=_rate_paths(work, _kept_paths(change)),
        production_changed=production_changed,
    )


def _kept_paths(change: Change) -> list[str]:
    """The changed files that are still there, under their working-tree paths."""
    return [item.path for item in change.files if item.status != "deleted"]


def _base_paths(change: Change) -> list[str]:
    """The changed files that were there before, under their base paths."""
    return [item.base_path or item.path for item in change.files if item.status != "added"]


def _production_changed(change: Change, base: Snapshot, work: Snapshot) -> bool:
    """Whether the change touched rated code on either side."""
    return any(_has_code(work, path) for path in _kept_paths(change)) or any(
        _has_code(base, path) for path in _base_paths(change)
    )


def _has_code(snapshot: Snapshot, path: str) -> bool:
    facts = rated_facts(snapshot.files.get(path))
    return facts is not None and facts.loc > 0


def _rate_paths(snapshot: Snapshot, paths: list[str]) -> MaintainabilityRatings | None:
    return snapshot.code_ratings(paths)


def _rating(ratings: MaintainabilityRatings | None, prop: str | None = None) -> float | None:
    if ratings is None:
        return None
    if prop is None:
        return ratings.overall
    result = ratings.properties.get(prop)
    return result.rating if result else None


@dataclass(frozen=True)
class _Outcome:
    """The evaluation of one objective: its status and the ratings compared."""

    status: str
    before: float | None = None
    after: float | None = None
    before_label: str = "changed code"


def _verdict(ratings: _Ratings, config: Config) -> tuple[str, bool, str]:
    """The status, whether the check fails, and the detail (SPEC §11.4)."""
    objective = float(
        config.get("objectives", "new_and_changed_code")
        or config.get("objectives", "maintainability")
    )
    main = _evaluate(ratings, None, objective)
    failures = [
        f"{prop} worsened"
        for prop in MAINTAINABILITY_PROPERTIES
        if (target := config.get("objectives", prop)) is not None
        and _evaluate(ratings, prop, float(target)).status == "worsened"
    ]
    failed = main.status == "worsened" or bool(failures)
    detail = "; ".join([_describe(main, ratings, objective), *failures])
    return main.status, failed, detail


def _evaluate(ratings: _Ratings, prop: str | None, target: float) -> _Outcome:
    """Achieved, or else improved, unchanged or worsened (SPEC §11.4)."""
    new_and_changed = _rating(ratings.new_and_changed, prop)
    if not ratings.production_changed or new_and_changed is None:
        return _Outcome("unknown")
    if _truncate(new_and_changed) >= target:
        return _Outcome("achieved")
    if ratings.changed_before is not None and ratings.changed_after is not None:
        before, after = _rating(ratings.changed_before, prop), _rating(ratings.changed_after, prop)
        return _Outcome(_delta(before, after), before, after)
    base = _rating(ratings.system_at_base, prop)
    return _Outcome(_delta(base, new_and_changed), base, new_and_changed, "system")


def _delta(before: float | None, after: float | None) -> str:
    if before is None or after is None:
        return "unknown"
    before_t, after_t = _truncate(before), _truncate(after)
    if after_t < before_t:
        return "worsened"
    return "improved" if after_t > before_t else "unchanged"


def _truncate(value: float) -> float:
    return math.floor(value * 100 + 1e-9) / 100


def _shown(value: float | None) -> str:
    return "n/a" if value is None else f"{math.floor(value * 10 + 1e-9) / 10:.1f}"


def _describe(outcome: _Outcome, ratings: _Ratings, objective: float) -> str:
    rating = _shown(_rating(ratings.new_and_changed))
    if outcome.status == "unknown" and not ratings.production_changed:
        return "no production code changed"
    if outcome.status == "unknown" and _rating(ratings.new_and_changed) is None:
        return "the change only removed production code"
    if outcome.status in ("achieved", "unknown"):
        reason = "" if outcome.status == "achieved" else "; no base revision to compare with"
        return f"new and changed code {rating}, objective {objective:.1f}{reason}"
    change = f"{_shown(outcome.before)} → {_shown(outcome.after)}"
    return f"{outcome.before_label} {change}, objective {objective:.1f}"


def _ratings_table(ratings: _Ratings) -> dict[str, dict[str, float | None]]:
    columns = {
        "system_at_base": ratings.system_at_base,
        "changed_code_before": ratings.changed_before,
        "new_and_changed_code": ratings.new_and_changed,
    }
    rows: list[str | None] = [None, *MAINTAINABILITY_PROPERTIES]
    return {
        row or "maintainability": {name: _rating(value, row) for name, value in columns.items()}
        for row in rows
    }
