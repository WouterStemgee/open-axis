"""The change check: what did this change make worse? (SPEC §11)."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from pathlib import Path

from spokeshave import architecture_rules, drift, findings_models, git, open_source_change, scanners
from spokeshave.analysis import (
    Snapshot,
    analyse_sources,
    corrections,
    duplication_findings,
    module_finding,
    rated_facts,
    read_file,
    revision_sources,
    scope_rules,
    unit_finding,
)
from spokeshave.config import Config
from spokeshave.duplication import CloneClass
from spokeshave.findings import Finding
from spokeshave.layout import layout_of
from spokeshave.maintainability import MaintainabilityRatings, metric_value
from spokeshave.model import UNIT_PROPERTIES, Model
from spokeshave.rating import Risk, risk_category
from spokeshave.scope import Category
from spokeshave.security import FINDINGS_MODELS, SECRET_RULE, above
from spokeshave.units import Unit

MODELS = ("maintainability", "architecture", "security", "reliability", "open-source")
AVAILABLE_MODELS = ("maintainability", "architecture", "security", "reliability", "open-source")
GROWTH = 1.25
SIMILARITY = 0.7
MAINTAINABILITY_PROPERTIES = (*UNIT_PROPERTIES, "duplication", "module_coupling")


@dataclass(frozen=True)
class Change:
    """The files of a change and their changed line ranges (SPEC §7)."""

    base_ref: str | None
    base: str | None
    files: tuple[git.FileChange, ...]
    lines: dict[str, set[int] | None]  # ``None`` means every line is changed
    staged: bool = False
    head: str | None = None  # a commit as the working side (pre-push), instead of the tree

    def touches(self, path: str, start: int, end: int) -> bool:
        if path not in self.lines:
            return False
        changed = self.lines[path]
        return changed is None or any(start <= line <= end for line in changed)


@dataclass(frozen=True)
class Verdict:
    """A model's verdict on a change (SPEC §11.4)."""

    model: str
    status: str
    failed: bool
    detail: str


@dataclass
class CheckResult:
    """Everything a change check reports."""

    change: Change
    model_label: str
    findings: list[Finding]
    unchanged: list[Finding]
    resolved: list[Finding]
    verdicts: list[Verdict]
    ratings: dict[str, dict[str, float | None]]
    notes: list[str] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return any(verdict.failed for verdict in self.verdicts)


def detect_change(
    repo: Path, base_ref: str | None, *, staged: bool, head: str | None = None
) -> Change:
    """Resolve the base revision and list the change (SPEC §7.1, §7.2).

    The working side is the working tree, the index (`staged`), or a commit (`head`, used by the
    pre-push hook to judge the commits being pushed).
    """
    ref = git.resolve_base_ref(repo, base_ref)
    base = git.merge_base(repo, ref, head or "HEAD") if ref else None
    if base is None:
        paths = list(git.list_tree(repo, head)) if head else git.list_files(repo, staged=staged)
        files = tuple(git.FileChange("added", path, None) for path in paths)
        return Change(ref, None, files, dict.fromkeys(paths, None), staged, head)
    if head is not None:
        return _changes(repo, ref, base, git.Diff(staged=False, head=head))
    with git.diff_session(repo, staged=staged) as diff:
        return _changes(repo, ref, base, diff)


def _changes(repo: Path, ref: str | None, base: str, diff: git.Diff) -> Change:
    files = tuple(git.changed_files(repo, base, diff))
    lines = {
        item.path: _lines(repo, base, item, diff) for item in files if item.status != "deleted"
    }
    return Change(ref, base, files, lines, diff.staged, diff.head)


def _lines(repo: Path, base: str, item: git.FileChange, diff: git.Diff) -> set[int] | None:
    return None if item.status == "added" else git.changed_lines(repo, base, item, diff)


def snapshots(
    repo: Path, change: Change, config: Config, model: Model
) -> tuple[Snapshot, Snapshot]:
    """Analyse the base revision and the working side of the change."""
    rules = scope_rules(config)
    layout = layout_of(config)
    read = _index_reader(repo) if change.staged else _disk_reader(repo)
    base_sources = revision_sources(repo, change.base) if change.base else {}
    if change.head is not None:
        work_sources = revision_sources(repo, change.head)
    else:
        work_sources = _apply(change, base_sources, read)
    fixes = corrections(config)
    base = analyse_sources(base_sources, rules, model, layout, corrections=fixes)
    return base, analyse_sources(work_sources, rules, model, layout, corrections=fixes)


