"""SBOM import and export (SPEC §9.5.4).

Import reads CycloneDX and SPDX JSON documents into inventory entries. Export writes the inventory
with its risks as CycloneDX 1.6 JSON (or SPDX 2.3 JSON). Exports are deterministic: the serial
number and timestamp derive from the revision and the content, not the clock.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote

from open_axis import __version__
from open_axis.inventory import Dependency
from open_axis.open_source import spdx as expressions

if TYPE_CHECKING:
    from open_axis.open_source.open_source import OpenSourceResult
    from open_axis.open_source.osv import Advisory
    from open_axis.open_source.risk.assess import Assessment

SBOM_DIRECTORY = Path(".open-axis") / "sbom"
FORMATS = ("cyclonedx-json", "spdx-json")
# The version follows the last `@` of the last path segment, so an unencoded npm scope
# (`pkg:npm/@angular/core@16.0.0`) stays part of the name.
_PURL = re.compile(
    r"^pkg:(?P<type>[a-zA-Z][\w.+-]*)/(?P<path>(?:[^?#]*/)?[^@?#/]+|@[^?#/]+/[^@?#/]+)"
    r"(?:@(?P<version>[^?#]+))?"
)


class SbomError(ValueError):
    """The document is not a CycloneDX or SPDX JSON SBOM that Open Axis can read."""


# -- import ------------------------------------------------------------------------------------


def parse_purl(purl: str) -> tuple[str, str, str | None] | None:
    """A package URL as (type, inventory name, version); Maven names are `group:artifact`."""
    match = _PURL.match(purl.strip())
    if match is None:
        return None
    kind = match.group("type").lower()
    parts = [unquote(part) for part in match.group("path").split("/") if part]
    if not parts:
        return None
    name = (
        f"{'/'.join(parts[:-1])}:{parts[-1]}"
        if kind == "maven" and len(parts) > 1
        else "/".join(parts)
    )
    version = unquote(match.group("version")) if match.group("version") else None
    return kind, name, version


def read(path: str, text: str) -> list[Dependency]:
    """Dependencies of a CycloneDX or SPDX JSON document; `path` names it as their manifest."""
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as error:
        raise SbomError(f"not JSON: {error}") from error
    if not isinstance(data, dict):
        raise SbomError("not an SBOM")
    if data.get("bomFormat") == "CycloneDX":
        return list(_cyclonedx(path, data))
    if str(data.get("spdxVersion", "")).startswith("SPDX-"):
        return list(_spdx(path, data))
    raise SbomError("neither CycloneDX nor SPDX JSON")


def _cyclonedx(path: str, data: Mapping[str, Any]) -> Iterator[Dependency]:
    sbom = _CycloneDx(path, _direct_references(data))
    for component in _components(data.get("components") or []):
        dependency = sbom.dependency(component)
        if dependency is not None:
            yield dependency


def _direct_references(data: Mapping[str, Any]) -> set[Any] | None:  # Any: the SBOM's JSON
    """What the root component depends on; ``None`` when the SBOM does not say."""
    root = _root_reference(data)
    return next(
        (
            set(entry.get("dependsOn") or [])
            for entry in _dependency_entries(data)
            if root and entry.get("ref") == root
        ),
        None,
    )


def _root_reference(data: Mapping[str, Any]) -> Any:  # Any: the SBOM's JSON
    return ((data.get("metadata") or {}).get("component") or {}).get("bom-ref")


def _dependency_entries(data: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [entry for entry in data.get("dependencies") or [] if isinstance(entry, dict)]


@dataclass(frozen=True)
class _CycloneDx:
    """An imported CycloneDX SBOM: its path and what its root component depends on. Without
    that, every component counts as direct."""

    path: str
    direct: set[Any] | None  # Any: the SBOM's JSON

    def dependency(self, component: Mapping[str, Any]) -> Dependency | None:
        """A component as a locked dependency; ``None`` when it is excluded or has no readable
        package URL."""
        parsed = _component_purl(component)
        if parsed is None:
            return None
        kind, name, version = parsed
        reference = component.get("bom-ref", component["purl"])
        return Dependency(
            kind,
            name,
            version or component.get("version"),
            self.path,
            direct=self.direct is None or reference in self.direct,
            locked=True,
            license=_cyclonedx_license(component.get("licenses") or []),
        )


def _component_purl(component: Mapping[str, Any]) -> tuple[str, str, str | None] | None:
    if component.get("scope") == "excluded" or not isinstance(component.get("purl"), str):
        return None
    return parse_purl(component["purl"])


def _components(components: Sequence[Any]) -> Iterator[Mapping[str, Any]]:
    for component in components:
        if isinstance(component, dict):
            yield component
            yield from _components(component.get("components") or [])


def _cyclonedx_license(licenses: Sequence[Any]) -> str | None:
    found = []
    for entry in licenses:
        if not isinstance(entry, dict):
            continue
        if isinstance(entry.get("expression"), str):
            found.append(entry["expression"])
        license_ = entry.get("license") or {}
        identifier = license_.get("id") or license_.get("name")
        if isinstance(identifier, str):
            found.append(identifier)
    return " AND ".join(found) if found else None


def _spdx(path: str, data: Mapping[str, Any]) -> Iterator[Dependency]:
    """The packages of an SPDX document, except the ones it describes; direct when the
    described element depends on them (or when no dependency is recorded)."""
    described = set(_related(data, "DESCRIBES")) | set(data.get("documentDescribes") or [])
    direct = set(_related(data, "DEPENDS_ON", described))
    for package in data.get("packages") or []:
        if isinstance(package, dict) and package.get("SPDXID") not in described:
            dependency = _spdx_dependency(path, package)
            if dependency is not None:
                identifier = package.get("SPDXID")
                yield replace(dependency, direct=not direct or identifier in direct)


def _related(data: Mapping[str, Any], kind: str, sources: set[str] | None = None) -> Iterator[str]:
    """The elements of the relationships of one kind (from some sources, when given)."""
    for item in data.get("relationships") or []:
        if not isinstance(item, dict) or item.get("relationshipType") != kind:
            continue
        if sources is None or item.get("spdxElementId") in sources:
            yield str(item.get("relatedSpdxElement"))


def _spdx_dependency(path: str, package: Mapping[str, Any]) -> Dependency | None:
    """A package with a purl as a locked dependency, with its concluded or declared license."""
    purl = _spdx_purl(package)
    parsed = parse_purl(purl) if isinstance(purl, str) else None
    if parsed is None:
        return None
    kind, name, version = parsed
    return Dependency(
        kind,
        name,
        version or package.get("versionInfo"),
        path,
        locked=True,
        license=_spdx_license(package),
    )


def _spdx_purl(package: Mapping[str, Any]) -> Any:  # Any: the SBOM's JSON
    """The locator of a package's first package URL reference."""
    return next(
        (
            ref.get("referenceLocator")
            for ref in package.get("externalRefs") or []
            if isinstance(ref, dict) and ref.get("referenceType") == "purl"
        ),
        None,
    )


