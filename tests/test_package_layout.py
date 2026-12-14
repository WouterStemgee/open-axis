"""Open Axis's own layout (SPEC §5): its subpackages never import each other in a cycle.

The imports are read from the source text, at any depth (also inside functions and
`TYPE_CHECKING` blocks), so a lazy import cannot hide a cycle.
"""

from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent / "src" / "open_axis"
SUBPACKAGES = frozenset(path.parent.name for path in PACKAGE.glob("*/__init__.py"))


def _imported(node: ast.AST) -> list[str]:
    """The dotted names below `open-axis` that an import statement reaches."""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if not isinstance(node, ast.ImportFrom) or node.level or node.module is None:
        return []
    if node.module == "open-axis":
        return [f"open-axis.{alias.name}" for alias in node.names]
    return [node.module]


def _subpackages_used(path: Path) -> set[str]:
    names = (
        name
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        for name in _imported(node)
    )
    parts = (name.split(".") for name in names)
    return {part[1] for part in parts if part[0] == "open-axis" and part[1:2]} & SUBPACKAGES


def _graph() -> dict[str, set[str]]:
    graph: dict[str, set[str]] = {name: set() for name in SUBPACKAGES}
    for name in SUBPACKAGES:
        for path in (PACKAGE / name).rglob("*.py"):
            graph[name] |= _subpackages_used(path) - {name}
    return graph


def _cycle(graph: dict[str, set[str]]) -> list[str]:
    """One cycle in the graph as the list of its packages, or an empty list."""
    done: set[str] = set()

    def visit(name: str, path: list[str]) -> list[str]:
        if name in path:
            return [*path[path.index(name) :], name]
        if name in done:
            return []
        for used in sorted(graph[name]):
            found = visit(used, [*path, name])
            if found:
                return found
        done.add(name)
        return []

    return next((found for name in sorted(graph) if (found := visit(name, []))), [])


def test_the_package_has_subpackages_to_check() -> None:
    assert {"core", "cli", "maintainability", "architecture"} <= SUBPACKAGES


def test_subpackages_import_each_other_without_cycles() -> None:
    cycle = _cycle(_graph())
    assert not cycle, "import cycle between subpackages: " + " -> ".join(cycle)


def test_cycles_are_found() -> None:
    graph = {"a": {"b"}, "b": {"c"}, "c": {"a"}, "d": {"a"}}
    assert _cycle(graph) == ["a", "b", "c", "a"]
    assert _cycle({"a": {"b"}, "b": set()}) == []
