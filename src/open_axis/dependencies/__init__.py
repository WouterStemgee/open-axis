"""Dependency extraction: from source files to the dependency graph (SPEC §8, §9.2.1).

Languages with a resolver are Python, TypeScript, JavaScript, Java, Kotlin, C#, Go, Rust, PHP,
Ruby and Swift.
Production modules in other languages are listed as `partial`: they are measured for units and
duplication but not for the properties that need the graph.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from open_axis.core.config import ConfigError
from open_axis.dependencies import (
    csharp,
    golang,
    java,
    javascript,
    kotlin,
    php,
    python,
    ruby,
    rust,
    swift,
)
from open_axis.dependencies.graph import (
    CODE_CALL,
    DependencyGraph,
    Edge,
    Reference,
)
from open_axis.dependencies.syntax import ModuleSyntax, cached_syntax

RESOLVED_LANGUAGES = frozenset(
    {
        *python.LANGUAGES,
        *javascript.LANGUAGES,
        *java.LANGUAGES,
        *kotlin.LANGUAGES,
        *csharp.LANGUAGES,
        *golang.LANGUAGES,
        *rust.LANGUAGES,
        *php.LANGUAGES,
        *ruby.LANGUAGES,
        *swift.LANGUAGES,
    }
)


class DependencyConfigError(ConfigError):
    """A manual dependency correction in the configuration is malformed."""


@dataclass(frozen=True)
class SourceModule:
    """A production module: its path, language and text."""

    path: str
    language: str
    text: str


class _Resolver(Protocol):
    def references(self, path: str) -> Iterator[Reference]: ...

    def externals(self, path: str) -> set[str]: ...


def read_syntax(module: SourceModule) -> ModuleSyntax:
    """The dependency facts of one module, cached by content."""
    language = module.language
    if language in javascript.LANGUAGES:
        grammar = javascript.grammar_for(module.path)
        return cached_syntax(grammar, module.text, lambda text: javascript.parse(grammar, text))
    for dialect, reader in _READERS:
        if language in reader.LANGUAGES:
            return cached_syntax(dialect, module.text, reader.parse)
    raise ValueError(f"no dependency resolver for {language}")


# The cache dialect and the reader of each language with a single grammar.
_READERS = (
    ("python", python),
    ("java", java),
    ("kotlin", kotlin),
    ("csharp", csharp),
    ("rust", rust),
    ("go", golang),
    ("php", php),
    ("ruby", ruby),
    ("swift", swift),
)


def build_graph(
    modules: Iterable[SourceModule],
    config_files: Mapping[str, bytes],
    *,
    source_roots: tuple[str, ...] = (".",),
) -> DependencyGraph:
    """Build the dependency graph of the production modules from their imports and uses
    (SPEC §9.2.1). Calls between modules over HTTP are linked by `open_axis.interfaces`, and
    manual corrections applied last with `correct`."""
    graph = DependencyGraph()
    chosen = list(modules)
    groups = _read_groups(graph, chosen)
    for syntaxes, make in _resolvers(groups, config_files, source_roots):
        if syntaxes:
            _resolve_all(graph, syntaxes, make())
    return graph


Groups = dict[str, dict[str, ModuleSyntax]]
_GROUPS = ("python", "javascript", "jvm", "csharp", "go", "rust", "php", "ruby", "swift")


def _read_groups(graph: DependencyGraph, modules: list[SourceModule]) -> Groups:
    """Each resolved module's syntax, by resolver group; other modules are partial."""
    groups: Groups = {name: {} for name in _GROUPS}
    for module in modules:
        if module.language not in RESOLVED_LANGUAGES:
            graph.partial[module.path] = module.language
            continue
        graph.modules[module.path] = module.language
        groups[_group(module.language)][module.path] = read_syntax(module)
    return groups


