"""Open-source health of a snapshot: its inventory with risks, findings and ratings (SPEC §9.5).

Without network access it measures license (when a lockfile records it), stability and management,
plus unmanaged copies of third-party code. Dimensions without data are `not measured`, never `none`.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Container, Sequence
from dataclasses import dataclass, field

from open_axis.core.findings import Finding
from open_axis.inventory import Dependency, inventory, merged
from open_axis.maintainability.analysis import Snapshot
from open_axis.open_source.ai_inventory import Technology, technologies
from open_axis.open_source.open_source_data import Releases, enrich
from open_axis.open_source.risk.assess import Assessment, Settings, assess
from open_axis.open_source.risk.findings import findings
from open_axis.open_source.risk.licenses import shown_license
from open_axis.open_source.risk.ratings import Ratings, ratings, risk_counts
from open_axis.open_source.risk.unmanaged import head_lines, unmanaged, unmanaged_candidates


@dataclass(frozen=True)
class OpenSourceResult:
    """The inventory of a snapshot with its risks, findings and ratings."""

    assessments: list[Assessment]
    findings: list[Finding]
    ratings: Ratings
    notes: list[str]
    ai: list[Technology] = field(default_factory=list)
    vulnerabilities_measured: bool = False  # OSV was asked, online or offline

    def to_dict(self) -> dict[str, object]:
        return {
            **self.ratings.to_dict(),
            "risks": risk_counts(self.assessments),
            "dependencies": [
                {
                    "purl": item.dependency.purl,
                    "manifest": item.dependency.manifest,
                    "direct": item.dependency.direct,
                    "managed": item.dependency.managed,
                    "manifests": list(item.dependency.paths),
                    "license": shown_license(item.license),
                    "risks": dict(item.risks),
                    "excluded": sorted(item.excluded),
                    "vulnerabilities": [
                        advisory.to_dict(item.dependency.exact_version)
                        for advisory in item.advisories
                    ],
                    **_release_dict(item.releases),
                }
                for item in self.assessments
            ],
            "ai_technologies": [technology.to_dict() for technology in self.ai],
            "notes": self.notes,
        }


def analyse(snapshot: Snapshot, settings: Settings) -> OpenSourceResult:
    """Open-source health of a snapshot, without network access: the scanned inventory merged
    with imported SBOMs (or the SBOMs alone), plus unmanaged copies, which are always scanned."""
    scanned, notes = ([], []) if settings.sbom_only else inventory(snapshot.config_files)
    declared = merged([*scanned, *settings.sbom])
    transitive = [dependency for dependency in declared if not dependency.direct]
    declared = [dependency for dependency in declared if scanned_dependency(dependency, settings)]
    copies = unmanaged(
        {path: head_lines(snapshot, path) for path in unmanaged_candidates(snapshot)}
    )
    data = enrich(
        declared,
        settings.client,
        settings.blocklist,
        settings.osv_database,
        looked_up=lambda dependency: dependency.direct or settings.transitive,
    )
    assessments = assess([*declared, *copies], settings, data)
    ai = technologies(declared)
    notes = [
        *settings.notes,
        *notes,
        *_transitive_note(transitive, settings, data.advisories),
        *data.notes,
    ]
    if settings.reference is None and settings.client.enabled:
        notes.append("not run: freshness and activity need a commit to date them")
    result = OpenSourceResult(assessments, findings(assessments), ratings(assessments), notes, ai)
    return dataclasses.replace(result, vulnerabilities_measured=data.advisories_measured)


def scanned_dependency(dependency: Dependency, settings: Settings) -> bool:
    """Whether a dependency is scanned: direct ones always, transitive ones for vulnerabilities
    by default and also for licenses with `open_source.transitive` (SPEC §9.5.1)."""
    return dependency.direct or settings.transitive or settings.transitive_vulnerabilities


def _transitive_note(
    transitive: Sequence[Dependency], settings: Settings, answered: Container[str]
) -> list[str]:
    """Say what happened to the transitive dependencies the lockfiles hold: those whose package
    URL has an answer on vulnerabilities were scanned. A note of the lookup says why others were
    not."""
    total = len(transitive)
    if not total or settings.transitive:
        return []
    if not settings.transitive_vulnerabilities:
        return [
            f"not scanned: {total} transitive dependencies in lockfiles "
            "(scan them with open_source.transitive_vulnerabilities = true)"
        ]
    scanned = sum(1 for dependency in transitive if dependency.purl in answered)
    if not scanned:
        return [f"not scanned for vulnerabilities: {total} transitive dependencies"]
    return [
        f"{total if scanned == total else f'{scanned} of {total}'} transitive dependencies: "
        "scanned for vulnerabilities only (count their licenses too with "
        "open_source.transitive = true)"
    ]


def _release_dict(history: Releases | None) -> dict[str, object]:
    if history is None:
        return {}
    return {
        "next": _version_dict(history.next),
        "latest": _version_dict(history.latest),
        "freshness_years": _rounded(history.freshness_years),
        "activity_years": _rounded(history.activity_years),
    }


def _version_dict(entry: tuple[str, str] | None) -> dict[str, str] | None:
    return {"version": entry[0], "released": entry[1]} if entry else None


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 2)