def _spdx_license(package: Mapping[str, Any]) -> str | None:
    """The concluded license, else the declared one; neither when SPDX asserts none."""
    declared = package.get("licenseConcluded") or package.get("licenseDeclared")
    return None if declared in (None, "NOASSERTION", "NONE") else str(declared)


def imported(repo: Path, paths: Sequence[str]) -> tuple[list[Dependency], list[str]]:
    """Dependencies of the SBOMs named in `open_source.sbom` and those in `.open-axis/sbom/`;
    files behind symbolic links or outside the repository are skipped."""
    directory = repo / SBOM_DIRECTORY
    candidates = [repo / path for path in paths]
    if directory.is_dir() and not directory.is_symlink():
        candidates += sorted(directory.glob("*.json"))
    found: list[Dependency] = []
    notes: list[str] = []
    for file in dict.fromkeys(candidates):
        relative = _inside(repo, file)
        if relative is None or file.is_symlink() or not file.is_file():
            notes.append(f"skipped SBOM {file.name}: not a file in the repository")
            continue
        try:
            found += read(relative, file.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, SbomError) as error:
            notes.append(f"skipped SBOM {relative}: {error}")
    return found, notes


def _inside(repo: Path, file: Path) -> str | None:
    try:
        return file.resolve().relative_to(repo.resolve()).as_posix()
    except (OSError, ValueError):
        return None


