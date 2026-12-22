"""Whole-system analysis: ratings, risk profiles and refactoring candidates (SPEC §9.1)."""

from __future__ import annotations

import json
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

from open_axis import __version__, roles
from open_axis.architecture import architecture, architecture_rules, breakdown, history
from open_axis.architecture.architecture import ArchitectureResult, Evidence, Settings
from open_axis.architecture.standing import Standing
from open_axis.core import git
from open_axis.core.area import Area, area_of
from open_axis.core.config import Config
from open_axis.core.findings import SCHEMA_VERSION, SEVERITIES, Finding, severity_rank
from open_axis.core.layout import layout_of, tree
from open_axis.core.model import Model
from open_axis.core.rating import PERCENT, star_text
from open_axis.maintainability.analysis import (
    Snapshot,
    analyse_sources,
    corrections,
    duplication_findings,
    entanglement_findings,
    independence_findings,
    module_coupling_findings,
    one_component,
    scope_rules,
    unit_findings,
    working_tree_sources,
)
from open_axis.maintainability.maintainability import MaintainabilityRatings
from open_axis.open_source import open_source
from open_axis.open_source.open_source import OpenSourceResult
from open_axis.open_source.risk.assess import settings_of
from open_axis.open_source.risk.findings import VULNERABILITY_RULE, vulnerability_findings
from open_axis.open_source.risk.ratings import UNRATED, risk_counts
from open_axis.roles.classify import Settings as RoleSettings
from open_axis.roles.classify import settings_of as role_settings
from open_axis.roles.placed import file_roles
from open_axis.security import findings_models as findings_models_module
from open_axis.security.deadlines import summary
from open_axis.security.findings_models import ModelFindings, enabled
from open_axis.security.security import FINDINGS_MODELS, OPEN_STATUSES
from open_axis.security.security_models import categorize
from open_axis.security.team_model import model_for
from open_axis.sources.scope import Category
from open_axis.triage import triage

Commits = list[history.Commit] | None  # None: not measured


@dataclass(frozen=True)
class SystemResult:
    """The analysis of the working tree."""

    snapshot: Snapshot
    revision: str | None
    ratings: MaintainabilityRatings
    findings: list[Finding]
    repo: Path | None = None
    config: Config | None = None
    models: dict[str, ModelFindings] = field(default_factory=dict)
    open_source: OpenSourceResult | None = None
    commits: Future[Commits] | None = None  # the git history, when it was read ahead

    @cached_property
    def architecture(self) -> ArchitectureResult | None:
        """The architecture model, computed on first use: it reads the git history."""
        if self.repo is None or self.config is None:
            return None
        if self.commits is None:
            return analyse_architecture(self.repo, self.config, self.snapshot)
        return _architecture_of(self.config, self.snapshot, self.commits.result())

    @property
    def production_loc(self) -> int:
        return self.snapshot.volume().loc

    @property
    def test_code_ratio(self) -> float | None:
        production = self.production_loc
        return PERCENT * self.snapshot.loc_of(Category.TEST) / production if production else None


def working_snapshot(repo: Path, config: Config, model: Model) -> Snapshot:
    """The analysis of every file of the working tree."""
    return analyse_sources(
        working_tree_sources(repo),
        scope_rules(config),
        model,
        layout_of(config),
        corrections=corrections(config),
    )


def architecture_rules_of(
    config: Config, snapshot: Snapshot | None = None
) -> list[architecture_rules.Rule]:
    """The configured architecture rules and layers; with a snapshot, bound to its file roles,
    which rules on roles read (SPEC §9.2.7)."""
    rules = architecture_rules.rules_from(
        config.get("architecture", "rules"), config.get("architecture", "layers")
    )
    if snapshot is None:
        return rules
    return architecture_rules.bind(rules, role_lookup(snapshot, role_settings(config)))


def chains_of(snapshot: Snapshot) -> dict[str, list[str]]:
    """Each module's chain of components, from the outermost (SPEC §4)."""
    placed = tree(snapshot.layout, snapshot.graph().modules)
    return placed.chains


def repository_area(snapshot: Snapshot, path: str | None) -> Area:
    """The area a path names among every file of the repository, code or not."""
    return area_of(tree(snapshot.layout, snapshot.files).chains, path)


