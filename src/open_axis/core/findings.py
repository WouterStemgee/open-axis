"""The findings schema, rules and fingerprints (SPEC §10)."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from open_axis import __version__
from open_axis.core.rating import Risk

SCHEMA_VERSION = 1
SEVERITIES = ("information", "low", "medium", "high", "critical")
# Open-source health findings have no triage status: decisions live in exclusions (SPEC §10.4).
UNTRIAGED_MODEL = "open-source"
SECRET_RULE = "security/secret"
_SEVERITY_OF_RISK = {Risk.MODERATE: "low", Risk.HIGH: "medium", Risk.VERY_HIGH: "high"}


@dataclass(frozen=True)
class Rule:
    """A rule's public identifier and documentation."""

    rule_id: str
    model: str
    title: str
    definition: str
    guidance: str


RULES: dict[str, Rule] = {
    rule.rule_id: rule
    for rule in (
        Rule(
            "maintainability/unit-size",
            "maintainability",
            "Unit size",
            "A unit (function, method, constructor) with more than 15 lines of code. In TSX "
            "and JSX, lines that hold only JSX markup do not count.",
            "Split the unit into smaller units that each do one thing, named after what they do.",
        ),
        Rule(
            "maintainability/unit-complexity",
            "maintainability",
            "Unit complexity",
            "A unit with a McCabe complexity above 5 (more than 4 branch points).",
            "Extract branches into well-named units, return early, or replace conditionals "
            "with a lookup or polymorphism.",
        ),
        Rule(
            "maintainability/unit-interfacing",
            "maintainability",
            "Unit interfacing",
            "A unit with more than 2 parameters (moderate risk) or more than 4 (high risk).",
            "Group parameters that belong together into an object, or split the unit so each "
            "part needs fewer inputs.",
        ),
        Rule(
            "maintainability/duplication",
            "maintainability",
            "Duplication",
            "A block of at least 6 lines of code that occurs more than once.",
            "Extract the shared code into one unit and call it from every place that "
            "duplicated it.",
        ),
        Rule(
            "maintainability/module-coupling",
            "maintainability",
            "Module coupling",
            "A module (source file) referenced from more than 10 statements in other modules.",
            "Split the module along the responsibilities its callers use, or put a narrower "
            "interface in front of it so callers depend on less.",
        ),
        Rule(
            "maintainability/component-independence",
            "maintainability",
            "Component independence",
            "A module that code in another top-level component depends on (an exposed module).",
            "Keep implementation details hidden: route other components through a small set of "
            "entry modules, or move the module to the component that uses it.",
        ),
        Rule(
            "maintainability/component-entanglement",
            "maintainability",
            "Component entanglement",
            "A dependency between top-level components that closes a cycle or skips a heavier "
            "path (a cyclic, indirect cyclic or transitive dependency).",
            "Break the cycle by moving the shared code to a component both can use, or invert "
            "the dependency through an interface owned by the depending component.",
        ),
        Rule(
            "architecture/undesirable-dependency",
            "architecture",
            "Undesirable dependency",
            "A dependency on a module, or an import of an external package, that an architecture "
            "rule or layer in open-axis.toml forbids.",
            "Route the call through the component the rule allows, or move the code to the side "
            "of the boundary where it belongs; for a package, put the code that needs it behind "
            "an interface in an outer layer. If the rule is out of date, change the rule.",
        ),
        Rule(
            "architecture/cyclic-dependency",
            "architecture",
            "Cyclic dependency",
            "A dependency between top-level components that is part of a cycle.",
            "Find the lightest dependency in the cycle and remove it: move the code it needs, or "
            "invert it through an interface owned by the depending component.",
        ),
        Rule(
            "architecture/unstable-dependency",
            "architecture",
            "Unstable dependency",
            "A dependency of a component on a sibling that is markedly less stable: its "
            "instability (efferent ÷ afferent plus efferent modules) is at least 0.4 higher "
            "(Stable Dependencies Principle).",
            "Move what the stable component needs down into it or into a component both use, or "
            "invert the dependency through an interface the stable component owns. If the order "
            "is intended, write it down as architecture.layers; `open-axis architecture "
            "propose-layers` proposes them.",
        ),
        Rule(
            "architecture/bypassed-gateway",
            "architecture",
            "Bypassed gateway",
            "A change's dependency on a module of a component that other components otherwise "
            "use through a few entry modules.",
            "Call the component through its entry modules; if the entry modules lack what you "
            "need, extend them rather than reaching past them.",
        ),
        Rule(
            "architecture/new-dependency",
            "architecture",
            "New dependency",
            "A change's dependency between two components that had no dependency in that "
            "direction.",
            "Make sure the new dependency is intended; if it is, say so in the change "
            "description, otherwise move the code so the components stay independent.",
        ),
        Rule(
            "architecture/code-breakdown",
            "architecture",
            "Code breakdown",
            "A directory with more than 10 source files directly in it (its loose files), "
            "translation catalogues left out; in a change check, one that the change added to.",
            "Group the directory's files into subdirectories by purpose. "
            "`open-axis architecture split <directory>` proposes a grouping, and "
            "`--check GROUPING` shows whether the groups would depend on each other in a cycle.",
        ),
        Rule(
            "architecture/mixed-roles",
            "architecture",
            "Mixed roles",
            "A directory with at least 6 code files whose files sit on two sides or more, each "
            "with at least 2 files: views (components, styles) next to model code (hooks, logic, "
            "I/O adapters).",
            "Move the files the finding names to the place it names, which follows how the "
            "repository already keeps such files. Tests, stories, types and catalogues stay where "
            "they are. If the directory is meant to be mixed, accept the finding with a reason.",
        ),
        Rule(
            "maintainability/mixed-role-file",
            "maintainability",
            "Mixed-role file",
            "A module that exports at least 3 declarations outside the family of its role (React "
            "code: components, hooks, styles; pure logic; or I/O) that its own exports do not use.",
            "Split the module along its families: pure logic into a module of its own, where it "
            "is tested without React, and I/O into an adapter module.",
        ),
        Rule(
            "maintainability/file-name-casing",
            "maintainability",
            "File name casing",
            "A file named in another casing than at least 3 other files of the same role in its "
            "directory, which are three quarters or more of those with a clear casing.",
            "Rename the file in the casing its siblings of the same role use, and update the "
            "imports of it.",
        ),
    )
}