def _disk_reader(repo: Path) -> Callable[[str], bytes | None]:
    return lambda path: read_file(repo / path, path)


def _index_reader(repo: Path) -> Callable[[str], bytes | None]:
    return lambda path: git.index_content(repo, path)


def _apply(
    change: Change, base_sources: dict[str, bytes], read: Callable[[str], bytes | None]
) -> dict[str, bytes]:
    sources = dict(base_sources)
    for item in change.files:
        sources.pop(item.base_path or item.path, None)
        content = None if item.status == "deleted" else read(item.path)
        if content is not None:
            sources[item.path] = content
    return sources


def run_check(
    repo: Path,
    config: Config,
    model: Model,
    change: Change,
    *,
    models: tuple[str, ...] = ("maintainability",),
) -> CheckResult:
    """Run the change check for the requested models; this version measures maintainability.
    Requested models that are not available yet are listed in the notes as not run."""
    notes = [f"not run: {name} arrives in a later release" for name in _unavailable(models)]
    result = CheckResult(change, model.label, [], [], [], [], {}, notes)
    if len(_unavailable(models)) == len(models):
        return result
    check = _Check(repo, config, change, snapshots(repo, change, config, model))
    for name, run in _CHECKS:
        if name in models:
            run(check, name, result)
    return result


def _unavailable(models: tuple[str, ...]) -> list[str]:
    return [name for name in models if name not in AVAILABLE_MODELS]


@dataclass(frozen=True)
class _Check:
    """What every model's check reads: the repository, its configuration, the change, and the
    snapshots of both sides."""

    repo: Path
    config: Config
    change: Change
    sides: tuple[Snapshot, Snapshot]


def _check_maintainability(check: _Check, _model: str, result: CheckResult) -> None:
    base, work = check.sides
    include_tests = bool(check.config.get("scope", "check_tests"))
    comparison = compare(check.change, base, work, include_tests=include_tests)
    ratings = _ratings(check.change, base, work)
    result.findings += comparison.worse
    result.unchanged += comparison.unchanged
    result.resolved += comparison.better
    result.verdicts.append(_maintainability_verdict(ratings, check.config))
    result.ratings = _ratings_table(ratings)


def _check_findings_model(check: _Check, model: str, result: CheckResult) -> None:
    """Security or reliability findings the change introduced (SPEC §11.3, §11.4): the verdict
    fails on an introduced finding above the model's maximum severity, and always on a secret."""
    repo, config, change = check.repo, check.config, check.change
    note = scanners.secret_scanner_note(config, repo) if model == "security" else None
    if note is not None:
        result.notes.append(note)
    introduced, fixed = findings_models.change_findings(
        repo, config, change, check.sides, model=model, content_of=_work_content(repo, change)
    )
    result.findings += introduced
    result.resolved += fixed
    objective = str(config.get("objectives", f"{model}_max_severity"))
    status = "worsened" if introduced else "achieved"
    failed = bool(_too_severe(introduced, objective) or _secrets(introduced))
    result.verdicts.append(Verdict(model, status, failed, _findings_detail(introduced, objective)))


def _too_severe(findings: list[Finding], objective: str) -> list[Finding]:
    return [finding for finding in findings if above(finding.severity, objective)]


def _secrets(findings: list[Finding]) -> list[Finding]:
    return [finding for finding in findings if finding.rule == SECRET_RULE]


def _findings_detail(introduced: list[Finding], objective: str) -> str:
    if secrets := _secrets(introduced):
        return f"{len(secrets)} secret(s) introduced"
    if too_severe := _too_severe(introduced, objective):
        return f"{len(too_severe)} introduced finding(s) above {objective}"
    return f"{len(introduced)} introduced finding(s), none above {objective}"


def _work_content(repo: Path, change: Change) -> Callable[[str], bytes | None] | None:
    """The version of a file the check judges when it is not the working tree: the staged one,
    or the one in the commit being pushed."""
    if change.head is not None:
        head = change.head
        return lambda path: git.show_file(repo, head, path)
    return _index_reader(repo) if change.staged else None