def standing_dependencies(config: Config, snapshot: Snapshot) -> Standing:
    """The undesirable, cyclic and unstable dependencies, each reported once."""
    rules = architecture_rules_of(config, snapshot)
    return Standing.of(snapshot.graph(), rules, snapshot.component_of, chains_of(snapshot))


def architecture_findings(config: Config, snapshot: Snapshot) -> list[Finding]:
    """Every finding of the architecture model on a whole system (SPEC §10.2)."""
    return [
        *standing_dependencies(config, snapshot).findings(),
        *breakdown.standing_findings(snapshot),
        *roles.directory_findings(snapshot, role_settings(config)),
    ]


def role_lookup(snapshot: Snapshot, settings: RoleSettings) -> architecture_rules.RoleOf:
    """The role of a snapshot's file, classified on the first question."""

    def role_of(path: str) -> str | None:
        found = file_roles(snapshot, settings).get(path)
        return None if found is None else found.role

    return role_of


def analyse_repository(
    repo: Path,
    config: Config,
    model: Model,
    *,
    findings_models: tuple[str, ...] = FINDINGS_MODELS,
    rate_architecture: bool = False,
) -> SystemResult:
    """Analyse every file of the working tree. `findings_models` chooses which findings-based
    models (security, reliability) run: they can run external scanners. With
    `rate_architecture`, git reads the history those ratings need while the rest runs."""
    commits = _read_ahead(repo, config) if rate_architecture else None
    snapshot = working_snapshot(repo, config, model)
    models = {
        name: findings_models_module.analyse(repo, config, snapshot, name)
        for name in findings_models
    }
    health = open_source.analyse(snapshot, settings_of(config, repo))
    if "security" in models:
        _add_vulnerabilities(repo, config, models["security"], health)
    findings = [
        *_own_findings(config, snapshot),
        *(finding for result in models.values() for finding in result.findings),
        *health.findings,
    ]
    findings.sort(
        key=lambda f: (-(f.weight or 0.0), f.location.path, f.location.start_line, f.rule)
    )
    return SystemResult(
        snapshot,
        git.head(repo),
        snapshot.ratings(),
        findings,
        repo,
        config,
        models,
        health,
        commits,
    )


def _read_ahead(repo: Path, config: Config) -> Future[Commits]:
    """The git history, read by a thread that mostly waits for git."""
    pool = ThreadPoolExecutor(1)
    reading = pool.submit(_commits, repo, architecture_settings(config))
    pool.shutdown(wait=False)
    return reading


def _commits(repo: Path, settings: Settings, identities: dict[str, str] | None = None) -> Commits:
    if not settings.process_metrics:
        return None
    return history.commits(repo, settings.history_months, identities)


def _own_findings(config: Config, snapshot: Snapshot) -> list[Finding]:
    """The findings of the maintainability and architecture models."""
    return [
        *unit_findings(snapshot),
        *duplication_findings(snapshot),
        *module_coupling_findings(snapshot),
        *independence_findings(snapshot),
        *entanglement_findings(snapshot),
        *architecture_findings(config, snapshot),
        *roles.file_findings(snapshot, role_settings(config)),
    ]


def architecture_settings(config: Config) -> Settings:
    """The architecture model's settings from configuration."""
    return Settings(
        layout=layout_of(config),
        utility=tuple(config.get("architecture", "utility")),
        process_metrics=bool(config.get("architecture", "process_metrics")),
        history_months=int(config.get("architecture", "history_months")),
    )


def analyse_architecture(
    repo: Path,
    config: Config,
    snapshot: Snapshot,
    *,
    process: bool = True,
    identities: dict[str, str] | None = None,
) -> ArchitectureResult:
    """The architecture model of a snapshot of the working tree (SPEC §9.2). Without `process`
    the git history is not read: enough for views that need no ratings. `identities` is filled
    with the authors behind the opaque keys, for `--show-authors` only."""
    commits = _commits(repo, architecture_settings(config), identities) if process else None
    return _architecture_of(config, snapshot, commits)


def _architecture_of(config: Config, snapshot: Snapshot, commits: Commits) -> ArchitectureResult:
    return architecture.analyse(
        snapshot.graph(),
        snapshot.module_loc(),
        snapshot.model,
        architecture_settings(config),
        evidence=Evidence(commits, snapshot.data_coupling()),
    )


