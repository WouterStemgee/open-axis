"""Known vulnerabilities from OSV (SPEC §9.5.2): online from api.osv.dev, or from an offline OSV
database that OSV-Scanner downloaded (`open_source.osv_database`)."""

from __future__ import annotations

import json
import zipfile
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

from spokeshave.core.findings import quoted
from spokeshave.core.network import Client, NetworkError
from spokeshave.inventory import Dependency
from spokeshave.open_source import cvss
from spokeshave.open_source.versions import Version, scheme_of

API = "https://api.osv.dev/v1"
BATCH = 1000
# Package URL types and OSV ecosystem names.
ECOSYSTEMS = {
    "npm": "npm",
    "pypi": "PyPI",
    "maven": "Maven",
    "golang": "Go",
    "cargo": "crates.io",
    "composer": "Packagist",
    "gem": "RubyGems",
    "nuget": "NuGet",
    "pub": "Pub",
    "hex": "Hex",
    "swift": "SwiftURL",
}
_GITHUB_BANDS = {
    "CRITICAL": "critical",
    "HIGH": "high",
    "MODERATE": "medium",
    "MEDIUM": "medium",
    "LOW": "low",
}


@dataclass(frozen=True)
class Advisory:
    """A vulnerability affecting one dependency version."""

    id: str
    aliases: tuple[str, ...]
    summary: str
    severity: str  # none, low, medium, high or critical
    score: float | None  # the CVSS base score, when the advisory has a vector
    vector: str | None
    fixed: tuple[str, ...]  # versions that fix it, for this package
    cwe: tuple[int, ...]
    scheme: str = "generic"  # how the package's versions are ordered (versions.scheme_of)

    @property
    def url(self) -> str:
        return f"https://osv.dev/vulnerability/{quote(self.id)}"

    def fix_after(self, version: str) -> str | None:
        """The smallest fixed version after `version`."""
        current = Version(version, self.scheme)
        later = sorted(
            version
            for version in (Version(fix, self.scheme) for fix in self.fixed)
            if version > current
        )
        return later[0].text if later else None

    def to_dict(self, version: str | None = None) -> dict[str, Any]:
        return {
            "id": self.id,
            "aliases": list(self.aliases),
            "summary": quoted(self.summary),  # third-party text (SPEC §16.5)
            "severity": self.severity,
            "score": self.score,
            "vector": self.vector,
            "fixed_in": self.fix_after(version) if version else None,
            "url": self.url,
        }


def advisory(record: Mapping[str, Any], ecosystem: str, name: str) -> Advisory:
    """An OSV record as seen from one package."""
    severity, score, vector = _severity(record)
    fixed = _fixed(record, ecosystem, name)
    cwe = _cwes(record)
    return Advisory(
        id=str(record.get("id", "")),
        aliases=tuple(str(alias) for alias in record.get("aliases") or []),
        summary=str(record.get("summary") or "")[:300],
        severity=severity,
        score=score,
        vector=vector,
        fixed=fixed,
        cwe=cwe,
        scheme=scheme_of(ecosystem),
    )


def _fixed(record: Mapping[str, Any], ecosystem: str, name: str) -> tuple[str, ...]:
    """The versions that fix the record's vulnerability in this package, without repeats."""
    fixed = [
        version
        for affected in _affecting(record, ecosystem, name)
        for range_ in _version_ranges(affected)
        for version in _fixed_events(range_)
    ]
    return tuple(dict.fromkeys(fixed))


