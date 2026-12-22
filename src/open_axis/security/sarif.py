"""SARIF 2.1.0 import for the findings-based models (SPEC §9.3.1, §9.4).

Results become findings with rule IDs `<model>/<engine>/<rule>`. A finding's message is the rule's
own description, never the result message, which may quote matched source code (SPEC §16.5).
Results outside the repository are dropped (with a note); results that are not failures (`kind`
other than `fail`, or `baselineState` `absent`) are skipped; results the tool marks as suppressed
are imported as `ACCEPTED` with the tool's justification as remark. Malformed parts of a log are
skipped, never fatal.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

from open_axis.core.findings import Finding, Location, folded, quoted
from open_axis.security.security import (
    Located,
    fingerprints,
    severity_from_level,
    severity_from_score,
)

_CWE = re.compile(r"cwe[-_/ :]*(\d{1,7})(?!\d)", re.IGNORECASE)
_ENGINE = re.compile(r"[^a-z0-9._-]+")
_ENGINES = {"semgrep": "opengrep", "opengrep": "opengrep"}
MESSAGE_LIMIT = 1000


class SarifError(ValueError):
    """The file is not SARIF 2.1.0 that Open Axis can read."""


@dataclass(frozen=True)
class _Result:
    rule: str
    path: str
    start: int
    end: int
    severity: str
    message: str
    help: str | None
    cwe: tuple[int, ...]
    tool: str
    suppressed: str | None  # the justification, when the tool suppressed the result


def read(path: Path) -> dict[str, Any]:
    """Read and parse a SARIF file (UTF-8, with or without a byte order mark)."""
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise SarifError("not UTF-8") from error
    return load(text)


def load(text: str) -> dict[str, Any]:
    """Parse a SARIF document."""
    text = text.removeprefix("\ufeff")
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as error:
        raise SarifError(f"not JSON: {error}") from error
    if not isinstance(data, dict) or not isinstance(data.get("runs"), list):
        raise SarifError("not a SARIF log: no runs")
    version = data.get("version")
    if version not in (None, "2.1.0"):
        raise SarifError(f"unsupported SARIF version {version}")
    return data


def import_findings(
    data: Mapping[str, Any],
    model: str,
    repo: Path,
    lines_of: Callable[[str], Sequence[str] | None],
    *,
    notes: list[str] | None = None,
) -> list[Finding]:
    """Findings of one SARIF log for a model (`security` or `reliability`)."""
    dropped: list[int] = []
    results = [
        result for run in _dicts(data.get("runs")) for result in _run(run, model, repo, dropped)
    ]
    if dropped and notes is not None:
        notes.append(f"skipped {len(dropped)} result(s) outside the repository or unreadable")
    texts = {result.path: list(lines_of(result.path) or ()) for result in results}
    prints = fingerprints((Located(r.rule, r.path, r.start) for r in results), texts)
    return [_finding(result, model, digest) for result, digest in zip(results, prints, strict=True)]


def _run(run: Mapping[str, Any], model: str, repo: Path, dropped: list[int]) -> Iterable[_Result]:
    driver = _get(run, "tool", "driver")
    engine = _engine(driver)
    rules = _rules(driver, run)
    where = (repo, _base_uris(run, repo))
    for raw in filter(_is_failure, _dicts(run.get("results"))):
        try:
            result = _result(raw, rules, engine=engine, model=model, where=where)
        except (ValueError, TypeError, AttributeError):
            result = None
        if result is None:
            dropped.append(1)
        else:
            yield result


def _engine(driver: Mapping[str, Any]) -> str:
    """The engine part of rule IDs: the tool's name, with Semgrep's results read as Opengrep's."""
    name = str(driver.get("name") or "sarif").lower()
    return next(
        (engine for key, engine in _ENGINES.items() if key in name),
        _ENGINE.sub("-", name).strip("-") or "sarif",
    )


def _is_failure(raw: Mapping[str, Any]) -> bool:
    """A result that reports a problem: not a pass, not inapplicable, not gone from the code."""
    return raw.get("kind", "fail") == "fail" and raw.get("baselineState") != "absent"