def ratings_dict(result: SystemResult) -> dict[str, Any]:
    """Ratings, risk profiles and volume as a JSON-ready dictionary."""
    ratings = result.ratings
    return {
        "model": result.snapshot.model.label,
        "maintainability": ratings.overall,
        "sub_characteristics": ratings.sub_characteristics,
        "properties": {
            name: {"rating": value.rating, "risk_profile": value.profile, "value": value.value}
            for name, value in ratings.properties.items()
        },
        "not_measured": sorted(not_measured(result)),
        "not_measured_reasons": not_measured(result),
        "unmeasured_files": result.snapshot.unmeasured(),
        "dependencies": _dependencies_dict(result),
        "volume": {
            "production_loc": result.production_loc,
            "by_language": dict(result.snapshot.volume().loc_by_language),
        },
        "test_code_ratio": result.test_code_ratio,
        "accepted_findings": accepted_counts(result.findings),
        "architecture": architecture_dict(result.architecture, _rule_count(result)),
        **{name: findings_model_dict(found) for name, found in result.models.items()},
        "open_source": _open_source_ratings(result.open_source),
    }


def accepted_counts(findings: list[Finding]) -> dict[str, dict[str, int]]:
    """`ACCEPTED` findings per model and property: risks deliberately left as is (SPEC §10.4)."""
    counts: dict[str, dict[str, int]] = {}
    for finding in findings:
        if finding.status == "ACCEPTED":
            per_model = counts.setdefault(finding.model, {})
            prop = finding.prop or finding.rule
            per_model[prop] = per_model.get(prop, 0) + 1
    return {model: dict(sorted(props.items())) for model, props in sorted(counts.items())}


def _add_vulnerabilities(
    repo: Path, config: Config, security: ModelFindings, health: OpenSourceResult
) -> None:
    """Known vulnerabilities of dependencies join the security findings (SPEC §9.3.1), with
    their categories and triage status."""
    found = categorize(
        enabled(config, "security", vulnerability_findings(health.assessments)),
        model_for(config, "security", repo),
    )
    security.findings = sorted(
        [*security.findings, *triage.apply(found, triage.read(repo))],
        key=lambda finding: (finding.location.path, finding.location.start_line, finding.rule),
    )
    if health.vulnerabilities_measured:
        security.analysed.append(f"{VULNERABILITY_RULE}/")


def _open_source_ratings(result: OpenSourceResult | None) -> dict[str, Any] | None:
    if result is None:
        return None
    return {
        **result.ratings.to_dict(),
        "risks": risk_counts(result.assessments),
        "dependencies": len(result.assessments),
        "notes": result.notes,
    }


def findings_model_dict(result: ModelFindings) -> dict[str, Any]:
    """A findings-based model's rating, open findings per severity, and what ran."""
    counts: dict[str, int] = {}
    for finding in result.findings:
        if finding.status in OPEN_STATUSES:
            counts[finding.severity] = counts.get(finding.severity, 0) + 1
    return {
        "rating": result.rating,
        "open_findings": counts,
        **({"remediation": summary(result.deadlines)} if result.model == "security" else {}),
        "model": result.model_name,
        "model_source": result.model_source,
        "categories": result.categories,
        "scanners": result.scanners,
        "notes": result.notes,
    }


def _rule_count(result: SystemResult) -> int:
    """How many architecture rules (layers included) the configuration defines."""
    return len(architecture_rules_of(result.config)) if result.config is not None else 0


def architecture_dict(result: ArchitectureResult | None, rules: int = 0) -> dict[str, Any] | None:
    """The architecture rating, the top-level components' ratings, the components with the
    utility role and how many rules check dependency direction."""
    if result is None:
        return None
    return {
        "utility": result.utilities(),
        "rules": rules,
        "rating": result.system,
        "process_metrics": result.process_metrics,
        "components": [architecture.ratings_of(component) for component in result.top_level()],
        "data_stores": [store.to_dict() for store in result.data_stores],
        "loose_file_limit": result.loose_file_limit,
        "flat": [architecture.flat_of(component) for component in result.flat()],
    }


def _dependencies_dict(result: SystemResult) -> dict[str, Any]:
    graph = result.snapshot.graph()
    return {
        "modules": len(graph.modules),
        "edges": sum(1 for _ in graph.graph_edges()),
        "partial_languages": sorted(set(graph.partial.values())),
        "communication_density": result.snapshot.entanglement().density,
    }


