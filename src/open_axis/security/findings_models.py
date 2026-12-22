"""The findings-based models of a repository: security and reliability (SPEC §9.3, §9.4).

Findings come from three sources: Open Axis's built-in rules, the installed scanners, and SARIF
files the user imported (`open-axis import-sarif`, or placed in `.open-axis/sarif/`). Each source
keeps to the model's scope (SPEC §6.3): rules and scanners read production and test code, plus
`include` globs; imported results may also point at other files git knows (Dockerfiles,
infrastructure code); secrets are looked for in every file git knows. `exclude` globs always
apply. Findings are then filtered by the enabled and disabled rules, deduplicated across tools,
and given their triage status before the model is rated.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import NamedTuple

from open_axis.core.config import Config
from open_axis.core.findings import SECRET_RULE, Finding, severity_rank
from open_axis.core.git import Change
from open_axis.maintainability.analysis import Snapshot
from open_axis.security import builtin_rules, manual, scanners
from open_axis.security.builtin_rules import SourceFile
from open_axis.security.deadlines import Deadline, deadlines
from open_axis.security.sarif import SarifError, import_findings, read, sanitized
from open_axis.security.security import (
    FINDINGS_MODELS,
    SECRET_RULES,
    deduplicated,
    masked,
    rating,
)
from open_axis.security.security_models import categorize, scored
from open_axis.security.team_model import model_for
from open_axis.sources.globs import matches_any
from open_axis.sources.scope import Category
from open_axis.triage import triage

SARIF_DIRECTORY = Path(".open-axis") / "sarif"
CODE = (Category.PRODUCTION, Category.TEST)


@dataclass
class ModelFindings:
    """One findings-based model's findings, its rating, notes on what did not run, and the rule
    ID prefixes it analysed (whose triaged findings are `FIXED` when gone)."""

    model: str
    findings: list[Finding] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    scanners: list[str] = field(default_factory=list)
    analysed: list[str] = field(default_factory=list)
    model_name: str = ""  # the security or reliability model that categorises the findings
    model_source: str = ""  # where its CWE mapping comes from (SPEC §9.3.2)
    categories: dict[str, str] = field(default_factory=dict)
    deadlines: list[Deadline] = field(default_factory=list)  # security only (SPEC §9.3.5)

    @property
    def rating(self) -> float:
        return rating(self.findings)


def in_scope(
    snapshot: Snapshot, config: Config, model: str, path: str, *, any_file: bool = False
) -> bool:
    """Whether a file belongs to a model's scope (SPEC §6.3, §9.3.1): code (production and
    test), or with `any_file` also files that are not code, plus `include`, minus `exclude`."""
    item = snapshot.files.get(path)
    if item is None or matches_any(path, tuple(config.get(model, "exclude"))):
        return False
    categories = (*CODE, Category.NON_CODE) if any_file else CODE
    return item.file.category in categories or matches_any(
        path, tuple(config.get(model, "include"))
    )


def secret_scope(snapshot: Snapshot, config: Config, path: str) -> bool:
    """Secrets are looked for in every file git knows, minus `security.exclude`."""
    excluded = matches_any(path, tuple(config.get("security", "exclude")))
    return path in snapshot.files and not excluded


def source_files(snapshot: Snapshot, config: Config, model: str) -> list[SourceFile]:
    """The code files a model's built-in rules read."""
    return [
        SourceFile(item.path, item.file.language.name, item.lines, item.facts.code_lines)
        for item in snapshot.files.values()
        if item.facts is not None
        and item.file.language is not None
        and in_scope(snapshot, config, model, item.path)
    ]


def lines_reader(snapshot: Snapshot, repo: Path) -> scanners.LinesOf:
    """Lines of a file for fingerprints: the analysed text, else the file on disk."""

    def lines_of(path: str) -> Sequence[str] | None:
        item = snapshot.files.get(path)
        if item is not None and item.lines:
            return item.lines
        try:
            return (repo / path).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return None

    return lines_of


@dataclass(frozen=True)
class _Run:
    """One findings model being analysed on the working tree."""

    repo: Path
    config: Config
    snapshot: Snapshot
    model: str

    @property
    def tests(self) -> frozenset[str]:
        return test_paths(self.snapshot)


def test_paths(snapshot: Snapshot) -> frozenset[str]:
    """The files of a snapshot that are test code."""
    return frozenset(
        path for path, item in snapshot.files.items() if item.file.category is Category.TEST
    )


