"""Each dependency with its risk per dimension, its exclusions and its advisories (SPEC §9.5.2)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from open_axis.core import git
from open_axis.core.config import Config
from open_axis.core.network import Client
from open_axis.inventory import Dependency
from open_axis.open_source import sbom
from open_axis.open_source.open_source_data import Enrichment, Releases, releases
from open_axis.open_source.osv import Advisory
from open_axis.open_source.registries import Package
from open_axis.open_source.risk.levels import DIMENSIONS, worst
from open_axis.open_source.risk.licenses import (
    DEFAULT_POLICY,
    LicensePolicy,
    license_risk,
    load_policy,
)
from open_axis.open_source.versions import Version, scheme_of
from open_axis.sources.globs import matches_any


def stability_risk(version: str | None, scheme: str = "generic") -> str | None:
    """`medium` for a pre-release or a `0.x` version; `none` for a stable release; ``None`` when
    the version is not exact. `scheme` orders the ecosystem's versions (versions.scheme_of)."""
    if not version or not re.fullmatch(r"v?\d[\w.+-]*", version):
        return None
    parsed = Version(version, scheme)
    if parsed.numbers[:1] == (0,) or not parsed.stable:
        return "medium"
    return "none"


def management_risk(dependency: Dependency) -> str:
    if not dependency.managed:
        return "high"
    if dependency.lockable and not dependency.locked:
        return "low"
    return "none"


@dataclass(frozen=True)
class Exclusion:
    """An `open_source.exclude` entry: risks it covers do not count (SPEC §9.5.2)."""

    reason: str
    purl: str | None = None
    path: str | None = None
    advisory: str | None = None
    license: str | None = None
    dimension: str | None = None

    def covers(self, dependency: Dependency, dimension: str, expression: str | None) -> bool:
        """Whether this entry excludes a dependency's risk in a dimension. Entries naming an
        advisory apply to that advisory only; an entry naming a license, and no dimension,
        applies to the license dimension only. `license` is the dependency's license expression,
        from its lockfile or its registry."""
        if self.advisory is not None:
            return False
        dimensions = self.dimension or ("license" if self.license else None)
        return (dimensions is None or dimensions == dimension) and self._selects(
            dependency, expression
        )

    def covers_advisory(
        self, dependency: Dependency, advisory: Advisory, expression: str | None
    ) -> bool:
        """Whether this entry excludes one advisory (by its ID or an alias) for a dependency."""
        if self.advisory is None or self.advisory not in (advisory.id, *advisory.aliases):
            return False
        return self._selects(dependency, expression)

    def _selects(self, dependency: Dependency, expression: str | None) -> bool:
        """The package, path (every manifest that declares it) and license selectors."""
        if self.purl and not _same_package(self.purl, dependency.purl):
            return False
        if self.path and not all(matches_any(path, (self.path,)) for path in dependency.paths):
            return False
        return not self.license or (expression or "").casefold() == self.license.casefold()


def _same_package(pattern: str, purl: str) -> bool:
    """A purl with a version matches that version only; without one, every version."""
    pattern = pattern.replace("/@", "/%40")
    return purl == pattern if "@" in pattern else without_version(purl) == pattern


@dataclass(frozen=True)
class Settings:
    """The `[open_source]` configuration that needs no network, with imported SBOMs."""

    transitive: bool = False  # transitive dependencies count for vulnerability and license
    transitive_vulnerabilities: bool = True  # transitive dependencies count for vulnerability
    policy: LicensePolicy = DEFAULT_POLICY
    exclusions: tuple[Exclusion, ...] = ()
    sbom: tuple[Dependency, ...] = ()  # dependencies from imported SBOMs
    sbom_only: bool = False  # `open_source.source = "sbom"`: the SBOMs replace the scan
    notes: tuple[str, ...] = ()
    client: Client = field(default_factory=lambda: Client(enabled=False))
    osv_database: Path | None = None
    blocklist: tuple[re.Pattern[str], ...] = ()
    # HEAD's committer date; ``None`` in a repository without commits, where release ages are
    # not measured, so the same sources always give the same result.
    reference: datetime | None = field(default_factory=lambda: datetime.now(UTC))


def settings_of(config: Config, repo: Path) -> Settings:
    policy_path = str(config.get("open_source", "license_policy"))
    policy = DEFAULT_POLICY if policy_path == "default" else load_policy(repo / policy_path)
    exclusions = tuple(Exclusion(**entry) for entry in config.get("open_source", "exclude"))
    imported, notes = sbom.imported(repo, [str(item) for item in config.get("open_source", "sbom")])
    database = Path(str(config.get("open_source", "osv_database") or "")).expanduser()
    committed = git.committed_at(repo)
    return Settings(
        bool(config.get("open_source", "transitive")),
        bool(config.get("open_source", "transitive_vulnerabilities")),
        policy,
        exclusions,
        tuple(imported),
        config.get("open_source", "source") == "sbom",
        tuple(notes),
        Client(enabled=bool(config.get("network", "enabled"))),
        repo / database if str(database) not in ("", ".") else None,
        tuple(re.compile(pattern) for pattern in config.get("open_source", "blocklist")),
        datetime.fromisoformat(committed) if committed else None,
    )


