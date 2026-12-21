"""The data open-source health needs from outside the repository (SPEC §9.5.2): advisories from
OSV and release history from deps.dev or the ecosystem's registry. Only managed dependencies with
an exact version are looked up, never those matching `open_source.blocklist`."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from open_axis.core.network import Client, NetworkError
from open_axis.inventory import Dependency
from open_axis.open_source import osv, registries
from open_axis.open_source.osv import Advisory
from open_axis.open_source.registries import Package
from open_axis.open_source.versions import Version, scheme_of


@dataclass(frozen=True)
class Enrichment:
    """Advisories per package URL and registry data per (ecosystem, name); a key that is missing
    means not measured."""

    advisories: Mapping[str, list[Advisory]] = field(default_factory=dict)
    packages: Mapping[tuple[str, str], Package] = field(default_factory=dict)
    notes: tuple[str, ...] = ()
    advisories_measured: bool = False  # OSV answered, online or offline


def eligible(dependency: Dependency, blocklist: Sequence[re.Pattern[str]]) -> bool:
    """Whether a dependency may be looked up: managed, exact and not an internal package."""
    return (
        dependency.managed
        and dependency.exact_version is not None
        and not any(pattern.search(dependency.name) for pattern in blocklist)
    )


def enrich(
    dependencies: Iterable[Dependency],
    client: Client,
    blocklist: Sequence[re.Pattern[str]],
    osv_database: Path | None = None,
    *,
    looked_up: Callable[[Dependency], bool] = lambda _: True,
) -> Enrichment:
    """Advisories for every eligible dependency; registry data for those `looked_up` selects
    (the ones whose license, stability or release history counts)."""
    every = list(dependencies)
    wanted = [dependency for dependency in every if eligible(dependency, blocklist)]
    notes: list[str] = []
    advisories = _advisories(wanted, client, osv_database, notes)
    measured = _measured(advisories, every)
    registry = [dependency for dependency in wanted if looked_up(dependency)]
    packages = _packages(registry, client, notes) if client.enabled else {}
    notes += _not_run(client, osv_database)
    return Enrichment(advisories or {}, packages, tuple(notes), measured)


def _measured(advisories: Mapping[str, list[Advisory]] | None, every: list[Dependency]) -> bool:
    """Whether OSV answered for every managed package of its ecosystems, ranges and blocklisted
    names included: otherwise a triaged vulnerability of a package that was not looked up could
    count as fixed."""
    return advisories is not None and all(item.purl in advisories for item in _osv_covered(every))


def _osv_covered(dependencies: list[Dependency]) -> list[Dependency]:
    return [item for item in dependencies if item.managed and item.ecosystem in osv.ECOSYSTEMS]


def _not_run(client: Client, osv_database: Path | None) -> list[str]:
    """What could not run offline: release data, and vulnerabilities without an OSV database."""
    if client.enabled:
        return []
    notes = ["not run: freshness and activity need network (" + _ALLOW + ")"]
    if osv_database is None:
        notes.append("not run: vulnerabilities need network or an OSV database (" + _ALLOW + ")")
    return notes


_ALLOW = "allow it with --network or network.enabled = true"


def _advisories(
    wanted: list[Dependency], client: Client, osv_database: Path | None, notes: list[str]
) -> dict[str, list[Advisory]] | None:
    """Advisories per package URL; ``None`` when OSV was not asked or did not answer, so that
    nothing counts as measured (a vulnerability is never taken as fixed for want of an answer)."""
    if osv_database is not None:
        if osv_database.is_dir():
            database = osv.OfflineDatabase(osv_database)
            found = database.query(wanted)
            notes += [f"not run: no readable OSV archive for {name}" for name in database.missing()]
            return found
        notes.append(f"not run: no OSV database at {osv_database}")
        return None
    if not client.enabled:
        return None
    try:
        return osv.query(client, wanted)
    except NetworkError as error:
        notes.append(f"not run: OSV failed: {error}")
        return None


def _packages(
    wanted: list[Dependency], client: Client, notes: list[str]
) -> dict[tuple[str, str], Package]:
    packages: dict[tuple[str, str], Package] = {}
    failures = 0
    versions: dict[tuple[str, str], set[str]] = defaultdict(set)
    for item in wanted:
        versions[(item.ecosystem, item.name)].add(item.exact_version or "")
    for dependency in {(item.ecosystem, item.name): item for item in wanted}.values():
        key = (dependency.ecosystem, dependency.name)
        try:
            found = registries.package(client, dependency, sorted(versions[key] - {""}))
        except NetworkError as error:  # one registry or package failing stops only itself
            notes.append(f"not run: release data for {dependency.name} failed: {error}")
            failures += 1
            if failures >= _FAILURES:
                notes.append("not run: release data for the remaining packages (repeated failures)")
                return packages
            continue
        failures = 0
        if found is not None:
            packages[(dependency.ecosystem, dependency.name)] = found
    return packages


_FAILURES = 5  # consecutive failed registry lookups before the rest are given up


# -- freshness and activity (SPEC §9.5.2), as of the committer date of HEAD ----------------------

YEAR_DAYS = 365.25
FRESHNESS_LEVELS = ((3.5, "critical"), (2.0, "high"), (1.0, "medium"), (0.0, "low"))
ACTIVITY_LEVELS = ((5.5, "critical"), (4.0, "high"), (2.0, "medium"), (1.0, "low"))


@dataclass(frozen=True)
class Releases:
    """A dependency's position in its release history."""

    freshness: str | None  # risk; None when not measured
    freshness_years: float | None  # how long a newer release has been available
    activity: str | None
    activity_years: float | None  # time since the latest release
    next: tuple[str, str] | None  # the first newer release and its date
    latest: tuple[str, str] | None  # the latest release and its date
    released: str | None = None  # the release date of the version in use