def not_measured(result: SystemResult) -> dict[str, str]:
    """The maintainability properties without a rating, each with the reason."""
    measured = set(result.ratings.properties)
    wanted = {
        prop for members in result.snapshot.model.sub_characteristics.values() for prop in members
    }
    return {name: _reason(result.snapshot, name) for name in sorted(wanted - measured)}


def render_ratings_text(result: SystemResult) -> str:
    """Ratings for humans."""
    return (
        _maintainability_text(result)
        + _architecture_text(result.architecture, _rule_count(result))
        + "".join(_findings_model_text(found) for found in result.models.values())
        + _open_source_text(result.open_source)
    )


def _open_source_text(result: OpenSourceResult | None) -> str:
    if result is None:
        return ""
    lines = [
        "",
        f"Open-source health: {result.ratings.text()}   {len(result.assessments)} dependencies",
    ]
    lines += _dimension_lines(result)
    lines += [f"  {note}" for note in result.notes]
    return "\n".join(lines) + "\n"


def _dimension_lines(result: OpenSourceResult) -> list[str]:
    """The dimensions with something to say: the first line already names the unmeasured ones."""
    counts = risk_counts(result.assessments)
    return [
        f"  {dimension:<24} {_dimension_text(value, counts[dimension], dimension)}"
        for dimension, value in result.ratings.dimensions.items()
        if value is not None or counts[dimension]
    ]


def _dimension_text(value: float | None, counts: dict[str, int], dimension: str) -> str:
    """A dimension's rating, or why there is none, with its dependencies at risk."""
    if dimension in UNRATED:
        shown = "not rated"
    else:
        shown = star_text(value) if value is not None else "not measured"
    at_risk = ", ".join(f"{count} {level}" for level, count in reversed(counts.items()))
    return f"{shown}   {at_risk}" if at_risk else shown


def _findings_model_text(result: ModelFindings) -> str:
    counts = findings_model_dict(result)["open_findings"]
    levels = ", ".join(f"{counts[level]} {level}" for level in SEVERITIES[::-1] if level in counts)
    accepted = sum(accepted_counts(result.findings).get(result.model, {}).values())
    lines = [
        "",
        f"{result.model.capitalize()}: {star_text(result.rating)}"
        + (f"   open: {levels}" if levels else "   no open findings")
        + (f"; accepted: {accepted}" if accepted else ""),
    ]
    if result.scanners:
        lines.append(f"  scanners: {', '.join(result.scanners)}")
    overdue = [item for item in result.deadlines if item.overdue_days > 0]
    if overdue:
        counts = summary(result.deadlines)["past_deadline"]
        levels = ", ".join(f"{count} {severity}" for severity, count in counts.items() if count)
        lines.append(f"  past the remediation deadline: {levels}")
    lines += [f"  {note}" for note in result.notes]
    return "\n".join(lines) + "\n"


def _architecture_text(result: ArchitectureResult | None, rules: int) -> str:
    if result is None:
        return ""
    lines = ["", f"Architecture: {star_text(result.system)}"]
    if not result.process_metrics:
        lines.append("  (process metrics off)")
    lines += [
        f"  {component.path:<40} {star_text(component.architecture)}  {component.loc} LOC"
        + ("  utility" if component.utility else "")
        for component in result.top_level()
    ]
    return "\n".join(lines + _flat_text(result) + _premises_text(result, rules)) + "\n"


COMPONENT_PROPERTIES = ("component_independence", "component_entanglement")
UTILITY_SHOWN = 8


def _premises_text(result: ArchitectureResult, rules: int) -> list[str]:
    """What the rating takes for granted: which components are utilities (their edges are not
    coupling) and whether rules check dependency direction (SPEC §9.2.2, §9.2.7)."""
    utilities = result.utilities()
    lines = []
    if utilities:
        more = len(utilities) - UTILITY_SHOWN
        shown = ", ".join(utilities[:UTILITY_SHOWN]) + (f" and {more} more" if more > 0 else "")
        lines.append(f"  utility role (architecture.utility): {shown}")
    if rules:
        lines.append(f"  dependency direction: {rules} rules")
    else:
        lines.append(f"  {architecture_rules.UNCHECKED}")
    return lines


FLAT_SHOWN = 5