# -- export ------------------------------------------------------------------------------------


def cyclonedx(
    result: OpenSourceResult, *, name: str, revision: str | None, timestamp: str
) -> dict[str, Any]:
    """A CycloneDX 1.6 JSON document of the inventory with risk and rating properties, and the
    dependency graph the lockfiles record."""
    items = sorted(
        result.assessments, key=lambda item: (item.dependency.purl, item.dependency.manifest)
    )
    references = _references(items)
    components = [
        _cyclonedx_component(item, reference)
        for item, reference in zip(items, references, strict=True)
    ]
    direct = sorted(
        reference
        for item, reference in zip(items, references, strict=True)
        if item.dependency.direct
    )
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "serialNumber": f"urn:uuid:{_identity(revision, components)}",
        "version": 1,
        "metadata": _cyclonedx_metadata(result, (name, revision), timestamp),
        "components": components,
        "dependencies": [{"ref": "root", "dependsOn": direct}, *_graph(items, references)],
        "vulnerabilities": _vulnerabilities(items, references),
    }


def _cyclonedx_metadata(
    result: OpenSourceResult, root: tuple[str, str | None], timestamp: str
) -> dict[str, Any]:
    """The tool and the root component, with the open-source ratings as its properties."""
    name, revision = root
    return {
        "timestamp": timestamp,
        "tools": {
            "components": [{"type": "application", "name": "open-axis", "version": __version__}]
        },
        "component": {
            "type": "application",
            "bom-ref": "root",
            "name": name,
            **({"version": revision} if revision else {}),
            "properties": _rating_properties(result),
        },
    }


def _rating_properties(result: OpenSourceResult) -> list[dict[str, str]]:
    properties = [
        {"name": f"open-axis:ratings:{dimension}", "value": _number(value)}
        for dimension, value in result.ratings.dimensions.items()
        if value is not None
    ]
    if result.ratings.overall is not None:
        properties.append(
            {"name": "open-axis:ratings:open_source", "value": _number(result.ratings.overall)}
        )
    return properties


_METHODS = {"CVSS:4.0": "CVSSv4", "CVSS:3.1": "CVSSv31", "CVSS:3.0": "CVSSv3"}


def _references(items: Sequence[Any]) -> list[str]:
    """A unique `bom-ref` per component: its package URL, numbered when two manifests declare
    the same one differently (a range here, another there)."""
    counts = Counter(item.dependency.purl for item in items)
    seen: Counter[str] = Counter()
    references = []
    for item in items:
        purl = item.dependency.purl
        seen[purl] += 1
        references.append(purl if counts[purl] == 1 else f"{purl}#{seen[purl]}")
    return references


def _graph(items: Sequence[Any], references: Sequence[str]) -> list[dict[str, Any]]:
    """Each component's own dependencies, as its lockfile records them."""
    by_key: dict[tuple[str, str], list[str]] = defaultdict(list)
    for item, reference in zip(items, references, strict=True):
        by_key[(item.dependency.ecosystem, item.dependency.key)].append(reference)
    graph = []
    for item, reference in zip(items, references, strict=True):
        needed = sorted(
            {
                target
                for name in item.dependency.requires
                for target in by_key.get((item.dependency.ecosystem, name), [])
                if target != reference
            }
        )
        if needed:
            graph.append({"ref": reference, "dependsOn": needed})
    return graph


def _vulnerabilities(items: Sequence[Any], references: Sequence[str]) -> list[dict[str, Any]]:
    """CycloneDX vulnerabilities: one per advisory and affected component, with its rating."""
    found = [
        _vulnerability(advisory, item.dependency, reference)
        for item, reference in zip(items, references, strict=True)
        for advisory in item.advisories
    ]
    return sorted(found, key=lambda entry: entry["bom-ref"])