def _check_open_source(check: _Check, _model: str, result: CheckResult) -> None:
    """Added or upgraded dependencies against the objectives (SPEC §11.3, §11.4): the verdict
    fails only on a violation that a newer version fixes."""
    judged = open_source_change.check(check.repo, check.config, check.sides)
    result.findings += judged.findings
    result.notes += judged.notes
    unmeasured = sorted(set(judged.unmeasured))
    if judged.violations:
        detail = f"{len(judged.violations)} fixable: " + "; ".join(judged.violations)
    elif judged.investigate:
        detail = "needs investigation (no fix known): " + "; ".join(judged.investigate)
    elif unmeasured:
        detail = f"{judged.changed} added or upgraded dependency(ies); not measured: " + ", ".join(
            unmeasured
        )
    else:
        detail = f"{judged.changed} added or upgraded dependency(ies), none above the objectives"
    if judged.violations or judged.investigate:
        status = "worsened"
    else:
        status = "unknown" if unmeasured else "achieved"
    result.verdicts.append(Verdict("open-source", status, bool(judged.violations), detail))


def _check_architecture(check: _Check, _model: str, result: CheckResult) -> None:
    """Architecture drift (SPEC §9.2.7); it never fails the check by itself (SPEC §11.4)."""
    change, config = check.change, check.config
    renames = {item.path: item.base_path for item in change.files if item.base_path}
    changed = {item.path for item in change.files} | {
        item.base_path for item in change.files if item.base_path
    }
    rules = architecture_rules.rules_from(
        config.get("architecture", "rules"), config.get("architecture", "layers")
    )
    found = drift.drift(renames, changed, drift.Sides(*check.sides, rules))
    worse, better = drift.findings(found)
    result.findings += worse
    result.resolved += better
    status = "worsened" if worse else "achieved"
    detail = (
        f"{len(worse)} dependency finding(s) introduced or worsened; advisory unless "
        "--fail-on architecture"
        if worse
        else "no architecture drift"
    )
    result.verdicts.append(Verdict("architecture", status, False, detail))


# Each model's check, in the order of their verdicts.
_CHECKS: tuple[tuple[str, Callable[[_Check, str, CheckResult], None]], ...] = (
    ("maintainability", _check_maintainability),
    ("architecture", _check_architecture),
    *((name, _check_findings_model) for name in FINDINGS_MODELS),
    ("open-source", _check_open_source),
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
    for item in change.files:
        before = _side(base, item.base_path or item.path, include_tests=include_tests)
        after = _side(work, item.path, include_tests=include_tests)
        if item.status == "deleted":
            after = _Side(work, item.path, [], ())
        _compare_file(change, before, after, result)
    _compare_duplication(change, base, work, result)
    _compare_coupling(change, base, work, result)
    return result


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
        result.better += _coupling_better(module, base)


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


def _coupling_better(module: _Module, base: Snapshot) -> list[Finding]:
    before, after = module.risks
    if after >= before or module.before is None:
        return []
    finding = module_finding(base, module.base_path, module.before)
    return _changed(finding, "fixed" if after is Risk.LOW else "improved", module.before)


def _changed(finding: Finding | None, change: str, base_value: float | None) -> list[Finding]:
    """The finding, if any, with how the change affected it."""
    return [] if finding is None else [_with_change(finding, change, base_value)]


def _compare_file(change: Change, before: _Side, after: _Side, result: _Comparison) -> None:
    matches = match_units(before.units, before.lines, after.units, after.lines)
    for index, unit in enumerate(after.units):
        partner = before.units[matches[index]] if index in matches else None
        changed = change.touches(after.path, unit.start_line, unit.end_line)
        pair = _UnitPair(before, after, unit, partner, changed)
        for prop in UNIT_PROPERTIES:
            _classify(pair, prop, result)
    matched = set(matches.values())
    for index, unit in enumerate(before.units):
        if index not in matched:
            _record_removed(before, unit, result)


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
        result.better += _improved(measured, fixed=finding is None)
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


def _improved(measured: _Measured, *, fixed: bool) -> list[Finding]:
    """The partner's finding, improved or (when the unit has none) fixed."""
    before = measured.pair.before
    found = unit_finding(before.snapshot, before.path, measured.partner, measured.prop)
    return _changed(found, "fixed" if fixed else "improved", measured.base_value)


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
    return [finding for finding in judged if finding is not None]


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


def _maintainability_verdict(ratings: _Ratings, config: Config) -> Verdict:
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
    return Verdict("maintainability", main.status, failed, detail)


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
