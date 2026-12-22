"""MCP tools for open-source health (SPEC §9.5, §12.6)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from open_axis.agents.mcp import Tool, ToolError
from open_axis.assessment.system import working_snapshot
from open_axis.core.config import load_config
from open_axis.core.findings import quoted
from open_axis.core.model import load_model
from open_axis.open_source import open_source
from open_axis.open_source.osv import Advisory
from open_axis.open_source.risk.assess import Assessment, settings_of
from open_axis.open_source.risk.levels import DIMENSIONS, RISKS
from open_axis.open_source.risk.licenses import shown_license
from open_axis.open_source.risk.ratings import risk_counts

RISK_LIMIT = 100


def open_source_tools(repo: Path) -> list[Tool]:
    return [_risks_tool(repo), _vulnerabilities_tool(repo)]


SEVERITIES = ("none", "low", "medium", "high", "critical")


def _vulnerabilities_tool(repo: Path) -> Tool:
    def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        minimum = arguments.get("severity_min") or "medium"
        if minimum not in SEVERITIES:
            raise ToolError(f"severity_min must be one of {', '.join(SEVERITIES)}")
        limit = arguments.get("limit") or 25
        if not isinstance(limit, int) or not 1 <= limit <= RISK_LIMIT:
            raise ToolError(f"limit must be between 1 and {RISK_LIMIT}")
        result = _analyse(repo)
        floor = SEVERITIES.index(minimum)
        rows = [
            _vulnerability(item, advisory)
            for item in result.assessments
            if item.counted("vulnerability") is not None
            for advisory in item.advisories
            if SEVERITIES.index(advisory.severity) >= floor
        ]
        rows.sort(key=lambda row: (-(row["score"] or -1), row["purl"], row["id"]))
        return {
            "measured": result.vulnerabilities_measured,
            "total": len(rows),
            "truncated": len(rows) > limit,
            "vulnerabilities": rows[:limit],
            "notes": result.notes,
        }

    schema = {
        "type": "object",
        "properties": {
            "severity_min": {"type": "string", "enum": list(SEVERITIES), "default": "medium"},
            "limit": {"type": "integer", "minimum": 1, "maximum": RISK_LIMIT, "default": 25},
        },
        "additionalProperties": False,
    }
    description = (
        "Known vulnerabilities of the dependencies (from OSV), ranked by CVSS score, each with "
        "the affected version, the version that fixes it, and the next and latest releases. "
        "Needs network access or an offline OSV database; `measured` says whether it ran."
    )
    return Tool(
        "opensource_get_vulnerabilities",
        "Open-source vulnerabilities",
        description,
        schema,
        handler,
    )


def _vulnerability(item: Assessment, advisory: Advisory) -> dict[str, Any]:
    dependency = item.dependency
    history = item.releases
    return {
        "purl": dependency.purl,
        "manifest": dependency.manifest,
        "direct": dependency.direct,
        "id": advisory.id,
        "aliases": list(advisory.aliases),
        "severity": advisory.severity,
        "score": advisory.score,
        "vector": advisory.vector,
        "summary": quoted(advisory.summary),  # third-party text, quoted (SPEC §16.5)
        "affected_version": dependency.version,
        "fixed_in": advisory.fix_after(dependency.exact_version or ""),
        "next": _release(history.next if history else None),
        "latest": _release(history.latest if history else None),
        "url": advisory.url,
    }


def _release(entry: tuple[str, str] | None) -> dict[str, str] | None:
    return {"version": entry[0], "released": entry[1]} if entry else None


def _risks_tool(repo: Path) -> Tool:
    def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        dimension = arguments.get("risk_dimension")
        if dimension is not None and dimension not in DIMENSIONS:
            raise ToolError(f"risk_dimension must be one of {', '.join(DIMENSIONS)}")
        minimum = arguments.get("risk_min") or "medium"
        if minimum not in RISKS:
            raise ToolError(f"risk_min must be one of {', '.join(RISKS)}")
        limit = arguments.get("limit") or 25
        if not isinstance(limit, int) or not 1 <= limit <= RISK_LIMIT:
            raise ToolError(f"limit must be between 1 and {RISK_LIMIT}")
        result = _analyse(repo)
        dimensions = (dimension,) if dimension else DIMENSIONS
        floor = RISKS.index(minimum)
        matching = [
            item
            for item in result.assessments
            if any(_rank(item.counted(name)) >= floor for name in dimensions)
        ]
        matching.sort(key=lambda item: (-_worst(item, dimensions), item.dependency.purl))
        return {
            **result.ratings.to_dict(),
            "risks": risk_counts(result.assessments),
            "total": len(matching),
            "truncated": len(matching) > limit,
            "dependencies": [_summary(item) for item in matching[:limit]],
            "notes": result.notes,
        }

    schema = {
        "type": "object",
        "properties": {
            "risk_dimension": {"type": "string", "enum": list(DIMENSIONS)},
            "risk_min": {"type": "string", "enum": list(RISKS), "default": "medium"},
            "limit": {"type": "integer", "minimum": 1, "maximum": RISK_LIMIT, "default": 25},
        },
        "additionalProperties": False,
    }
    description = (
        "Third-party dependencies with their open-source health risk per dimension "
        "(vulnerability, license, freshness, activity, stability, management), worst first. "
        "Dimensions without data are null: not measured, never none. Risks of the dimensions "
        "listed under `excluded` do not count."
    )
    return Tool("opensource_get_risks", "Open-source risks", description, schema, handler)


def _analyse(repo: Path) -> open_source.OpenSourceResult:
    config = load_config(repo)
    model = load_model(str(config.get("model", "name")), config.get("model", "thresholds") or None)
    snapshot = working_snapshot(repo, config, model)
    return open_source.analyse(snapshot, settings_of(config, repo))


def _rank(risk: str | None) -> int:
    return -1 if risk is None else RISKS.index(risk)


def _worst(item: Assessment, dimensions: tuple[str, ...]) -> int:
    return max(_rank(item.counted(name)) for name in dimensions)


def _summary(item: Assessment) -> dict[str, Any]:
    dependency = item.dependency
    return {
        "purl": dependency.purl,
        "manifest": dependency.manifest,
        "direct": dependency.direct,
        "managed": dependency.managed,
        "license": shown_license(item.license),
        "risks": dict(item.risks),
        "excluded": sorted(item.excluded),
    }