def _vulnerability(advisory: Advisory, dependency: Dependency, reference: str) -> dict[str, Any]:
    """One advisory affecting one component, with the version that fixes it."""
    fix = advisory.fix_after(dependency.exact_version or "")
    entry: dict[str, Any] = {
        "bom-ref": f"{advisory.id}/{reference}",
        "id": advisory.id,
        "source": {"name": "OSV", "url": advisory.url},
        "ratings": [_rating(advisory)],
        "affects": [{"ref": reference}],
    }
    if advisory.cwe:
        entry["cwes"] = list(advisory.cwe)
    if advisory.aliases:
        entry["references"] = [
            {"id": alias, "source": {"name": "OSV"}} for alias in advisory.aliases
        ]
    entry["recommendation"] = f"Upgrade to {fix}." if fix else "No fixed version yet."
    return entry


def _rating(advisory: Advisory) -> dict[str, Any]:
    """OSV's severity, with the CVSS score and vector when the advisory has them."""
    rating: dict[str, Any] = {"source": {"name": "OSV"}, "severity": advisory.severity}
    if advisory.score is not None and advisory.vector:
        method = _METHODS.get(advisory.vector.split("/", 1)[0], "other")
        rating |= {"score": advisory.score, "method": method, "vector": advisory.vector}
    return rating


def _cyclonedx_component(item: Any, reference: str) -> dict[str, Any]:
    dependency: Dependency = item.dependency
    group, simple = _group_and_name(dependency)
    component: dict[str, Any] = {
        "type": "library",
        "bom-ref": reference,
        "name": simple or dependency.name,
        "purl": dependency.purl,
        "scope": "required",
        "evidence": {"occurrences": [{"location": dependency.manifest}]},
        "properties": [
            {"name": "open-axis:transitive", "value": str(not dependency.direct).lower()},
            {"name": "open-axis:managed", "value": str(dependency.managed).lower()},
            *_release_properties(item.releases),
            *_risk_properties(item),
        ],
    }
    if group:
        component["group"] = group
    if dependency.version:
        component["version"] = dependency.version
    if item.license:  # from the lockfile, else the registry
        component["licenses"] = [_license_entry(item.license)]
    return component


def _group_and_name(dependency: Dependency) -> tuple[str, str]:
    """A Maven `group:artifact`, or a namespaced name split at its last `/`."""
    if dependency.ecosystem == "maven":
        group, _, simple = dependency.name.partition(":")
        return group, simple
    group, _, simple = dependency.name.rpartition("/")
    return (group, simple) if simple else ("", dependency.name)


def _risk_properties(item: Any) -> list[dict[str, str]]:  # Any: as in _cyclonedx_component
    """The risk of each dimension that was measured and is not excluded."""
    return [
        {"name": f"open-axis:risk:{dimension}", "value": risk}
        for dimension, risk in item.risks.items()
        if risk is not None and dimension not in item.excluded
    ]


def _release_properties(history: Any) -> list[dict[str, str]]:
    """The release date of the version in use, and the next and latest versions (SPEC §9.5.4)."""
    if history is None:
        return []
    found = []
    if history.released:
        found.append({"name": "open-axis:release_date", "value": history.released})
    for label, entry in (("next", history.next), ("latest", history.latest)):
        if entry:
            found.append({"name": f"open-axis:{label}_version", "value": entry[0]})
            found.append({"name": f"open-axis:{label}_release_date", "value": entry[1]})
    return found


def _declared(license_: str) -> str:
    """An SPDX `licenseDeclared` value: the expression, when it is a valid one."""
    if license_ and expressions.is_valid(license_):
        return expressions.normalised(license_)
    return "NOASSERTION"


def _license_entry(license_: str) -> dict[str, Any]:
    if expressions.is_valid(license_.strip()):
        return {"expression": expressions.normalised(license_.strip())}
    return {"license": {"name": license_.strip()}}