def _version_ranges(affected: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """An `affected` entry's ranges over versions (SEMVER or ECOSYSTEM), not over commits."""
    return [
        range_
        for range_ in affected.get("ranges") or []
        if range_.get("type") in ("SEMVER", "ECOSYSTEM")
    ]


def _fixed_events(range_: Mapping[str, Any]) -> list[str]:
    return [str(event["fixed"]) for event in range_.get("events") or [] if "fixed" in event]


def _cwes(record: Mapping[str, Any]) -> tuple[int, ...]:
    """The CWE numbers in the record's `database_specific.cwe_ids`."""
    items = (record.get("database_specific") or {}).get("cwe_ids") or []
    return tuple(sorted({int(item.split("-", 1)[1]) for item in items if _is_cwe_id(item)}))


def _is_cwe_id(item: object) -> bool:
    return isinstance(item, str) and item.upper().startswith("CWE-") and item[4:].isdigit()


def _severity(record: Mapping[str, Any]) -> tuple[str, float | None, str | None]:
    """CVSS v4 preferred, v3 otherwise; else the database's own rating; else medium."""
    scored = _cvss(_severity_entries(record))
    if scored is not None:
        return scored
    rating = str((record.get("database_specific") or {}).get("severity", "")).upper()
    return _GITHUB_BANDS.get(rating, "medium"), None, None


def _severity_entries(record: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The record's severity entries, then those of each affected package."""
    entries = list(record.get("severity") or [])
    for affected in record.get("affected") or []:
        entries += affected.get("severity") or []
    return entries


def _cvss(entries: list[Mapping[str, Any]]) -> tuple[str, float, str] | None:
    """The band, score and vector of the first readable CVSS v4 vector, else of the first
    readable v3 one."""
    for kind in ("CVSS_V4", "CVSS_V3"):
        for entry in entries:
            score = cvss.score(str(entry.get("score", ""))) if entry.get("type") == kind else None
            if score is not None:
                return cvss.band(score), score, str(entry["score"])
    return None


def _affecting(record: Mapping[str, Any], ecosystem: str, name: str) -> list[Mapping[str, Any]]:
    return [
        affected
        for affected in record.get("affected") or []
        if (affected.get("package") or {}).get("ecosystem", "").split(":", 1)[0] == ecosystem
        and _same_name((affected.get("package") or {}).get("name", ""), name, ecosystem)
    ]


def _same_name(left: str, right: str, ecosystem: str) -> bool:
    if ecosystem == "PyPI":
        return left.lower().replace("_", "-").replace(".", "-") == right.lower()
    if ecosystem in ("NuGet", "Packagist"):
        return left.lower() == right.lower()
    return left == right


def osv_name(dependency: Dependency) -> str:
    """The package name OSV uses: Maven `group:artifact`, the others as in the inventory."""
    return dependency.name


# -- online ------------------------------------------------------------------------------------


def query(client: Client, dependencies: Iterable[Dependency]) -> dict[str, list[Advisory]]:
    """Advisories per package URL, for dependencies with an exact version."""
    wanted = [dependency for dependency in dependencies if _queryable(dependency)]
    ids: dict[str, list[str]] = {}
    for start in range(0, len(wanted), BATCH):
        ids.update(_batch(client, wanted[start : start + BATCH]))
    return {
        dependency.purl: _advisories(client, dependency, ids.get(dependency.purl, []))
        for dependency in wanted
    }


def _queryable(dependency: Dependency) -> bool:
    """A dependency with an exact version, in an ecosystem OSV covers, that has a version in its
    package URL."""
    return (
        bool(dependency.version) and dependency.ecosystem in ECOSYSTEMS and "@" in dependency.purl
    )


def _batch(client: Client, chunk: list[Dependency]) -> dict[str, list[str]]:
    """The IDs of the vulnerabilities OSV knows for each dependency, by package URL."""
    response = client.post(
        f"{API}/querybatch",
        {"queries": [{"package": {"purl": dependency.purl}} for dependency in chunk]},
    )
    results = _results(response, len(chunk))
    return {
        dependency.purl: _ids(result) for dependency, result in zip(chunk, results, strict=True)
    }


def _results(response: object, size: int) -> list[Any]:  # Any: OSV's JSON
    """A batch answer's results, one per query; an incomplete answer means nothing counts as
    measured."""
    results = response.get("results") if isinstance(response, dict) else None
    if not isinstance(results, list) or len(results) != size:
        raise NetworkError("OSV gave an incomplete answer")
    return results


def _ids(result: Any) -> list[str]:  # Any: one result of OSV's JSON
    return [str(item["id"]) for item in (result or {}).get("vulns") or []]


def _advisories(client: Client, dependency: Dependency, ids: list[str]) -> list[Advisory]:
    fetched = [_record(client, identifier) for identifier in ids]
    records = [record for record in fetched if record is not None]
    ecosystem = ECOSYSTEMS[dependency.ecosystem]
    return [advisory(record, ecosystem, osv_name(dependency)) for record in records]


def _record(client: Client, identifier: str) -> dict[str, Any] | None:
    """A vulnerability's record. A record OSV no longer has (removed, or withdrawn since the
    batch answer) does not count; an unreachable OSV raises NetworkError in the client."""
    record = client.get(f"{API}/vulns/{quote(identifier, safe='')}")
    return record if isinstance(record, dict) and not record.get("withdrawn") else None


# -- offline -----------------------------------------------------------------------------------


class OfflineDatabase:
    """An OSV database on disk: `<ecosystem>/all.zip` files as OSV-Scanner downloads them (under
    an `osv-scanner/` folder or directly)."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._loaded: dict[str, dict[str, list[dict[str, Any]]] | None] = {}

    def _records(self, ecosystem: str) -> dict[str, list[dict[str, Any]]] | None:
        """An ecosystem's records by package name; ``None`` without a readable archive, so its
        packages are not measured."""
        if ecosystem not in self._loaded:
            archives = (
                self.root / "osv-scanner" / ecosystem / "all.zip",
                self.root / ecosystem / "all.zip",
            )
            archive = next((item for item in archives if item.is_file()), None)
            try:
                self._loaded[ecosystem] = _read_archive(archive, ecosystem) if archive else None
            except (OSError, zipfile.BadZipFile):
                self._loaded[ecosystem] = None
        return self._loaded[ecosystem]

    def missing(self) -> list[str]:
        """The ecosystems asked for that have no readable archive."""
        return sorted(name for name, records in self._loaded.items() if records is None)

    def query(self, dependencies: Iterable[Dependency]) -> dict[str, list[Advisory]]:
        found: dict[str, list[Advisory]] = {}
        for dependency in dependencies:
            lookup = _Lookup.of(dependency)
            advisories = self._advisories(lookup) if lookup else None
            if advisories is not None:
                found[dependency.purl] = advisories
        return found

    def _advisories(self, lookup: _Lookup) -> list[Advisory] | None:
        """The advisories affecting a dependency; ``None`` without a readable archive."""
        known = self._records(lookup.ecosystem)
        if known is None:
            return None
        records = {
            str(record.get("id")): record
            for record in known.get(_key(lookup.ecosystem, lookup.name), [])
            if lookup.affected_by(record)
        }
        return [advisory(record, lookup.ecosystem, lookup.name) for record in records.values()]


@dataclass(frozen=True)
class _Lookup:
    """A dependency as OSV knows it: ecosystem, package name and exact version."""

    ecosystem: str
    name: str
    version: str

    @classmethod
    def of(cls, dependency: Dependency) -> _Lookup | None:
        """``None`` without an exact version or outside the ecosystems OSV covers."""
        version = dependency.exact_version
        if not version or dependency.ecosystem not in ECOSYSTEMS:
            return None
        return cls(ECOSYSTEMS[dependency.ecosystem], osv_name(dependency), version)

    def affected_by(self, record: Mapping[str, Any]) -> bool:
        """Whether a record, unless withdrawn, affects this version of the package."""
        if record.get("withdrawn"):
            return False
        affecting = _affecting(record, self.ecosystem, self.name)
        return any(affects(entry, self.version) for entry in affecting)


def _read_archive(archive: Path, ecosystem: str) -> dict[str, list[dict[str, Any]]]:
    """The records of one ecosystem's archive, by affected package name."""
    by_name: dict[str, list[dict[str, Any]]] = defaultdict(list)
    with zipfile.ZipFile(archive) as bundle:
        for member in (name for name in bundle.namelist() if name.endswith(".json")):
            try:
                record = json.loads(bundle.read(member))
            except (ValueError, KeyError):
                continue
            for affected in record.get("affected") or []:
                name = (affected.get("package") or {}).get("name")
                if name:
                    by_name[_key(ecosystem, name)].append(record)
    return by_name


def _key(ecosystem: str, name: str) -> str:
    if ecosystem == "PyPI":
        return name.lower().replace("_", "-").replace(".", "-")
    return name.lower() if ecosystem in ("NuGet", "Packagist") else name


def affects(affected: Mapping[str, Any], version: str) -> bool:
    """Whether an `affected` entry covers a version: listed explicitly, or inside one of its
    SEMVER or ECOSYSTEM ranges."""
    if version in (affected.get("versions") or []):
        return True
    ecosystem = str((affected.get("package") or {}).get("ecosystem", ""))
    return any(
        _in_range(
            range_.get("events") or [],
            Version(version, "semver" if range_["type"] == "SEMVER" else scheme_of(ecosystem)),
        )
        for range_ in _version_ranges(affected)
    )


def _in_range(events: list[Mapping[str, Any]], target: Version) -> bool:
    """OSV's evaluation: events in version order, the last one that applies decides. Event
    versions are ordered by the target's scheme."""

    def version(value: object) -> Version:
        return Version(str(value), target.scheme)

    def order(event: Mapping[str, Any]) -> tuple[bool, Version]:
        start = event.get("introduced") == "0"  # "0" is before every version, pre-releases too
        return (not start, version("0" if start else _event_value(event)))

    hit = False
    for event in sorted(events, key=order):
        if "introduced" in event:
            hit = hit or event["introduced"] == "0" or target >= version(event["introduced"])
        elif ("fixed" in event and target >= version(event["fixed"])) or (
            "last_affected" in event and target > version(event["last_affected"])
        ):
            hit = False
    return hit


def _event_value(event: Mapping[str, Any]) -> str:
    return next((str(value) for key, value in event.items() if key != "limit"), "0")
