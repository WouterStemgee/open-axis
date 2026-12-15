"""Security and reliability models: categories for findings by their CWE (SPEC §9.3.2, §9.4).

The mappings are data files built by `scripts/build_security_models.py` from views MITRE publishes
in the CWE catalog (reliability-top10 is Open Axis's own), or a team's own file (`team_model`). A
finding's categories are those of its CWEs; findings without a mapped CWE form one more category in
the rating.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from functools import cache
from importlib import resources
from typing import Any

from open_axis.core.findings import Finding, Measure
from open_axis.security.cwe_ancestry import Ancestry, research_parents
from open_axis.security.security import severity_from_score


@dataclass(frozen=True)
class CategoryModel:
    """A model's categories and the categories of each CWE it lists. A team model's unlisted CWEs
    inherit along the Research Concepts view; the shipped files list their inherited CWEs."""

    name: str
    source: str
    categories: Mapping[str, str]
    cwe: Mapping[str, tuple[str, ...]]
    inherits: bool = False

    def categories_of(self, cwe: int) -> tuple[str, ...]:
        listed = self.cwe.get(str(cwe))
        if listed is None and self.inherits:
            return self._inherited(str(cwe))
        return listed or ()

    def _inherited(self, cwe: str) -> tuple[str, ...]:
        found = Ancestry(self.cwe, [research_parents()]).inherited(cwe)
        return tuple(identifier for identifier in self.categories if identifier in found)


@cache
def shipped(name: str) -> CategoryModel:
    """A model that ships with Open Axis, by name."""
    resource = resources.files("open_axis").joinpath("data", "security_models", f"{name}.json")
    data: dict[str, Any] = json.loads(resource.read_text(encoding="utf-8"))
    mapping = {cwe: tuple(found) for cwe, found in data["cwe"].items()}
    return CategoryModel(name, data["source"], data["categories"], mapping)


def categorize(findings: Iterable[Finding], model: CategoryModel) -> list[Finding]:
    """Give findings the categories their CWEs have in a model."""
    return [
        replace(
            finding,
            categories=tuple(
                sorted({category for cwe in finding.cwe for category in model.categories_of(cwe)})
            ),
        )
        for finding in findings
    ]


# The attack vector of each deployment type (SPEC §9.3.3, `project.deployment`).
ATTACK_VECTOR = {"public-facing": "N", "connected": "A", "internal": "L", "physical": "P"}
BENCHMARK = "cwe-benchmark-2026"  # the benchmark of the open-axis-2026 model
FIXED_SEVERITY_RULES = ("security/secret",)  # SPEC §10.2: secrets are always critical


@cache
def _benchmark(name: str) -> dict[str, dict[str, float]]:
    resource = resources.files("open_axis").joinpath("data", "benchmark", f"{name}.json")
    scores: dict[str, dict[str, float]] = json.loads(resource.read_text(encoding="utf-8"))["scores"]
    return scores


def benchmark_score(cwes: Iterable[int], deployment: str, name: str = BENCHMARK) -> float | None:
    """The highest benchmark score of a finding's CWEs for the deployment's attack vector."""
    vector = ATTACK_VECTOR.get(deployment, "N")
    scores = _benchmark(name)
    found = [scores[str(cwe)][vector] for cwe in cwes if vector in scores.get(str(cwe), {})]
    return max(found) if found else None


def scored(findings: Iterable[Finding], deployment: str) -> list[Finding]:
    """Security findings with the severity of their CWE benchmark score, before triage; findings
    without a CWE in the catalog keep the tool's severity (SPEC §9.3.3)."""
    result = []
    for finding in findings:
        # Secrets keep their fixed severity; a tool's `information` result (an anti-pattern,
        # SPEC §9.3.3) is not promoted by its CWE's score.
        keep = finding.rule in FIXED_SEVERITY_RULES or finding.severity == "information"
        score = None if keep else benchmark_score(finding.cwe, deployment)
        if score is None:
            result.append(finding)
            continue
        result.append(
            replace(
                finding,
                severity=severity_from_score(score),
                measure=Measure("cwe_benchmark_cvss", score, 0),
            )
        )
    return result