# Repository text in output (SPEC §16.5). File names, unit names and free text of the analysed
# repository can hold line breaks, terminal codes and invisible characters. Reports and
# agent-facing output show them escaped, so such text can neither start a line of its own nor hide
# something from the person who reads it.

# Control characters other than tab and line feed, line and paragraph separators, characters that
# reorder or hide text, and lone surrogates (bytes of a file name that are not UTF-8).
_UNSEEN = (
    "\\x00-\\x08\\x0b-\\x1f\\x7f-\\x9f\\u061c\\u200b\\u200e\\u200f\\u2028-\\u202e"
    "\\u2060-\\u206f\\ufeff\\ud800-\\udfff\\U000e0000-\\U000e007f"
)
_HIDDEN = re.compile(f"[{_UNSEEN}]")
_HIDDEN_OR_BREAK = re.compile(f"[\\t\\n{_UNSEEN}]")
_NAMED = {"\n": "\\n", "\r": "\\r", "\t": "\\t"}
_FOUR_DIGITS = 0xFFFF


def counted(number: int, noun: str) -> str:
    """`1 finding`, `2 findings`, `no findings`."""
    return f"{number or 'no'} {noun}{'' if number == 1 else 's'}"


def visible(text: str) -> str:
    """Text whose hidden characters are escaped; it keeps its lines and tabs."""
    return _HIDDEN.sub(_escaped, text.replace("\r\n", "\n"))


def one_line(text: str) -> str:
    """Text on a single line: line breaks, tabs and hidden characters are escaped."""
    return _HIDDEN_OR_BREAK.sub(_escaped, text)


def folded(text: str) -> str:
    """Prose on a single line: its line breaks and runs of spaces become one space."""
    return one_line(" ".join(text.split()))


def _escaped(match: re.Match[str]) -> str:
    character = match.group()
    code = ord(character)
    return _NAMED.get(character) or (f"\\u{code:04x}" if code <= _FOUR_DIGITS else f"\\U{code:08x}")


UNTRUSTED_LIMIT = 1000


def quoted(text: str | None) -> str | None:
    """Free text from the repository, its hidden characters escaped, capped and marked as quoted
    data (SPEC §16.5)."""
    if text is None:
        return None
    text = visible(text)
    capped = text[:UNTRUSTED_LIMIT] + ("…" if len(text) > UNTRUSTED_LIMIT else "")
    return '"""' + capped.replace('"""', '\\"\\"\\"') + '"""'


def register(rule: Rule) -> None:
    """Add a rule's documentation (`open-axis explain`, guidance in reports)."""
    RULES.setdefault(rule.rule_id, rule)


def severity_for_risk(risk: Risk) -> str:
    """Maintainability severity from a risk category (SPEC §10.1)."""
    return _SEVERITY_OF_RISK.get(risk, "information")