def spdx(
    result: OpenSourceResult, *, name: str, revision: str | None, timestamp: str
) -> dict[str, Any]:
    """An SPDX 2.3 JSON document of the inventory; risks are package annotations."""
    items = sorted(
        result.assessments, key=lambda item: (item.dependency.purl, item.dependency.manifest)
    )
    creator = f"Tool: open-axis-{__version__}"
    packages = [_spdx_root(name, revision)]
    relationships = [_relationship("SPDXRef-DOCUMENT", "DESCRIBES", "SPDXRef-Root")]
    for index, item in enumerate(items, start=1):
        identifier = f"SPDXRef-Package-{index}"
        packages.append(_spdx_package(item, identifier, (creator, timestamp)))
        relationships.append(_root_relationship(item.dependency, identifier))
    relationships += _spdx_edges(items)
    namespace = f"https://spdx.org/spdxdocs/open-axis-{_identity(revision, packages)}"
    return {
        "spdxVersion": "SPDX-2.3",
        "dataLicense": "CC0-1.0",
        "SPDXID": "SPDXRef-DOCUMENT",
        "name": f"{name} dependencies",
        "documentNamespace": namespace,
        "creationInfo": {"created": timestamp, "creators": [creator]},
        "packages": packages,
        "relationships": relationships,
    }


def _spdx_root(name: str, revision: str | None) -> dict[str, Any]:
    return {
        "SPDXID": "SPDXRef-Root",
        "name": name,
        **({"versionInfo": revision} if revision else {}),
        "downloadLocation": "NOASSERTION",
        "filesAnalyzed": False,
        "licenseConcluded": "NOASSERTION",
        "licenseDeclared": "NOASSERTION",
        "copyrightText": "NOASSERTION",
    }


def _relationship(element: str, kind: str, related: str) -> dict[str, Any]:
    return {"spdxElementId": element, "relationshipType": kind, "relatedSpdxElement": related}


def _root_relationship(dependency: Dependency, identifier: str) -> dict[str, Any]:
    """The root depends on a direct dependency; a transitive one is related otherwise."""
    if dependency.direct:
        return _relationship("SPDXRef-Root", "DEPENDS_ON", identifier)
    return _relationship("SPDXRef-Root", "OTHER", identifier) | {"comment": "transitive dependency"}


def _spdx_package(item: Assessment, identifier: str, annotator: tuple[str, str]) -> dict[str, Any]:
    """A dependency as an SPDX package, with its purl and its risks as annotations."""
    dependency, (creator, timestamp) = item.dependency, annotator
    license_ = item.license.strip() if item.license else ""
    return {
        "SPDXID": identifier,
        "name": dependency.name,
        **({"versionInfo": dependency.version} if dependency.version else {}),
        "downloadLocation": "NOASSERTION",
        "filesAnalyzed": False,
        "licenseConcluded": "NOASSERTION",
        "licenseDeclared": _declared(license_),
        "copyrightText": "NOASSERTION",
        "externalRefs": [
            {
                "referenceCategory": "PACKAGE-MANAGER",
                "referenceType": "purl",
                "referenceLocator": dependency.purl,
            }
        ],
        "annotations": [
            {
                "annotationType": "OTHER",
                "annotator": creator,
                "annotationDate": timestamp,
                "comment": f"open-axis:risk:{dimension}={risk}",
            }
            for dimension, risk in item.risks.items()
            if risk is not None and dimension not in item.excluded
        ],
    }


def utc(committed: str | None) -> str:
    """A commit date as `YYYY-MM-DDThh:mm:ssZ`, which SPDX requires and CycloneDX accepts; the
    epoch for a repository without commits."""
    if committed is None:
        return "1970-01-01T00:00:00Z"
    return datetime.fromisoformat(committed).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _spdx_edges(items: Sequence[Any]) -> list[dict[str, str]]:
    """`DEPENDS_ON` between packages, as their lockfiles record what each needs."""
    identifiers = [f"SPDXRef-Package-{index}" for index in range(1, len(items) + 1)]
    edges = _graph(items, identifiers)
    return [
        {"spdxElementId": edge["ref"], "relationshipType": "DEPENDS_ON", "relatedSpdxElement": to}
        for edge in edges
        for to in edge["dependsOn"]
    ]


def _identity(revision: str | None, content: Any) -> uuid.UUID:
    digest = hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
    return uuid.uuid5(uuid.NAMESPACE_URL, f"open-axis:{revision}:{digest}")


def _number(value: float) -> str:
    return f"{value:.2f}"
