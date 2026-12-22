"""Findings on dependencies at risk: one per package and risk, whatever the number of versions in
use (SPEC §10.2, §10.3)."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable
from dataclasses import dataclass

from open_axis.core.findings import Finding, Location, Measure, fingerprint
from open_axis.open_source.osv import Advisory
from open_axis.open_source.risk.assess import Assessment, without_version
from open_axis.open_source.risk.levels import DIMENSIONS, REPORTED, worst

VULNERABILITY_RULE = "security/open-axis-open-source"
VULNERABLE_COMPONENT_CWE = 1395  # Dependency on Vulnerable Third-Party Component


@dataclass(frozen=True)
class _Affected:
    """The versions of one package that share a finding: one finding per package and risk, not
    one per version, because a decision about it is made once (SPEC §10.3)."""

    package: str  # the package URL without a version
    items: tuple[Assessment, ...]

    @property
    def name(self) -> str:
        """The package URL, with its versions when the finding covers several."""
        purls = list(dict.fromkeys(item.dependency.purl for item in self.items))
        if len(purls) == 1:
            return purls[0]
        return f"{self.package} ({', '.join(self._versions())})"

    def _versions(self) -> list[str]:
        return list(dict.fromkeys(item.dependency.version or "no version" for item in self.items))

    @property
    def locations(self) -> tuple[Location, tuple[Location, ...]]:
        """The first manifest that declares one of the versions, and the others."""
        first, *others = dict.fromkeys(item.dependency.manifest for item in self.items)
        return Location(first, 1, 1), tuple(Location(path, 1, 1) for path in others)

    def remedy(self, advisory_id: str) -> str:
        """The version that fixes an advisory, for each affected version when they differ."""
        fixes = {
            item.dependency.version or "no version": advisory.fix_after(
                item.dependency.exact_version or ""
            )
            for item in self.items
            for advisory in item.advisories
            if advisory.id == advisory_id
        }
        if len(set(fixes.values())) == 1:
            return _fixed_in(next(iter(fixes.values())))
        return ", ".join(f"{version} {_fixed_in(fix)}" for version, fix in fixes.items())


def _fixed_in(fix: str | None) -> str:
    return f"fixed in {fix}" if fix else "no fixed version yet"


def _by_package(assessments: Iterable[Assessment]) -> list[_Affected]:
    packages: dict[str, list[Assessment]] = {}
    for item in assessments:
        packages.setdefault(without_version(item.dependency.purl), []).append(item)
    return [_Affected(package, tuple(items)) for package, items in packages.items()]


def _vulnerable(affected: _Affected) -> list[tuple[Advisory, _Affected]]:
    """Each advisory that counts for a package, with the versions it affects."""
    found: dict[str, tuple[Advisory, list[Assessment]]] = {}
    for item in affected.items:
        if item.counted("vulnerability") is not None:
            for advisory in item.advisories:
                found.setdefault(advisory.id, (advisory, []))[1].append(item)
    return [
        (advisory, dataclasses.replace(affected, items=tuple(items)))
        for advisory, items in found.values()
    ]


def findings(assessments: Iterable[Assessment]) -> list[Finding]:
    """One finding per package and dimension at `medium` risk or worse, and for vulnerabilities
    per advisory (SPEC §10.2)."""
    found = []
    for affected in _by_package(assessments):
        found += [
            _vulnerability_finding(advisory, versions)
            for advisory, versions in _vulnerable(affected)
            if advisory.severity in REPORTED
        ]
        for dimension in DIMENSIONS:
            at_risk = tuple(i for i in affected.items if i.counted(dimension) in REPORTED)
            if dimension != "vulnerability" and at_risk:
                found.append(_risk_finding(dimension, dataclasses.replace(affected, items=at_risk)))
    return found


def _risk_finding(dimension: str, affected: _Affected) -> Finding:
    risk = worst(str(item.counted(dimension)) for item in affected.items)
    location, others = affected.locations
    return Finding(
        fingerprint=fingerprint(f"open-source/{dimension}", affected.package),
        rule=f"open-source/{dimension}",
        model="open-source",
        prop=dimension,
        severity=risk,
        location=location,
        related=others,
        message=f"{affected.name}: {dimension} risk {risk}.",
        risk=risk,
    )


def _vulnerability_finding(advisory: Advisory, affected: _Affected) -> Finding:
    location, others = affected.locations
    return Finding(
        fingerprint=fingerprint("open-source/vulnerability", affected.package, advisory.id),
        rule="open-source/vulnerability",
        model="open-source",
        prop="vulnerability",
        severity=_severity_of(advisory),
        location=location,
        related=others,
        message=f"{affected.name}: {advisory.id} ({advisory.severity}), "
        f"{affected.remedy(advisory.id)}.",
        risk=advisory.severity,
    )


def _severity_of(advisory: Advisory) -> str:
    return advisory.severity if advisory.severity != "none" else "information"


def vulnerability_findings(assessments: Iterable[Assessment]) -> list[Finding]:
    """Known vulnerabilities as security findings, from tool `open-axis-open-source` (SPEC
    §9.3.1): one per package and advisory, with the advisory's CVSS severity. Their CWE is
    the weakness in this repository, depending on a vulnerable component (CWE-1395); the
    advisory's own CWEs describe the library and are listed with the vulnerability."""
    return [
        _security_finding(advisory, versions)
        for affected in _by_package(assessments)
        for advisory, versions in _vulnerable(affected)
    ]


def _security_finding(advisory: Advisory, affected: _Affected) -> Finding:
    location, others = affected.locations
    score = advisory.score
    return Finding(
        fingerprint=fingerprint(VULNERABILITY_RULE, affected.package, advisory.id),
        rule=f"{VULNERABILITY_RULE}/{advisory.id.lower()}",
        model="security",
        prop=None,
        severity=_severity_of(advisory),
        location=location,
        related=others,
        message=f"{affected.name} has known vulnerability {advisory.id}; "
        f"{affected.remedy(advisory.id)}.",
        measure=None if score is None else Measure("cvss", score, 0),
        cwe=(VULNERABLE_COMPONENT_CWE,),
        tool="open-axis-open-source",
    )