def releases(dependency: Dependency, package: Package | None, reference: datetime) -> Releases:
    """Freshness and activity of one dependency, counting only releases up to `reference`."""
    if package is None:
        return Releases(None, None, None, None, None, None)
    history = _History.of(dependency, package, reference)
    latest = history.latest()
    activity, activity_years = _activity(package, history.released, reference)
    exact = dependency.exact_version
    date = history.date_of(exact)
    if not exact or not history.stable:
        return Releases(None, None, activity, activity_years, None, latest, date)
    later = history.later_than(exact)
    if not later:
        return Releases("none", 0.0, activity, activity_years, None, latest, date)
    level, years = history.freshness(later)
    return Releases(level, years, activity, activity_years, history.dated(later[0]), latest, date)


@dataclass(frozen=True)
class _History:
    """A package's releases up to the reference date, and the stable ones in version order."""

    released: dict[str, datetime]
    stable: list[Version]
    scheme: str
    reference: datetime

    @classmethod
    def of(cls, dependency: Dependency, package: Package, reference: datetime) -> _History:
        released = {
            version: when for version, when in package.released.items() if when <= reference
        }
        scheme = scheme_of(dependency.ecosystem)
        stable = sorted(
            version for version in (Version(text, scheme) for text in released) if version.stable
        )
        return cls(released, stable, scheme, reference)

    def dated(self, version: Version) -> tuple[str, str]:
        """A release and its date."""
        return version.text, self.released[version.text].date().isoformat()

    def latest(self) -> tuple[str, str] | None:
        return self.dated(self.stable[-1]) if self.stable else None

    def date_of(self, version: str | None) -> str | None:
        """The release date of a version, when the history has it."""
        when = self.released.get(version or "")
        return when.date().isoformat() if when else None

    def later_than(self, version: str) -> list[Version]:
        current = Version(version, self.scheme)
        return [later for later in self.stable if later > current]

    def freshness(self, later: list[Version]) -> tuple[str, float]:
        """The freshness risk, and how long ago the first newer release came out."""
        first = min(self.released[version.text] for version in later)
        years = (self.reference - first).days / YEAR_DAYS
        return next(
            name for floor, name in FRESHNESS_LEVELS if years > floor or floor == 0.0
        ), years


def _activity(
    package: Package, released: Mapping[str, datetime], reference: datetime
) -> tuple[str | None, float | None]:
    if package.deprecated:  # also without release dates
        years = (reference - max(released.values())).days / YEAR_DAYS if released else None
        return "critical", years
    if not released:
        return None, None
    years = (reference - max(released.values())).days / YEAR_DAYS
    return next((name for floor, name in ACTIVITY_LEVELS if years > floor), "none"), years