def fingerprint(*parts: str) -> str:
    """A stable identifier from canonical parts (SPEC §10.3)."""
    digest = hashlib.sha256("\x1f".join(parts).encode("utf-8", "surrogateescape")).hexdigest()
    return f"sha256:{digest}"


_PREFIX = "sha256:"
_SHORT_ID = 10
_MIN_ID = 4


class FindingIdError(ValueError):
    """An ID that is too short, or that several findings share."""


def short_id(identifier: str) -> str:
    """A fingerprint as people read and type it: its first digits."""
    return identifier.removeprefix(_PREFIX)[:_SHORT_ID]


def resolve_id(text: str, identifiers: Iterable[str]) -> str | None:
    """The fingerprint an ID names: a whole fingerprint, or the first digits of exactly one,
    with or without `sha256:`; ``None`` when it names none (SPEC §10.3)."""
    known = set(identifiers)
    if text in known:
        return text
    digits = text.lower().removeprefix(_PREFIX)
    if len(digits) < _MIN_ID:
        raise FindingIdError(f"{text!r} is too short for an id: give at least {_MIN_ID} digits")
    found = [item for item in known if item.startswith(_PREFIX + digits)]
    if len(found) > 1:
        raise FindingIdError(f"id {text} names {len(found)} findings: give more digits")
    return next(iter(found), None)


@dataclass(frozen=True)
class Location:
    """Where a finding is."""

    path: str
    start_line: int
    end_line: int
    unit: str | None = None
    component: str | None = None


@dataclass(frozen=True)
class Measure:
    """The measured value behind a metric finding."""

    metric: str
    value: float
    threshold: float
    base_value: float | None = None


@dataclass(frozen=True)
class Finding:
    """One located problem reported by a rule."""

    fingerprint: str
    rule: str
    model: str
    prop: str | None
    severity: str
    location: Location
    message: str
    risk: str | None = None
    measure: Measure | None = None
    weight: float | None = None
    change: str | None = None
    status: str = "RAW"
    related: tuple[Location, ...] = field(default=())
    remark: str | None = None
    cwe: tuple[int, ...] = ()
    categories: tuple[str, ...] = ()
    tool: str = "open-axis"
    tool_guidance: str | None = None  # an external rule's help text, quoted when shown

    def __post_init__(self) -> None:
        # A message names files, units and packages of the repository: it stays one line.
        object.__setattr__(self, "message", one_line(self.message))

    @property
    def where(self) -> str:
        """`path:line` for people and agents, on one line whatever the file is called."""
        return f"{one_line(self.location.path)}:{self.location.start_line}"

    @property
    def guidance(self) -> str:
        rule = RULES.get(self.rule)
        if rule is not None:
            return rule.guidance
        return quoted(self.tool_guidance) or ""

    def to_dict(self) -> dict[str, Any]:
        """Serialise in the JSON schema of SPEC §10.1."""
        return {
            "schema_version": SCHEMA_VERSION,
            "fingerprint": self.fingerprint,
            "rule": self.rule,
            "model": self.model,
            "property": self.prop,
            "severity": self.severity,
            "risk": self.risk,
            "status": None if self.model == UNTRIAGED_MODEL else self.status,
            "location": _location_dict(self.location),
            "related_locations": [_location_dict(location) for location in self.related],
            "measure": _measure_dict(self.measure),
            "weight": self.weight,
            "message": self.message,
            "guidance": self.guidance,
            "change": self.change,
            "source": {
                "tool": self.tool,
                "version": __version__ if self.tool == "open-axis" else None,
            },
            "classification": {
                "cwe": [f"CWE-{number}" for number in self.cwe],
                "categories": list(self.categories),
                "references": [
                    reference for number in self.cwe for reference in _cwe_references(number)
                ],
            },
            "remark": quoted(self.remark),
        }


def _cwe_references(cwe: int) -> list[str]:
    """MITRE's definition of a CWE and its OpenCRE record (SPEC §9.3.2)."""
    return [
        f"https://cwe.mitre.org/data/definitions/{cwe}.html",
        f"https://www.opencre.org/rest/v1/standard/CWE?sectionID={cwe}",
    ]


def _location_dict(location: Location) -> dict[str, Any]:
    return {
        "path": location.path,
        "start_line": location.start_line,
        "end_line": location.end_line,
        "unit": location.unit,
        "component": location.component,
    }


def _measure_dict(measure: Measure | None) -> dict[str, Any] | None:
    if measure is None:
        return None
    return {
        "metric": measure.metric,
        "value": measure.value,
        "base_value": measure.base_value,
        "threshold": measure.threshold,
    }


def severity_rank(severity: str) -> int:
    """Order severities from least to most severe."""
    return SEVERITIES.index(severity)