def analyse(
    repo: Path, config: Config, snapshot: Snapshot, model: str, *, run_scanners: bool = True
) -> ModelFindings:
    """Every finding of a findings-based model in the working tree, with triage applied."""
    if model not in FINDINGS_MODELS:
        raise ValueError(f"not a findings-based model: {model}")
    run = _Run(repo, config, snapshot, model)
    result = ModelFindings(model, analysed=[f"{model}/open-axis/"])
    disabled = frozenset(config.get(model, "disabled_rules"))
    found = builtin_rules.scan(source_files(snapshot, config, model), model, disabled)
    lines_of = lines_reader(snapshot, repo)
    if run_scanners:
        found += _scanner_findings(run, lines_of, result)
    imported, notes = imported_findings(repo, model, lines_of)
    found += [finding for finding in imported if _imported_in_scope(snapshot, config, finding)]
    result.notes += notes
    _settle(run, _selected(run, found, lines_of), result)
    return result


def _scanner_findings(
    run: _Run, lines_of: scanners.LinesOf, result: ModelFindings
) -> list[Finding]:
    """Findings of the installed scanners; what ran and their notes go into `result`."""
    snapshot, config, model = run.snapshot, run.config, run.model
    code = tuple(path for path in snapshot.files if in_scope(snapshot, config, model, path))
    everything = tuple(path for path in snapshot.files if secret_scope(snapshot, config, path))
    target = scanners.Target(run.repo, code, lines_of, secret_paths=everything)
    scanned = scanners.scan(target, config, model)
    result.notes += scanned.notes
    result.scanners = scanned.ran
    result.analysed += [
        SECRET_RULE if name == "gitleaks" else f"{model}/{_engine(name)}/" for name in scanned.ran
    ]
    return list(scanned.findings)


def _selected(run: _Run, found: list[Finding], lines_of: scanners.LinesOf) -> list[Finding]:
    """The enabled, deduplicated findings and the manual ones, in location order. Manual
    findings are a reviewer's own: never merged with a tool's, never switched off."""
    selected = deduplicated(enabled(run.config, run.model, found)) + manual.findings(
        manual.read(run.repo), run.model, lines_of
    )
    return sorted(
        selected,
        key=lambda finding: (finding.location.path, finding.location.start_line, finding.rule),
    )


def _settle(run: _Run, ordered: list[Finding], result: ModelFindings) -> None:
    """Categories, triage and, for security, deadlines; and which model categorised them."""
    config, model = run.config, run.model
    result.analysed.append(f"{model}/manual")
    result.findings = triage.apply(_classified(ordered, run), triage.read(run.repo))
    if model == "security":
        result.deadlines = deadlines(run.repo, result.findings, config.get("security", "sla_days"))
    chosen = model_for(config, model, run.repo)
    result.model_name, result.model_source = chosen.name, chosen.source
    result.categories = dict(chosen.categories)


def _imported_in_scope(snapshot: Snapshot, config: Config, finding: Finding) -> bool:
    path = finding.location.path
    if finding.rule == SECRET_RULE:
        return secret_scope(snapshot, config, path)
    return in_scope(snapshot, config, finding.model, path, any_file=True)


def _engine(scanner: str) -> str:
    return "opengrep" if scanner == "semgrep" else scanner


def enabled(config: Config, model: str, found: list[Finding]) -> list[Finding]:
    """Findings of the enabled rules; filtered before deduplication, so a disabled rule never
    takes another tool's finding with it. An entry ending in `/` names every rule under it
    (`security/open-axis-open-source/` for every advisory)."""
    allowed = list(config.get(model, "enabled_rules"))
    disabled = list(config.get(model, "disabled_rules"))
    return [
        finding
        for finding in found
        if not _listed(finding.rule, disabled) and (not allowed or _listed(finding.rule, allowed))
    ]


def _listed(rule: str, entries: list[str]) -> bool:
    """Whether a rule is listed, by its ID or a family ending in `/`; case is ignored, since
    advisory IDs appear in either case."""
    folded = rule.casefold()
    return any(
        folded == entry.casefold() or (entry.endswith("/") and folded.startswith(entry.casefold()))
        for entry in entries
    )


