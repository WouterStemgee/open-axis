"""The change check: what did this change make worse? (SPEC §11)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from open_axis.architecture import architecture_rules, breakdown, drift
from open_axis.assessment.system import architecture_rules_of, role_lookup
from open_axis.core import git
from open_axis.core.config import Config
from open_axis.core.findings import SECRET_RULE, Finding, counted
from open_axis.core.git import Change
from open_axis.core.layout import layout_of
from open_axis.core.model import Model
from open_axis.maintainability import maintainability_change
from open_axis.maintainability.analysis import (
    Snapshot,
    analyse_sources,
    corrections,
    one_component,
    read_file,
    revision_sources,
    scope_rules,
)
from open_axis.open_source import open_source_change
from open_axis.roles import casing, mixed, modules
from open_axis.roles.classify import settings_of as role_settings
from open_axis.roles.touched import Found, Touched
from open_axis.security import findings_models, scanners
from open_axis.security.builtin_rules import STAND_IN_RULES
from open_axis.security.security import FINDINGS_MODELS, above

# Rules of the architecture model that run on their own, without its verdict (SPEC §11.1): facts
# about the change, unlike a new dependency or a bypassed gateway, which need judgement.
CODE_BREAKDOWN = breakdown.RULE
MIXED_ROLES = mixed.RULE
DEPENDENCY_RULES = (architecture_rules.UNDESIRABLE, architecture_rules.CYCLIC)
ARCHITECTURE_RULES = (CODE_BREAKDOWN, MIXED_ROLES, *DEPENDENCY_RULES)
# The reliability model's rules on stand-in code, which run on their own in the same way: whoever
# wrote a simulated call knows that it is one.
STAND_INS = "stand-ins"
# What a check covers when nobody chooses: `open-axis check`, the git hooks, the MCP tool and,
# unless configured otherwise, the stop hook.
DEFAULT_CHECKS = ("maintainability", *ARCHITECTURE_RULES, "security", STAND_INS, "open-source")
# The checks that each model already includes.
_INCLUDED = {"architecture": ARCHITECTURE_RULES, "reliability": (STAND_INS,)}
# The rules on file roles, a heuristic: their findings never fail a check through `--fail-on`
# with a severity (SPEC §11.4).
ROLE_RULES = (mixed.RULE, modules.RULE, casing.RULE)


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

    @property
    def secrets_unknown(self) -> bool:
        """Whether the secret scanner failed, so the change may hold a secret (SPEC §11.4)."""
        return any(item.model == "security" and item.status == "unknown" for item in self.verdicts)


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
    models: tuple[str, ...] = DEFAULT_CHECKS,
) -> CheckResult:
    """Run the change check for the requested models, and for the `ARCHITECTURE_RULES` and
    `STAND_INS` that are requested without their model."""
    result = CheckResult(change, model.label, [], [], [], [], {})
    check = _Check(repo, config, change, snapshots(repo, change, config, model))
    result.notes += _unmeasured(check)
    for name, run in _CHECKS:
        if name in _requested(models):
            run(check, name, result)
    return result


def _requested(models: tuple[str, ...]) -> tuple[str, ...]:
    """The checks to run: a requested model already includes its rules."""
    included = {name for model in models for name in _INCLUDED.get(model, ())}
    return tuple(name for name in models if name not in included)


@dataclass(frozen=True)
class _Check:
    """What every model's check reads: the repository, its configuration, the change, and the
    snapshots of both sides."""

    repo: Path
    config: Config
    change: Change
    sides: tuple[Snapshot, Snapshot]

    @cached_property
    def touched(self) -> Touched:
        """The change as the role rules see it (SPEC §9.2.9), shared by the checks that read
        roles."""
        return Touched(self.change, self.sides, role_settings(self.config))

    @cached_property
    def drift(self) -> tuple[list[Finding], list[Finding]]:
        """Dependencies the change made worse and better (SPEC §9.2.7)."""
        change, settings = self.change, role_settings(self.config)
        renames = {item.path: item.base_path for item in change.files if item.base_path}
        changed = {item.path for item in change.files} | set(renames.values())
        rules = architecture_rules_of(self.config)
        roles = (role_lookup(self.sides[0], settings), role_lookup(self.sides[1], settings))
        return drift.findings(drift.drift(renames, changed, drift.Sides(*self.sides, rules, roles)))


def _unmeasured(check: _Check) -> list[str]:
    """Notes on the changed files whose units could not be read (SPEC §16.4)."""
    return check.sides[1].unmeasured_notes({item.path for item in check.change.files})


def _check_maintainability(check: _Check, _model: str, result: CheckResult) -> None:
    judged = maintainability_change.check(check.change, check.sides, check.config)
    named, renamed = _role_file_findings(check.touched)
    result.findings += judged.worse + named
    result.unchanged += judged.unchanged
    result.resolved += judged.better + renamed
    result.verdicts.append(Verdict("maintainability", *judged.verdict))
    result.ratings = judged.ratings


def _role_file_findings(touched: Touched) -> Found:
    """The maintainability rules on file roles (SPEC §9.2.9): changed modules that mix more roles
    or fewer, and changed files that break, or stop breaking, their siblings' casing."""
    spread, named = modules.change_findings(touched), casing.change_findings(touched)
    return spread[0] + named[0], spread[1] + named[1]