def _rules(driver: Mapping[str, Any], run: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    rules: dict[str, Mapping[str, Any]] = {}
    for component in [driver, *_dicts(_get(run, "tool").get("extensions"))]:
        for rule in _dicts(component.get("rules")):
            if isinstance(rule.get("id"), str):
                rules[rule["id"]] = rule
    return rules


def _base_uris(run: Mapping[str, Any], repo: Path) -> dict[str, str]:
    """The run's base URIs, with the repository as `%SRCROOT%` unless the run names another."""
    bases = _declared_bases(run)
    bases.setdefault("%SRCROOT%", repo.as_uri() + "/")
    return bases


def _declared_bases(run: Mapping[str, Any]) -> dict[str, str]:
    return {
        key: value["uri"]
        for key, value in _get(run, "originalUriBaseIds").items()
        if isinstance(value, dict) and isinstance(value.get("uri"), str)
    }


def _result(
    raw: Mapping[str, Any],
    rules: Mapping[str, Mapping[str, Any]],
    *,
    engine: str,
    model: str,
    where: tuple[Path, dict[str, str]],
) -> _Result | None:
    rule_id = raw.get("ruleId") or _get(raw, "rule").get("id")
    if not isinstance(rule_id, str) or not rule_id.strip("-. "):
        return None
    rule = rules.get(rule_id, {})
    location = _location(raw, *where)
    if location is None:
        return None
    path, start, end = location
    return _Result(
        rule=f"{model}/{engine}/{_ENGINE.sub('-', rule_id.lower()).strip('-')}",
        path=path,
        start=start,
        end=end,
        severity=_severity(raw, rule),
        message=_rule_text(rule, ("shortDescription", "fullDescription", "name")) or rule_id,
        help=_rule_text(rule, ("help", "fullDescription")),
        cwe=_cwe(rule, raw),
        tool=engine,
        suppressed=_suppression(raw),
    )


def _location(
    raw: Mapping[str, Any], repo: Path, bases: Mapping[str, str]
) -> tuple[str, int, int] | None:
    physical = _get(_first_location(raw), "physicalLocation")
    artifact = _get(physical, "artifactLocation")
    uri = artifact.get("uri")
    if not isinstance(uri, str):
        return None
    path = _repository_path(uri, bases.get(str(artifact.get("uriBaseId") or "")), repo)
    if path is None:
        return None
    region = _get(physical, "region")
    start = _int(region.get("startLine"), 1)
    return (path, start, max(start, _int(region.get("endLine"), start)))


def _repository_path(uri: str, base: str | None, repo: Path) -> str | None:
    """A repository-relative path, or ``None`` for anything outside the repository."""
    parsed = urlparse(uri)
    if parsed.scheme == "file":
        return _inside(Path(url2pathname(parsed.path)), repo)
    if len(parsed.scheme) == 1 or uri.startswith("/"):  # a plain path, or a Windows drive
        return _inside(Path(unquote(uri)), repo)
    if parsed.scheme:
        return None
    return _relative_path(uri, base, repo)


def _relative_path(uri: str, base: str | None, repo: Path) -> str | None:
    """A relative URI, under its base when that lies in the repository. A base outside the
    repository (a CI checkout path) is ignored: the URI is read as relative to the root."""
    inside = _under_base(uri, base, repo)
    if inside is not None:
        return inside
    relative = PurePosixPath(unquote(uri).replace("\\", "/"))
    if relative.is_absolute() or ".." in relative.parts:
        return None
    return relative.as_posix().removeprefix("./")


def _under_base(uri: str, base: str | None, repo: Path) -> str | None:
    if not base or urlparse(base).scheme != "file":
        return None
    return _inside(Path(url2pathname(urlparse(base).path)) / unquote(uri), repo)


def _inside(absolute: Path, repo: Path) -> str | None:
    try:
        # Resolve the directories, not the file: a scanner reading a tree of links reports the
        # link, and its path, not the link's target, names the file in the repository.
        located = absolute.parent.resolve() / absolute.name
        inside = located.relative_to(repo.resolve())
    except (ValueError, OSError):
        return None
    return None if ".." in inside.parts else inside.as_posix()


def _severity(raw: Mapping[str, Any], rule: Mapping[str, Any]) -> str:
    for properties in (_get(raw, "properties"), _get(rule, "properties")):
        score = properties.get("security-severity")
        try:
            return severity_from_score(float(str(score)))
        except (TypeError, ValueError):
            continue
    level = raw.get("level") or _get(rule, "defaultConfiguration").get("level")
    return severity_from_level(level if isinstance(level, str) else None)


def _cwe(rule: Mapping[str, Any], raw: Mapping[str, Any]) -> tuple[int, ...]:
    """The CWE numbers that the rule's and result's properties, the rule's relationships and the
    result's taxa name."""
    texts = [*_property_cwes(rule), *_property_cwes(raw), *_relationship_cwes(rule)]
    texts += _taxon_cwes(raw)
    numbers = {int(match) for text in texts for match in _CWE.findall(text)}
    return tuple(sorted(numbers))


def _property_cwes(source: Mapping[str, Any]) -> list[str]:
    """The tags and `cwe` property, which may name CWEs."""
    properties = _get(source, "properties")
    cwe = properties.get("cwe")
    tags = [str(tag) for tag in _list(properties.get("tags"))]
    return tags + [str(item) for item in (cwe if isinstance(cwe, list) else [cwe]) if item]


def _relationship_cwes(rule: Mapping[str, Any]) -> list[str]:
    targets = [_get(relation, "target") for relation in _list(rule.get("relationships"))]
    return [f"CWE-{target.get('id')}" for target in targets if _is_cwe(target)]


def _taxon_cwes(raw: Mapping[str, Any]) -> list[str]:
    taxa = [taxon for taxon in _dicts(raw.get("taxa")) if _is_cwe(taxon)]
    return [f"CWE-{_get(taxon, 'id') or taxon.get('id')}" for taxon in taxa]


def _is_cwe(reference: Mapping[str, Any]) -> bool:
    """Whether a reference is to the CWE taxonomy."""
    return str(_get(reference, "toolComponent").get("name", "")).upper() == "CWE"


def _suppression(raw: Mapping[str, Any]) -> str | None:
    for suppression in _list(raw.get("suppressions")):
        if isinstance(suppression, dict) and suppression.get("status") not in (
            "rejected",
            "underReview",
        ):
            return str(suppression.get("justification") or "suppressed by the tool")
    return None


def _rule_text(rule: Mapping[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = rule.get(key)
        text = value.get("text") if isinstance(value, dict) else value
        if isinstance(text, str) and text.strip():
            return text.strip()[:MESSAGE_LIMIT]
    return None


def _finding(result: _Result, model: str, digest: str) -> Finding:
    return Finding(
        fingerprint=digest,
        rule=result.rule,
        model=model,
        prop=None,
        severity=result.severity,
        location=Location(result.path, result.start, result.end),
        message=quoted(folded(result.message)) or result.rule,
        status="ACCEPTED" if result.suppressed else "RAW",
        remark=result.suppressed,
        cwe=result.cwe,
        tool=result.tool,
        tool_guidance=result.help,
    )


def _get(mapping: Any, *keys: str) -> Mapping[str, Any]:
    current = mapping
    for key in keys:
        current = current.get(key) if isinstance(current, dict) else None
    return current if isinstance(current, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _dicts(value: Any) -> list[dict[str, Any]]:
    """The objects in a list, skipping anything else."""
    return [item for item in _list(value) if isinstance(item, dict)]


def _first_location(raw: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """A result's first location, the one Open Axis reads."""
    locations = _list(raw.get("locations"))
    return locations[0] if locations and isinstance(locations[0], dict) else None


def _picked(mapping: Mapping[str, Any], keys: Iterable[str]) -> dict[str, Any]:
    """The entries of `mapping` for those of `keys` it has, in the order of `keys`."""
    return {key: mapping[key] for key in keys if key in mapping}


def _int(value: Any, default: int) -> int:
    return (
        value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else default
    )


_RULE_KEYS = (
    "id",
    "name",
    "shortDescription",
    "fullDescription",
    "help",
    "relationships",
    "defaultConfiguration",
)
_PROPERTY_KEYS = ("security-severity", "tags", "cwe", "precision")


def sanitized(data: Mapping[str, Any]) -> dict[str, Any]:
    """A copy of a SARIF log with what Open Axis reads and nothing that may quote source code:
    no result messages, snippets, code flows, fixes or fingerprints (SPEC §16.6)."""
    return {"version": "2.1.0", "runs": [_run_copy(run) for run in _dicts(data.get("runs"))]}


def _run_copy(run: Mapping[str, Any]) -> dict[str, Any]:
    tool = _get(run, "tool")
    return {
        "tool": {
            "driver": _component(_get(tool, "driver")),
            "extensions": [_component(item) for item in _dicts(tool.get("extensions"))],
        },
        "originalUriBaseIds": {key: {"uri": uri} for key, uri in _declared_bases(run).items()},
        "results": [_result_copy(raw) for raw in _dicts(run.get("results"))],
    }


def _component(component: Mapping[str, Any]) -> dict[str, Any]:
    rules = [
        {**_picked(rule, _RULE_KEYS), "properties": _properties(rule)}
        for rule in _dicts(component.get("rules"))
    ]
    return {"name": str(component.get("name") or "sarif"), "rules": rules}


def _properties(source: Mapping[str, Any]) -> dict[str, Any]:
    return _picked(_get(source, "properties"), _PROPERTY_KEYS)


def _result_copy(raw: Mapping[str, Any]) -> dict[str, Any]:
    copy = _picked(raw, ("ruleId", "level", "kind", "baselineState"))
    if "rule" in raw:
        copy["rule"] = {"id": _get(raw, "rule").get("id")}
    return {
        **copy,
        **_location_copy(raw),
        "properties": _properties(raw),
        "taxa": [_taxon_copy(taxon) for taxon in _dicts(raw.get("taxa"))],
        "suppressions": [
            _picked(item, ("status", "justification", "kind"))
            for item in _dicts(raw.get("suppressions"))
        ],
    }


def _location_copy(raw: Mapping[str, Any]) -> dict[str, Any]:
    """The first location's file and lines, as the only location; nothing without one."""
    location = _first_location(raw)
    if location is None:
        return {}
    physical = _get(location, "physicalLocation")
    copied = {
        "artifactLocation": _picked(_get(physical, "artifactLocation"), ("uri", "uriBaseId")),
        "region": _picked(_get(physical, "region"), ("startLine", "endLine")),
    }
    return {"locations": [{"physicalLocation": copied}]}


def _taxon_copy(taxon: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": taxon.get("id"),
        "toolComponent": {"name": _get(taxon, "toolComponent").get("name")},
    }