def imported_findings(
    repo: Path, model: str, lines_of: scanners.LinesOf
) -> tuple[list[Finding], list[str]]:
    """Findings from SARIF files in `.open-axis/sarif/<model>/` (security also reads the
    directory itself). Gitleaks results become `security/secret` findings."""
    directory = repo / SARIF_DIRECTORY
    if not _safe_directory(repo, directory) or not _safe_directory(repo, directory / model):
        return [], [f"skipped {SARIF_DIRECTORY.as_posix()}: a symbolic link"]
    files = sorted((directory / model).glob("*.sarif"))
    if model == "security":
        files = sorted(directory.glob("*.sarif")) + files
    found: list[Finding] = []
    notes: list[str] = []
    for file in files:
        if file.is_symlink():
            notes.append(f"skipped {file.name}: a symbolic link")
            continue
        try:
            results = import_findings(read(file), model, repo, lines_of, notes=notes)
        except (OSError, SarifError, ValueError, TypeError, AttributeError) as error:
            notes.append(f"skipped {file.name}: {type(error).__name__}")
            continue
        found += [finding for finding in results if finding.tool != "gitleaks"]
        if model == "security":
            secrets = [finding for finding in results if finding.tool == "gitleaks"]
            found += scanners.secrets(secrets, lines_of)
    return found, notes


def _safe_directory(repo: Path, directory: Path) -> bool:
    """No symbolic link on the way from the repository to a directory that may not exist yet."""
    current = repo
    for part in directory.relative_to(repo).parts:
        current = current / part
        if current.is_symlink():
            return False
    return not current.exists() or _within(current, repo)


def _within(path: Path, repo: Path) -> bool:
    try:
        path.resolve().relative_to(repo.resolve())
    except ValueError:
        return False
    return True


def store_sarif(repo: Path, source: Path, model: str) -> Path:
    """Store an import in `.open-axis/sarif/<model>/`: only what Open Axis reads, so no source
    code or secret it may quote; never through a symbolic link."""
    data = sanitized(read(source))
    directory = repo / SARIF_DIRECTORY / model
    if not _safe_directory(repo, directory):
        raise SarifError(f"{SARIF_DIRECTORY.as_posix()}/{model} passes a symbolic link")
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / (source.stem + ".sarif")
    if target.is_symlink() or not _safe_directory(repo, directory):
        raise SarifError(f"{target.relative_to(repo).as_posix()} is a symbolic link")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(target, flags, 0o644)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return target


@dataclass
class _Side:
    """The built-in rule findings on one version of the changed files, and their lines."""

    found: list[Finding]
    lines: dict[str, Sequence[str]]


@dataclass(frozen=True)
class _ChangeScan:
    """What a change scan needs besides the change: where, how configured, and for which model."""

    repo: Path
    config: Config
    model: str
    kept: dict[str, str]  # changed path -> its path in the base version
    tests: frozenset[str] = frozenset()  # test code in the working version


class ChangeFindings(NamedTuple):
    """What a change introduced and fixed, and why secrets could not be looked for, if so."""

    introduced: list[Finding]
    fixed: list[Finding]
    unchecked: list[str]


def change_findings(  # noqa: PLR0913 - the change, both versions and the model
    repo: Path,
    config: Config,
    change: Change,
    sides: tuple[Snapshot, Snapshot],
    *,
    model: str,
    secrets: bool = True,
    content_of: Callable[[str], bytes | None] | None = None,
) -> ChangeFindings:
    """Findings of a model that a change introduced on its changed lines, and those it removed
    (SPEC §11.3). The built-in rules run on both versions of the changed files; renamed files are
    compared under their new path. Secrets are looked for in the working side of the changed files
    (`content_of`: the staged or committed version) and in the change's commits.

    A finding counts as introduced when its line changed and no finding of the same rule sits on
    an identical line in the base version; as fixed when no finding of its rule sits on an
    identical line in the working version."""
    kept = {
        item.path: item.base_path or item.path for item in change.files if item.status != "deleted"
    }
    scan = _ChangeScan(repo, config, model, kept, test_paths(sides[1]))
    base, work = _scanned(scan, sides[0], use_base=True), _scanned(scan, sides[1], use_base=False)
    committed: list[Finding] = []
    unchecked: list[str] = []
    if model == "security" and secrets:
        committed, unchecked = _secrets(scan, (change, sides[1]), work, content_of)
    introduced = _introduced(scan, change, (base, work))
    introduced += _committed(scan, committed, {finding.fingerprint for finding in introduced})
    fixed = _fixed(scan, (base, work))
    return ChangeFindings(_classified(introduced, scan), _classified(fixed, scan), unchecked)


def _scanned(scan: _ChangeScan, snapshot: Snapshot, *, use_base: bool) -> _Side:
    files = _changed_files(snapshot, scan.config, scan.model, scan.kept, use_base=use_base)
    disabled = frozenset(scan.config.get(scan.model, "disabled_rules"))
    found = builtin_rules.scan(files, scan.model, disabled)
    return _Side(found, {source.path: source.lines for source in files})