def _check_findings_model(check: _Check, model: str, result: CheckResult) -> None:
    """Security or reliability findings the change introduced (SPEC §11.3, §11.4): the verdict
    fails on an introduced finding above the model's maximum severity, always on a secret, and
    when the secret scanner failed: nobody knows then whether there is one."""
    repo, config, change = check.repo, check.config, check.change
    note = scanners.secret_scanner_note(config, repo) if model == "security" else None
    if note is not None:
        result.notes.append(note)
    introduced, fixed, unchecked = findings_models.change_findings(
        repo, config, change, check.sides, model=model, content_of=_work_content(repo, change)
    )
    result.findings += introduced
    result.resolved += fixed
    result.notes += unchecked
    objective = str(config.get("objectives", f"{model}_max_severity"))
    verdict = _findings_verdict(model, introduced, objective)
    if unchecked:
        detail = f"secrets were not checked; {verdict.detail}"
        verdict = Verdict(model, "unknown", failed=True, detail=detail)
    result.verdicts.append(verdict)


def _check_stand_ins(check: _Check, _model: str, result: CheckResult) -> None:
    """The reliability model's `STAND_IN_RULES` on their own: findings, and no verdict."""
    introduced, fixed, _ = findings_models.change_findings(
        check.repo, check.config, check.change, check.sides, model="reliability"
    )
    result.findings += [finding for finding in introduced if finding.rule in STAND_IN_RULES]
    result.resolved += [finding for finding in fixed if finding.rule in STAND_IN_RULES]


def _findings_verdict(model: str, introduced: list[Finding], objective: str) -> Verdict:
    status = "worsened" if introduced else "achieved"
    failed = bool(_too_severe(introduced, objective) or _secrets(introduced))
    return Verdict(model, status, failed, _findings_detail(introduced, objective))


def _too_severe(findings: list[Finding], objective: str) -> list[Finding]:
    return [finding for finding in findings if above(finding.severity, objective)]


def _secrets(findings: list[Finding]) -> list[Finding]:
    """Secrets that fail a check: those still critical, so not a test value in test code."""
    return [
        finding
        for finding in findings
        if finding.rule == SECRET_RULE and finding.severity == "critical"
    ]


def _findings_detail(introduced: list[Finding], objective: str) -> str:
    if secrets := _secrets(introduced):
        return f"{counted(len(secrets), 'secret')} introduced"
    if too_severe := _too_severe(introduced, objective):
        return f"{counted(len(too_severe), 'introduced finding')} above {objective}"
    found = counted(len(introduced), "introduced finding")
    return f"{found}, none above {objective}" if introduced else found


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
        detail = f"{_packages(judged.changed)}; not measured: {', '.join(unmeasured)}"
    else:
        found = _packages(judged.changed)
        detail = f"{found}, none above the objectives" if judged.changed else found
    if judged.violations or judged.investigate:
        status = "worsened"
    else:
        status = "unknown" if unmeasured else "achieved"
    result.verdicts.append(Verdict("open-source", status, bool(judged.violations), detail))


def _packages(changed: int) -> str:
    return counted(changed, "added or upgraded package")


def _check_architecture(check: _Check, _model: str, result: CheckResult) -> None:
    """Architecture drift (SPEC §9.2.7); it never fails the check by itself (SPEC §11.4)."""
    result.notes += _cycles_note(check)
    worse, better = check.drift
    loose, tidied = breakdown.findings(check.change, check.sides)
    mixing, sorted_out = mixed.change_findings(check.touched)
    result.findings += worse + loose + mixing
    result.resolved += better + tidied + sorted_out
    status = "worsened" if worse or loose or mixing else "achieved"
    detail = _architecture_detail((worse, loose, mixing))
    result.verdicts.append(Verdict("architecture", status, False, detail))


def _cycles_note(check: _Check) -> list[str]:
    """With one top-level component no cycle can show, which is not the same as having none."""
    only = check.sides[1].only_component()
    return [] if only is None else [f"not run: cycles between components ({one_component(only)})"]


def _architecture_detail(found: tuple[list[Finding], list[Finding], list[Finding]]) -> str:
    """The architecture verdict's detail: what the change introduced or worsened, by kind:
    dependencies, loose files and mixed roles."""
    kinds = ("dependency", "loose-files", "mixed-roles")
    parts = [
        counted(len(items), f"{kind} finding")
        for kind, items in zip(kinds, found, strict=True)
        if items
    ]
    if not parts:
        return "no architecture drift"
    return " and ".join(parts) + (" introduced or worsened; advisory unless --fail-on architecture")


def _check_code_breakdown(check: _Check, _model: str, result: CheckResult) -> None:
    """The architecture model's code-breakdown rule on its own: findings, and no verdict."""
    loose, tidied = breakdown.findings(check.change, check.sides)
    result.findings += loose
    result.resolved += tidied


def _check_mixed_roles(check: _Check, _model: str, result: CheckResult) -> None:
    """The architecture model's mixed-roles rule on its own: findings, and no verdict."""
    mixing, sorted_out = mixed.change_findings(check.touched)
    result.findings += mixing
    result.resolved += sorted_out


def _check_dependency_rule(check: _Check, rule: str, result: CheckResult) -> None:
    """One of the architecture model's `DEPENDENCY_RULES` on its own: findings, and no verdict."""
    result.notes += _cycles_note(check) if rule == architecture_rules.CYCLIC else []
    worse, better = check.drift
    result.findings += [finding for finding in worse if finding.rule == rule]
    result.resolved += [finding for finding in better if finding.rule == rule]


# Each model's check, in the order of their verdicts.
_CHECKS: tuple[tuple[str, Callable[[_Check, str, CheckResult], None]], ...] = (
    ("maintainability", _check_maintainability),
    ("architecture", _check_architecture),
    (CODE_BREAKDOWN, _check_code_breakdown),
    (MIXED_ROLES, _check_mixed_roles),
    *((rule, _check_dependency_rule) for rule in DEPENDENCY_RULES),
    *((name, _check_findings_model) for name in FINDINGS_MODELS),
    (STAND_INS, _check_stand_ins),
    ("open-source", _check_open_source),
)