def _flat_text(result: ArchitectureResult) -> list[str]:
    """The flattest directories, which a good rating higher up can hide (SPEC §9.2.6)."""
    flat = result.flat()
    if not flat:
        return []
    lines = [f"  directories with more than {result.loose_file_limit} loose files: {len(flat)}"]
    lines += [
        f"    {component.path:<38} {len(component.files):>4} files  "
        f"{star_text(component.own.get('code_breakdown'))}"
        for component in flat[:FLAT_SHOWN]
    ]
    return lines


def _maintainability_text(result: SystemResult) -> str:
    ratings = result.ratings
    lines = [
        f"Maintainability: {star_text(ratings.overall)}   model {result.snapshot.model.label}",
        "",
    ]
    lines += [
        f"  {name:<24} {'not measured' if value is None else star_text(value)}"
        for name, value in sorted(ratings.sub_characteristics.items())
    ]
    lines.append("")
    accepted = accepted_counts(result.findings).get("maintainability", {})
    for name, value in ratings.properties.items():
        detail = "" if value.profile is None else "  " + _profile_text(value.profile)
        if value.profile is None and value.value is not None:
            detail = f"  {value.value:.1f}%"
        lines.append(f"  {name:<24} {star_text(value.rating)}{detail}{_accepted(accepted, name)}")
    lines += [
        f"  {name:<24} not measured ({reason})" for name, reason in not_measured(result).items()
    ]
    lines += [f"  {note}" for note in result.snapshot.unmeasured_notes()]
    partial = sorted(set(result.snapshot.graph().partial.values()))
    if partial:
        lines += [
            "",
            f"Dependencies: partial for {', '.join(partial)} (no dependency resolver yet)",
        ]
    ratio = result.test_code_ratio
    lines += [
        "",
        f"Volume: {result.production_loc} LOC; test code ratio: "
        + ("n/a" if ratio is None else f"{ratio:.0f}%"),
    ]
    return "\n".join(lines) + "\n"


def _accepted(accepted: dict[str, int], name: str) -> str:
    """How many findings of a property are accepted as is, which its rating still counts."""
    count = accepted.get(name, 0)
    return f"   accepted: {count}" if count else ""


def _reason(snapshot: Snapshot, name: str) -> str:
    if not snapshot.graph().modules:
        return "no dependency resolver for the languages of this code"
    only = snapshot.only_component()
    if only is not None and name in COMPONENT_PROPERTIES:
        return one_component(only)
    if name == "component_entanglement":
        return "no dependencies between top-level components"
    return "no production code with dependency support"


def _profile_text(profile: dict[str, float]) -> str:
    return ", ".join(f"{name.replace('_', ' ')} {value:.1f}%" for name, value in profile.items())


def render_system_text(result: SystemResult, limit: int) -> str:
    """Ratings followed by the open refactoring candidates, most severe first: splitting a unit
    adds smaller findings, so the total says little and the severe ones say most."""
    open_findings = [finding for finding in result.findings if finding.status in OPEN_STATUSES]
    ranked = sorted(open_findings, key=lambda finding: -severity_rank(finding.severity))
    lines = [
        render_ratings_text(result).rstrip("\n"),
        "",
        f"Top refactoring candidates: {_severity_counts(open_findings)}",
    ]
    for finding in ranked[:limit]:
        lines.append(f"  {finding.severity:<7} {finding.where}  {finding.message}")
    return "\n".join(lines) + "\n"


def severity_counts(findings: list[Finding]) -> dict[str, int]:
    """Findings per severity, most severe first, leaving out severities without any."""
    counts = dict.fromkeys(reversed(SEVERITIES), 0)
    for finding in findings:
        counts[finding.severity] += 1
    return {severity: count for severity, count in counts.items() if count}


def _severity_counts(findings: list[Finding]) -> str:
    counts = severity_counts(findings)
    shown = ", ".join(f"{count} {severity}" for severity, count in counts.items())
    return f"{shown} ({len(findings)} in all)" if shown else "none"


def system_json(result: SystemResult) -> str:
    """The analysis report written to ``.open-axis/reports/latest.json``."""
    data = {
        "schema_version": SCHEMA_VERSION,
        "tool": {"name": "open-axis", "version": __version__},
        "revision": result.revision,
        "ratings": ratings_dict(result),
        "findings": [finding.to_dict() for finding in result.findings],
    }
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
