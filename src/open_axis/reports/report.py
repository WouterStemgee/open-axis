"""Renderers for change checks and analyses (SPEC §15)."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any
from urllib.parse import quote
from xml.sax.saxutils import quoteattr

from open_axis import __version__
from open_axis.assessment.change import CheckResult
from open_axis.core.findings import (
    RULES,
    SCHEMA_VERSION,
    Finding,
    counted,
    folded,
    one_line,
    severity_rank,
)
from open_axis.core.rating import display

FORMATS = ("text", "json", "markdown", "sarif", "junit", "github")
GAMING_NOTE = (
    "Fix the cause. Do not split code arbitrarily, suppress rules, or change tests to make "
    "findings disappear. If you leave a finding, say why."
)
_ICON = {"critical": "🟣", "high": "🔴", "medium": "🟠", "low": "🟡", "information": "⚪"}
_SARIF_LEVEL = {
    "critical": "error",
    "high": "error",
    "medium": "warning",
    "low": "note",
    "information": "note",
}
_COLUMNS = (
    ("system_at_base", "System at base"),
    ("changed_code_before", "Changed code before"),
    ("new_and_changed_code", "New and changed code"),
)


def ordered(findings: Sequence[Finding]) -> list[Finding]:
    """Most severe first, then by path and line (SPEC §12.5)."""
    return sorted(
        findings,
        key=lambda f: (-severity_rank(f.severity), f.location.path, f.location.start_line, f.rule),
    )


def _rating_text(value: float | None) -> str:
    return "n/a" if value is None else display(value)


def _where(finding: Finding) -> str:
    unit = f" {finding.location.unit}" if finding.location.unit else ""
    return f"{finding.where}{unit}"


# Findings whose measured value and guideline say it all; every other message explains itself.
_MEASURED = ("unit_size", "unit_complexity", "unit_interfacing", "module_coupling")


def _measure_text(finding: Finding) -> str:
    measure = finding.measure
    if measure is None or finding.prop not in _MEASURED:
        return finding.message
    was = "" if measure.base_value is None else f" (was {measure.base_value:g})"
    name = finding.prop.replace("_", " ")
    return f"{name} {measure.value:g}{was}, guideline ≤ {measure.threshold:g}"


def _headline(result: CheckResult) -> list[str]:
    """The overall verdict, then a line for each model."""
    overall = "failed" if result.failed else "passed"
    width = max((len(verdict.model) for verdict in result.verdicts), default=0)
    return [
        f"open-axis: {overall if result.verdicts else 'no model was run'} "
        f"(base {result.change.base_ref or 'none'}, model {result.model_label})",
        *(f"  {item.model:<{width}}  {item.status}: {item.detail}" for item in result.verdicts),
    ]


def render_text(result: CheckResult, max_findings: int) -> str:
    """Terminal output, also used as the agent-facing report."""
    lines = [*_headline(result), ""]
    findings = ordered(result.findings)
    if not findings:
        lines.append("No new or worsened findings.")
    for number, finding in enumerate(findings[:max_findings], start=1):
        lines += [
            f"{number}. {_where(finding)}",
            f"   {_measure_text(finding)} [{finding.change}, {finding.severity}]",
            f"   {folded(finding.guidance)}",
        ]
    if len(findings) > max_findings:
        lines.append(
            f"... and {len(findings) - max_findings} more: open-axis check --detail-level full"
        )
    if result.resolved:
        lines += ["", f"Went well: {counted(len(result.resolved), 'finding')} fixed or improved."]
    if result.notes:
        lines += ["", *result.notes]
    if findings:
        lines += ["", GAMING_NOTE]
    return "\n".join(map(one_line, lines)) + "\n"


def render_json(result: CheckResult) -> str:
    """Machine-readable report (SPEC §15)."""
    data: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "tool": {"name": "open-axis", "version": __version__},
        "model": result.model_label,
        "base": {"ref": result.change.base_ref, "commit": result.change.base},
        "verdict": "failed" if result.failed else "passed",
        "verdicts": [verdict.__dict__ for verdict in result.verdicts],
        "ratings": result.ratings,
        "findings": [finding.to_dict() for finding in ordered(result.findings)],
        "unchanged": [finding.to_dict() for finding in ordered(result.unchanged)],
        "resolved": [finding.to_dict() for finding in ordered(result.resolved)],
        "notes": result.notes,
    }
    return _json(data)


def _json(document: dict[str, Any]) -> str:
    """JSON that any UTF-8 stream takes: a byte of a file name that is not UTF-8 is escaped."""
    text = json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False)
    return text.encode("utf-8", "backslashreplace").decode("utf-8") + "\n"


# Characters that give text a meaning in Markdown: code, emphasis, links, HTML, table cells.
_MARKUP = re.compile(r"[\\`*\[\]<>|&~#]")
_CODE_BREAKERS = re.compile(r"[\\`|]")


def _plain(text: str) -> str:
    """Repository text in Markdown: one line, no markup, and no mention of a GitHub user."""
    escaped = _MARKUP.sub(lambda match: "\\" + match.group(), folded(text))
    return escaped.replace("@", "@\u200b")


def _code(text: str) -> str:
    """An identifier as code; a name that would end a code span or table cell goes in HTML."""
    return f"<code>{_plain(text)}</code>" if _CODE_BREAKERS.search(text) else f"`{text}`"


def _advice(finding: Finding) -> str:
    """Open Axis's own guidance keeps its markup; a scanner's is repository text."""
    if finding.rule in RULES:
        return finding.guidance.replace("|", "\\|")
    return _plain(finding.guidance)


def render_markdown(result: CheckResult, max_findings: int) -> str:
    """Pull request comment layout (SPEC §15)."""
    icon = "❌" if result.failed else "✅"
    lines = [f"## Open Axis: {icon} {'failed' if result.failed else 'passed'}", ""]
    lines += [
        f"- **{v.model.capitalize()}**: {v.status} ({_plain(v.detail)})" for v in result.verdicts
    ]
    lines += [
        "",
        f"<sub>Model {_plain(result.model_label)}; "
        f"base {_plain(result.change.base_ref or 'none')}.</sub>",
        "",
    ]
    lines += _markdown_findings("Failed checks", ordered(result.findings)[:max_findings])
    lines += _markdown_collapsed("Non-urgent findings", ordered(result.unchanged)[:max_findings])
    if result.resolved:
        lines += [
            "### Things that went well",
            "",
            f"You fixed or improved {len(result.resolved)} findings.",
            "",
        ]
    lines += _markdown_ratings(result)
    return "\n".join(lines) + "\n"


def _markdown_findings(title: str, findings: list[Finding]) -> list[str]:
    if not findings:
        return []
    rows = [
        f"### {title}",
        "",
        "| Risk | Finding | Details | Location | Action |",
        "|---|---|---|---|---|",
    ]
    rows += [_markdown_row(finding) for finding in findings]
    return [*rows, ""]


def _markdown_collapsed(title: str, findings: list[Finding]) -> list[str]:
    if not findings:
        return []
    body = _markdown_findings(title, findings)[1:]
    return [f"<details><summary>{title} ({len(findings)})</summary>", "", *body, "</details>", ""]


def _markdown_row(finding: Finding) -> str:
    rule = RULES.get(finding.rule)
    name = rule.title if rule else finding.rule
    cells = [
        f"{_ICON.get(finding.severity, '')} {finding.severity}",
        name if rule else _plain(name),
        _plain(_measure_text(finding)),
        _code(finding.where),
        _advice(finding),
    ]
    return "| " + " | ".join(cells) + " |"


def _markdown_ratings(result: CheckResult) -> list[str]:
    header = "| Property | " + " | ".join(title for _, title in _COLUMNS) + " |"
    rows = ["### Ratings", "", header, "|---" * (len(_COLUMNS) + 1) + "|"]
    for prop, values in result.ratings.items():
        cells = [_rating_text(values.get(key)) for key, _ in _COLUMNS]
        rows.append(f"| {prop.replace('_', ' ').capitalize()} | " + " | ".join(cells) + " |")
    return rows


def render_sarif(findings: Sequence[Finding]) -> str:
    """SARIF 2.1.0 for code scanning (SPEC §15): one run per tool, rules with help text, CWE tags
    and `security-severity` for security findings, Open Axis fingerprints in
    `partialFingerprints`."""
    by_tool: dict[str, list[Finding]] = {"open-axis": []}
    for finding in ordered(findings):
        by_tool.setdefault(_tool_of(finding), []).append(finding)
    runs = [_sarif_run(tool, found) for tool, found in by_tool.items()]
    document = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": runs,
    }
    return _json(document)


def _tool_of(finding: Finding) -> str:
    """The engine that produced a finding: the second part of a findings-model rule ID."""
    if finding.rule == "security/secret":
        return "gitleaks"
    if finding.model in ("security", "reliability"):
        return finding.rule.split("/")[1]
    return "open-axis"


def _sarif_run(tool: str, findings: list[Finding]) -> dict[str, Any]:
    own = tool == "open-axis"
    used = sorted({finding.rule for finding in findings} | (set(RULES) if own else set()))
    driver: dict[str, Any] = {"name": tool, "rules": [_sarif_rule(rule, findings) for rule in used]}
    if own:
        driver["version"] = __version__
        driver["informationUri"] = "https://github.com/WouterStemgee/open-axis"
    return {
        "tool": {"driver": driver},
        "results": [_sarif_result(finding, used) for finding in findings],
    }


# The middle of each CVSS band, for code scanning's `security-severity`.
_SECURITY_SEVERITY = {"critical": "9.5", "high": "8.0", "medium": "5.5", "low": "2.0"}


def _sarif_rule(rule_id: str, findings: list[Finding]) -> dict[str, Any]:
    own = [finding for finding in findings if finding.rule == rule_id]
    entry: dict[str, Any] = {"id": rule_id, **_rule_descriptions(rule_id, own)}
    properties = _rule_properties(rule_id, own)
    if properties:
        entry["properties"] = properties
    return entry


def _rule_descriptions(rule_id: str, own: list[Finding]) -> dict[str, Any]:
    """Open Axis's own rules describe themselves; an imported rule borrows its findings' text."""
    rule = RULES.get(rule_id)
    if rule is not None:
        return {
            "name": rule.title.replace(" ", ""),
            "shortDescription": {"text": rule.title},
            "fullDescription": {"text": rule.definition},
            "help": {"text": rule.guidance},
        }
    return _tool_descriptions(own) if own else {}


def _tool_descriptions(own: list[Finding]) -> dict[str, Any]:
    entry: dict[str, Any] = {"shortDescription": {"text": own[0].message}}
    guidance = next((finding.tool_guidance for finding in own if finding.tool_guidance), None)
    if guidance:
        entry["help"] = {"text": guidance}
    return entry


def _rule_properties(rule_id: str, own: list[Finding]) -> dict[str, Any]:
    tags = _rule_tags(rule_id, own)
    properties: dict[str, Any] = {"tags": tags} if tags else {}
    severity = _security_severity(own) if rule_id.startswith("security/") else None
    if severity is not None:
        properties["security-severity"] = severity
    return properties


def _rule_tags(rule_id: str, own: list[Finding]) -> list[str]:
    cwes = sorted({cwe for finding in own for cwe in finding.cwe})
    return [*(["security"] if rule_id.startswith("security/") else []), *map(_cwe_tag, cwes)]


def _security_severity(own: list[Finding]) -> str | None:
    """The CVSS-like score code scanning sorts security alerts by, from the worst finding."""
    if not own:
        return None
    worst = max((finding.severity for finding in own), key=severity_rank)
    return _SECURITY_SEVERITY.get(worst)


def _cwe_tag(cwe: int) -> str:
    return f"external/cwe/cwe-{cwe}"


def _sarif_result(finding: Finding, rules: list[str]) -> dict[str, Any]:
    location = finding.location
    properties: dict[str, Any] = {
        "severity": finding.severity,
        "change": finding.change,
        "property": finding.prop,
    }
    if finding.cwe:
        properties["tags"] = [_cwe_tag(cwe) for cwe in finding.cwe]
    return {
        "ruleId": finding.rule,
        "ruleIndex": rules.index(finding.rule),
        "level": _SARIF_LEVEL[finding.severity],
        "message": {"text": f"{finding.message} {finding.guidance}".strip()},
        "locations": [
            {
                "physicalLocation": {
                    "artifactLocation": {
                        "uri": quote(location.path, safe="/", errors="surrogateescape")
                    },
                    "region": {"startLine": location.start_line, "endLine": location.end_line},
                }
            }
        ],
        "partialFingerprints": {"open-axis/v1": finding.fingerprint},
        "properties": properties,
    }


def render_junit(result: CheckResult) -> str:
    """One test case per model verdict (SPEC §15)."""
    cases = []
    for verdict in result.verdicts:
        name = quoteattr(verdict.model)
        if verdict.failed:
            message = quoteattr(one_line(f"{verdict.status}: {verdict.detail}"))
            failure = f"<failure message={message}/>"
            cases.append(f'  <testcase classname="open-axis" name={name}>{failure}</testcase>')
        else:
            cases.append(f'  <testcase classname="open-axis" name={name}/>')
    failures = sum(verdict.failed for verdict in result.verdicts)
    header = f'<testsuite name="open-axis" tests="{len(result.verdicts)}" failures="{failures}">'
    return (
        "\n".join(['<?xml version="1.0" encoding="UTF-8"?>', header, *cases, "</testsuite>"]) + "\n"
    )


def render_github(findings: Sequence[Finding]) -> str:
    """GitHub Actions workflow annotations."""
    lines = []
    for finding in ordered(findings):
        level = "error" if finding.severity in ("high", "critical") else "warning"
        location = finding.location
        message = _escape_data(f"{finding.message} {finding.guidance}")
        properties = ",".join(
            f"{key}={_escape_property(value)}"
            for key, value in (
                ("file", location.path),
                ("line", str(location.start_line)),
                ("endLine", str(location.end_line)),
                ("title", f"open-axis {finding.rule}"),
            )
        )
        lines.append(f"::{level} {properties}::{message}")
    return "\n".join(lines) + ("\n" if lines else "")


def _escape_data(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _escape_property(text: str) -> str:
    return _escape_data(text).replace(":", "%3A").replace(",", "%2C")