def _resolvers(
    groups: Groups, config_files: Mapping[str, bytes], source_roots: tuple[str, ...]
) -> list[tuple[dict[str, ModuleSyntax], Callable[[], _Resolver]]]:
    """Each group with the resolver for it, made only when the group has modules."""
    return [
        (groups["python"], lambda: python.PythonResolver(groups["python"], source_roots)),
        (
            groups["javascript"],
            lambda: javascript.JavaScriptResolver(groups["javascript"], config_files),
        ),
        # Java and Kotlin share one index: each can refer to the other's types.
        (groups["jvm"], lambda: java.JavaResolver(groups["jvm"])),
        (groups["csharp"], lambda: csharp.CSharpResolver(groups["csharp"])),
        (groups["go"], lambda: golang.GoResolver(groups["go"], config_files)),
        (groups["rust"], lambda: rust.RustResolver(groups["rust"], config_files)),
        (groups["php"], lambda: php.PhpResolver(groups["php"])),
        (groups["ruby"], lambda: ruby.RubyResolver(groups["ruby"])),
        (groups["swift"], lambda: swift.SwiftResolver(groups["swift"], config_files)),
    ]


def _resolve_all(
    graph: DependencyGraph, syntaxes: dict[str, ModuleSyntax], resolver: _Resolver
) -> None:
    for path in sorted(syntaxes):
        for reference in resolver.references(path):
            graph.add(path, reference)
        graph.external[path] = resolver.externals(path)
        graph.external_lines[path] = import_lines(syntaxes[path], graph.external[path])


_PACKAGE_SEPARATORS = ("/", ".", "::", "\\")


def import_lines(syntax: ModuleSyntax, packages: Iterable[str]) -> dict[str, int]:
    """The first line of an import of each package, for the packages an import statement names
    (the package itself or a module below it)."""
    found = {package: _first_import(syntax, package) for package in packages}
    return {package: line for package, line in found.items() if line is not None}


def _first_import(syntax: ModuleSyntax, package: str) -> int | None:
    below = tuple(f"{package}{separator}" for separator in _PACKAGE_SEPARATORS)
    lines = (
        item.line
        for item in syntax.imports
        if item.source == package or item.source.startswith(below)
    )
    return min(lines, default=None)


def _group(language: str) -> str:
    if language in javascript.LANGUAGES:
        return "javascript"
    if language in (*java.LANGUAGES, *kotlin.LANGUAGES):
        return "jvm"
    return "python" if language in python.LANGUAGES else language


def correct(
    graph: DependencyGraph, add: Iterable[Mapping[str, Any]], remove: Iterable[Mapping[str, Any]]
) -> None:
    """Manual corrections from `architecture.add_dependencies` and `remove_dependencies`."""
    for entry in remove:
        source, target = _endpoints(entry, "remove_dependencies")
        for key in [key for key in graph.edges if key[:2] == (source, target)]:
            del graph.edges[key]
    for entry in add:
        source, target = _endpoints(entry, "add_dependencies")
        count = entry.get("count", 1)
        if not isinstance(count, int) or isinstance(count, bool) or count < 1:
            raise DependencyConfigError(
                "architecture.add_dependencies: count must be a positive integer"
            )
        kind = entry.get("type", CODE_CALL)
        if kind != CODE_CALL:
            raise DependencyConfigError(
                f"architecture.add_dependencies: unsupported type {kind!r}; use {CODE_CALL}"
            )
        for path in (source, target):
            if path not in graph.modules:
                raise DependencyConfigError(
                    f"architecture.add_dependencies: {path} is not a production module with "
                    "dependency support"
                )
        graph.edges[(source, target, kind)] = Edge(source, target, kind, manual_weight=count)


def _endpoints(entry: Mapping[str, Any], key: str) -> tuple[str, str]:
    source, target = entry.get("source"), entry.get("target")
    if not isinstance(source, str) or not isinstance(target, str):
        raise DependencyConfigError(
            f"architecture.{key}: every entry needs a source and a target path"
        )
    return source, target


__all__ = [
    "RESOLVED_LANGUAGES",
    "DependencyConfigError",
    "DependencyGraph",
    "Edge",
    "SourceModule",
    "build_graph",
    "correct",
]