@dataclass(frozen=True)
class Assessment:
    """A dependency, its risk per dimension (``None``: not measured) and the dimensions whose risk
    an `open_source.exclude` entry covers."""

    dependency: Dependency
    risks: Mapping[str, str | None]
    excluded: frozenset[str] = frozenset()
    advisories: tuple[Advisory, ...] = ()  # those that count: not excluded
    releases: Releases | None = None
    license: str | None = None  # the license expression, from the lockfile or the registry

    def counted(self, dimension: str) -> str | None:
        """The risk that counts in ratings and findings: ``None`` when unmeasured or excluded."""
        return None if dimension in self.excluded else self.risks[dimension]


def assess(
    dependencies: Iterable[Dependency],
    settings: Settings = Settings(),
    enrichment: Enrichment | None = None,
) -> list[Assessment]:
    """Risks per dimension. Transitive dependencies count only for vulnerability and license."""
    enrichment = enrichment or Enrichment()
    assessed = []
    for dependency in dependencies:
        assessed.append(_assessed(dependency, settings, enrichment))
    return assessed


def _assessed(dependency: Dependency, settings: Settings, enrichment: Enrichment) -> Assessment:
    package = enrichment.packages.get((dependency.ecosystem, dependency.name))
    subject = _Subject(dependency, package, _license_of(dependency, package), settings)
    history = subject.history()
    advisories = subject.advisories(enrichment)
    measured = dependency.purl in enrichment.advisories
    risks = subject.risks(history, advisories if measured else None)
    return Assessment(
        dependency, risks, subject.excluded(), advisories, history, subject.expression
    )


@dataclass(frozen=True)
class _Subject:
    """One dependency being assessed: its registry entry, its license expression and the
    configuration it is assessed under."""

    dependency: Dependency
    package: Package | None
    expression: str | None
    settings: Settings

    def history(self) -> Releases | None:
        """Release history, of direct dependencies only and only with a reference date."""
        reference = self.settings.reference
        if not self.dependency.direct or reference is None:
            return None
        return releases(self.dependency, self.package, reference)

    def advisories(self, enrichment: Enrichment) -> tuple[Advisory, ...]:
        """The advisories that count: those no `open_source.exclude` entry covers."""
        found = enrichment.advisories.get(self.dependency.purl, ())
        return tuple(advisory for advisory in found if not self._covers_advisory(advisory))

    def _covers_advisory(self, advisory: Advisory) -> bool:
        return any(
            entry.covers_advisory(self.dependency, advisory, self.expression)
            for entry in self.settings.exclusions
        )

    def risks(
        self, history: Releases | None, advisories: tuple[Advisory, ...] | None
    ) -> dict[str, str | None]:
        """The risk per dimension; `advisories` is None when vulnerabilities were not measured."""
        return {
            "vulnerability": None if advisories is None else worst(a.severity for a in advisories),
            "license": self._license(),
            **_history_risks(history),
            **self._direct_risks(),
        }

    def _license(self) -> str | None:
        """A transitive dependency's license counts only with `open_source.transitive`."""
        if not (self.dependency.direct or self.settings.transitive):
            return None
        return _license(self.dependency, self.package, self.expression, self.settings.policy)

    def _direct_risks(self) -> dict[str, str | None]:
        if not self.dependency.direct:
            return {"stability": None, "management": None}
        return {
            "stability": _stability(self.dependency, self.package),
            "management": management_risk(self.dependency),
        }

    def excluded(self) -> frozenset[str]:
        """The dimensions whose risk an `open_source.exclude` entry covers."""
        return frozenset(dimension for dimension in DIMENSIONS if self._covers(dimension))

    def _covers(self, dimension: str) -> bool:
        return any(
            entry.covers(self.dependency, dimension, self.expression)
            for entry in self.settings.exclusions
        )


def _history_risks(history: Releases | None) -> dict[str, str | None]:
    return {
        "freshness": history.freshness if history else None,
        "activity": history.activity if history else None,
    }


def _stability(dependency: Dependency, package: Package | None) -> str | None:
    """`high` for a version its registry withdrew (yanked, retracted, retired or deprecated);
    otherwise from the version itself."""
    exact = dependency.exact_version
    if exact is not None and package is not None and exact in package.withdrawn:
        return "high"
    return stability_risk(exact, scheme_of(dependency.ecosystem))


def _license_of(dependency: Dependency, package: Package | None) -> str | None:
    """The license expression from the lockfile, else from the registry for the version used."""
    if dependency.license is not None:
        return dependency.license
    exact = dependency.exact_version
    return package.licenses.get(exact) if package is not None and exact else None


def _license(
    dependency: Dependency, package: Package | None, expression: str | None, policy: LicensePolicy
) -> str | None:
    """The license risk; a registry that reports licenses but has none for this version means a
    missing license: the policy's unknown risk (SPEC §9.5.2)."""
    reported = package is not None and package.reports_licenses and bool(package.released)
    if expression is None and dependency.exact_version and reported:
        return policy.unknown
    return license_risk(expression, policy)


def without_version(purl: str) -> str:
    """A package URL without its version (names are percent-encoded, so `@` only precedes it)."""
    head, separator, _ = purl.rpartition("@")
    return head if separator else purl
