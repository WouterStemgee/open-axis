"""Intended architecture: rules, layers and cycles between components (SPEC §9.2.7, §10.2).

Rules come from `architecture.rules` and `architecture.layers`. A rule's `from` and `to` regular
expressions are matched against repository-relative module paths, its `from_role` and `to_role`
against file roles (SPEC §9.2.9), and its `to_package` against the names of the external packages
a module imports. The findings on what they forbid are in [standing](standing.py) and, for a change,
in [drift](drift.py).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from open_axis.core.config import ConfigError
from open_axis.core.findings import fingerprint, quoted
from open_axis.dependencies.graph import CODE_CALL, PACKAGE, DependencyGraph, Edge

UNDESIRABLE = "architecture/undesirable-dependency"
CYCLIC = "architecture/cyclic-dependency"

RoleOf = Callable[[str], str | None]


def no_role(_path: str) -> str | None:
    """The role lookup of rules not bound to a snapshot: no file has a role."""
    return None


@dataclass(frozen=True)
class End:
    """One end of a rule: a module path pattern, a file role, or both, which must all hold."""

    path: re.Pattern[str] | None = None
    role: str | None = None

    def matches(self, module: str, role_of: RoleOf) -> bool:
        if self.path is not None and not self.path.search(module):
            return False
        return self.role is None or role_of(module) == self.role

    @property
    def identity(self) -> list[str | None]:
        return [self.path.pattern if self.path else None, self.role]


@dataclass(frozen=True)
class Rule:
    """A forbidden dependency: modules matching `source` must not depend on modules matching
    `target` (also the other way round when `bidirectional`), or, with `package`, must not import
    an external package whose name it matches. `label` names the rule and `reason` is the team's
    own explanation. `role_of` gives the file roles that the ends' roles are matched against (see
    `bind`)."""

    source: End
    target: End | None = None
    package: re.Pattern[str] | None = None
    kind: str = CODE_CALL
    bidirectional: bool = False
    label: str = ""
    reason: str | None = None
    role_of: RoleOf = field(default=no_role, compare=False, repr=False)

    @property
    def identity(self) -> str:
        """What the rule forbids, in a canonical form: the same wherever the rule stands in the
        list and whatever its reason says (SPEC §10.3)."""
        package = self.package.pattern if self.package else None
        target = self.target.identity if self.target else [None, None]
        return json.dumps([*self.source.identity, *target, package, self.bidirectional])

    @property
    def described(self) -> str:
        """The rule for people: which one it is, and its reason as quoted text (SPEC §16.5)."""
        return self.label if self.reason is None else f"{self.label}: {quoted(self.reason)}"

    def forbids(self, edge: Edge) -> bool:
        if edge.kind == PACKAGE:
            return self._forbids_package(edge)
        if edge.kind != self.kind:
            return False
        return self._matches(edge.source, edge.target) or (
            self.bidirectional and self._matches(edge.target, edge.source)
        )

    def _forbids_package(self, edge: Edge) -> bool:
        if self.package is None or not self.package.search(edge.target):
            return False
        return self.source.matches(edge.source, self.role_of)

    def _matches(self, source: str, target: str) -> bool:
        return (
            self.target is not None
            and self.source.matches(source, self.role_of)
            and self.target.matches(target, self.role_of)
        )


def bind(rules: Iterable[Rule], role_of: RoleOf) -> list[Rule]:
    """The rules with the file roles of one version of the repository."""
    return [replace(rule, role_of=role_of) for rule in rules]


def rules_from(entries: Iterable[Mapping[str, Any]], layers: Iterable[str]) -> list[Rule]:
    """Rules from configuration; layers become rules against depending on a higher layer.
    Role names are checked when the configuration is loaded (SPEC §14)."""
    rules = [_Entry(index, entry).rule() for index, entry in enumerate(entries)]
    patterns = [_compile(layer, f"architecture.layers[{n}]") for n, layer in enumerate(layers)]
    for lower_index, lower in enumerate(patterns):
        for upper_index, upper in enumerate(patterns[:lower_index]):
            label = f"layer {lower_index + 1} may not depend on layer {upper_index + 1}"
            rules.append(Rule(End(lower), End(upper), label=label))
    return rules


@dataclass(frozen=True)
class _Entry:
    """One entry of `architecture.rules`, at its index (from 0)."""

    index: int
    values: Mapping[str, Any]  # Any: values read from TOML

    @property
    def where(self) -> str:
        return f"architecture.rules[{self.index}]"

    def rule(self) -> Rule:
        source, target, package = self.end("from"), self.end("to"), self.pattern("to_package")
        if source is None or (target is None) == (package is None):
            raise ConfigError(
                f"{self.where}: needs `from` or `from_role`, and either `to` or `to_role` or "
                "`to_package`"
            )
        bidirectional = self.bidirectional(package is not None)
        label = f"architecture rule {self.index + 1}"
        return Rule(source, target, package, self.kind(), bidirectional, label, self.reason())

    def reason(self) -> str | None:
        """The reason on one line; none when it is empty."""
        value = self.values.get("reason")
        if value is not None and not isinstance(value, str):
            raise ConfigError(f"{self.where}.reason: expected a text")
        return " ".join((value or "").split()) or None

    def end(self, side: str) -> End | None:
        """The end a path key (`from`, `to`) and its role key describe, if either is set."""
        path, role = self.pattern(side), self.values.get(f"{side}_role")
        if role is not None and not isinstance(role, str):
            raise ConfigError(f"{self.where}.{side}_role: expected a role name")
        return None if path is None and role is None else End(path, role)

    def pattern(self, key: str) -> re.Pattern[str] | None:
        value = self.values.get(key)
        if value is None:
            return None
        if not isinstance(value, str):
            raise ConfigError(f"{self.where}.{key}: expected a regular expression")
        return _compile(value, f"{self.where}.{key}")

    def kind(self) -> str:
        kind = self.values.get("type", CODE_CALL)
        if kind != CODE_CALL:
            raise ConfigError(
                f"{self.where}: dependency type {kind!r} is not measured yet; rules apply to "
                f"{CODE_CALL}"
            )
        return CODE_CALL

    def bidirectional(self, on_package: bool) -> bool:
        value = self.values.get("bidirectional", False)
        if not isinstance(value, bool) or (value and on_package):
            raise ConfigError(
                f"{self.where}: bidirectional must be true or false (false with to_package)"
            )
        return value


def _compile(pattern: str, where: str) -> re.Pattern[str]:
    try:
        return re.compile(pattern)
    except re.error as error:
        raise ConfigError(f"{where}: invalid regular expression {pattern!r}: {error}") from error


def violations(graph: DependencyGraph, rules: list[Rule]) -> list[tuple[Edge, Rule]]:
    """Every module dependency and package import that a rule forbids, with the first rule that
    forbids it."""
    edges = sorted(graph.edges.values(), key=lambda edge: (edge.source, edge.target))
    if any(rule.package is not None for rule in rules):
        edges += graph.package_edges()
    found = [(edge, first_forbidding(rules, edge)) for edge in edges]
    return [(edge, rule) for edge, rule in found if rule is not None]


def first_forbidding(rules: list[Rule], edge: Edge) -> Rule | None:
    """The rule that an undesirable dependency is reported under."""
    return next((rule for rule in rules if rule.forbids(edge)), None)


def dependency_fingerprint(rule_id: str, pair: tuple[str, str], rule: Rule | None) -> str:
    """The fingerprint of a finding on the dependencies between two components: an undesirable
    one also names the configured rule, so two rules give two findings (SPEC §10.3)."""
    return fingerprint(rule_id, *pair, *([] if rule is None else [rule.identity]))


UNCHECKED = (
    "dependency direction: not checked against rules (no architecture.rules or "
    "architecture.layers); only cycles and dependencies on less stable components are found; "
    "`open-axis architecture propose-layers` proposes layers"
)