def _secrets(
    scan: _ChangeScan,
    target: tuple[Change, Snapshot],
    work: _Side,
    content_of: Callable[[str], bytes | None] | None,
) -> tuple[list[Finding], list[str]]:
    """Add secrets in the changed files to the working side; return those in the commits, and
    notes on what could not be checked."""
    change, snapshot = target
    lines_of = _content_lines(content_of) if content_of else lines_reader(snapshot, scan.repo)
    paths = tuple(path for path in scan.kept if secret_scope(snapshot, scan.config, path))
    found = scanners.Target(scan.repo, paths, lines_of, content_of=content_of)
    in_files = scanners.secrets_in(found, scan.config)
    work.found += in_files.findings
    work.lines.update({path: lines_of(path) or () for path in paths if path not in work.lines})
    if not change.base:
        return [], in_files.notes
    commits = (change.base, change.head or "HEAD")
    in_commits = scanners.change_secrets(scan.repo, scan.config, commits, lines_of)
    return in_commits.findings, sorted({*in_files.notes, *in_commits.notes})


def _introduced(scan: _ChangeScan, change: Change, sides: tuple[_Side, _Side]) -> list[Finding]:
    base, work = sides
    before = Counter(_line_key(finding, base.lines) for finding in base.found)
    return [
        replace(finding, change="introduced")
        for finding in deduplicated(enabled(scan.config, scan.model, work.found))
        if _touched(change, finding) and _line_key(finding, work.lines) not in before
    ]


def _touched(change: Change, finding: Finding) -> bool:
    location = finding.location
    return change.touches(location.path, location.start_line, location.end_line)


def _committed(scan: _ChangeScan, committed: list[Finding], seen: set[str]) -> list[Finding]:
    """Secrets in the change's commits that the changed files do not already show."""
    return [
        replace(finding, change="introduced")
        for finding in deduplicated(enabled(scan.config, scan.model, committed))
        if finding.fingerprint not in seen
    ]


def _fixed(scan: _ChangeScan, sides: tuple[_Side, _Side]) -> list[Finding]:
    base, work = sides
    after = Counter(_line_key(finding, work.lines) for finding in work.found)
    return [
        replace(finding, change="fixed")
        for finding in deduplicated(enabled(scan.config, scan.model, base.found))
        if _line_key(finding, base.lines) not in after
    ]


def _classified(found: list[Finding], scope: _Run | _ChangeScan) -> list[Finding]:
    """Categories from the configured model; for security, the CWE benchmark severity."""
    categorized = categorize(found, model_for(scope.config, scope.model, scope.repo))
    if scope.model != "security":
        return categorized
    rated = scored(categorized, str(scope.config.get("project", "deployment")))
    return [_in_test_code(item) if item.location.path in scope.tests else item for item in rated]


def _in_test_code(finding: Finding) -> Finding:
    """A security finding in test code is at most `low`: the code is not deployed. A secret in a
    provider's token format is the exception: it is a live credential wherever it is written
    (SPEC §9.3.3)."""
    if finding.rule == SECRET_RULE and not scanners.generic_secret(finding):
        return finding
    if severity_rank(finding.severity) <= severity_rank("low"):
        return finding
    return replace(finding, severity="low")


def _content_lines(content_of: Callable[[str], bytes | None]) -> scanners.LinesOf:
    def lines_of(path: str) -> Sequence[str] | None:
        content = content_of(path)
        return None if content is None else content.decode("utf-8", "replace").splitlines()

    return lines_of


def _line_key(finding: Finding, lines: Mapping[str, Sequence[str]]) -> tuple[str, str, str]:
    """A finding's rule, path and flagged line (whitespace normalised; masked for secrets)."""
    text = lines.get(finding.location.path, ())
    line = finding.location.start_line
    if finding.rule in SECRET_RULES:
        flagged = masked(text, line)
    else:
        flagged = " ".join(text[line - 1].split()) if 0 < line <= len(text) else ""
    return (finding.rule, finding.location.path, flagged)


def _changed_files(
    snapshot: Snapshot, config: Config, model: str, kept: Mapping[str, str], *, use_base: bool
) -> list[SourceFile]:
    """The changed files of one version, named by their working path."""
    files = []
    for work_path, base_path in kept.items():
        path = base_path if use_base else work_path
        item = snapshot.files.get(path)
        if item is None or item.facts is None or item.file.language is None:
            continue
        if not in_scope(snapshot, config, model, path):
            continue
        files.append(
            SourceFile(work_path, item.file.language.name, item.lines, item.facts.code_lines)
        )
    return files
