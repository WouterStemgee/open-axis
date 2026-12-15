"""Go: module-local imports, package selectors and references within a package (SPEC §9.2.1).

A Go package is a directory, and its files use each other's top-level declarations without imports.
Such references count between files when they call a function or name a type; plain identifiers
(variables and constants) are left out because a local variable can shadow them.
"""

from __future__ import annotations

import posixpath
import re
from collections import defaultdict
from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from tree_sitter import Node

from open_axis.dependencies.graph import Reference
from open_axis.dependencies.syntax import (
    Import,
    ModuleSyntax,
    Use,
    captures,
    line,
    parser,
    text,
    unquote,
)

LANGUAGES = ("go",)
_KNOWN_HOSTS = ("github.com/", "gitlab.com/", "bitbucket.org/")
_MODULE = re.compile(r"^\s*module\s+(\S+)", re.MULTILINE)
# `require x v1` and the lines of a `require ( ... )` block: a module path and a version.
_REQUIRE = re.compile(r"^\s*(?:require\s+)?([\w.\-~]+(?:/[\w.\-~]+)+)\s+v\d", re.MULTILINE)
PACKAGE_SELF = ""  # the `Use.members` marker for a reference within the package

_QUERY = """
(package_clause (package_identifier) @package)
(import_spec) @import
(selector_expression operand: (identifier) field: (field_identifier)) @selector
(qualified_type package: (package_identifier) name: (type_identifier)) @selector
(call_expression function: (identifier) @call)
(call_expression function: (index_expression operand: (identifier) @call))
(type_identifier) @type
(type_parameter_declaration name: (identifier) @local)
(parameter_declaration name: (identifier) @local)
(variadic_parameter_declaration name: (identifier) @local)
(short_var_declaration left: (expression_list (identifier) @local))
(range_clause left: (expression_list (identifier) @local))
(var_spec name: (identifier) @spec)
(const_spec name: (identifier) @spec)
(type_spec name: (type_identifier) @spec)
"""


def parse(source: str) -> ModuleSyntax:
    """Read the package, imports, top-level declarations and references of a Go file."""
    root = parser("go").parse(source.encode("utf-8")).root_node
    found = captures("go", _QUERY, root)
    definitions = _declarations(root)
    shadowed = _shadowed(found)
    return ModuleSyntax(
        package=text(found["package"][0]) if found.get("package") else "",
        imports=tuple(_import(node) for node in found.get("import", [])),
        definitions=definitions,
        uses=tuple(_uses(found, _Bound(shadowed, definitions))),
        shadowed=frozenset(shadowed),
    )


Captured = dict[str, list[Node]]


@dataclass(frozen=True)
class _Bound:
    """Names that refer to nothing in another package: bound inside a function, or declared at the
    top level of the file."""

    shadowed: set[str]
    definitions: dict[str, int]

    def free(self, operand: str) -> bool:
        return operand not in self.shadowed and operand not in self.definitions


def _shadowed(found: Captured) -> set[str]:
    """Names bound inside functions: they shadow package names and package-level declarations."""
    local = {text(node) for node in found.get("local", [])}
    return local | {text(node) for node in found.get("spec", []) if not _top_level(node)}


def _uses(found: Captured, bound: _Bound) -> list[Use]:
    """Selectors on other packages, then calls and types within the package, in that order."""
    return [
        *_selector_uses(found.get("selector", []), bound),
        *_package_uses(found.get("call", []), bound.shadowed),
        *_package_uses([node for node in found.get("type", []) if _bare(node)], bound.shadowed),
    ]


def _selector_uses(nodes: list[Node], bound: _Bound) -> list[Use]:
    return [
        Use(operand, (text(node.children[-1]),), line(node))
        for node in nodes
        if bound.free(operand := text(node.children[0]))
    ]


def _package_uses(nodes: list[Node], shadowed: set[str]) -> list[Use]:
    return [
        Use(name, (PACKAGE_SELF,), line(node))
        for node in nodes
        if (name := text(node)) not in shadowed
    ]


def _bare(node: Node) -> bool:
    """A type name on its own: not the name in a qualified type or a type declaration."""
    return node.parent is None or node.parent.type not in ("qualified_type", "type_spec")


def _top_level(spec: Node) -> bool:
    """Whether a `var`, `const` or `type` spec is declared at the top level of the file."""
    node = spec.parent
    while node is not None and node.type in (
        "var_declaration",
        "const_declaration",
        "type_declaration",
        "var_spec_list",
        "const_spec_list",
        "type_spec_list",
    ):
        node = node.parent
    return node is not None and node.type == "source_file"


def _import(node: Node) -> Import:
    path = unquote(text(node.child_by_field_name("path")))
    name = node.child_by_field_name("name")
    local = text(name) if name is not None else ""
    if local in ("_", "."):
        return Import("", path, None, line(node), kind="side-effect")
    return Import(local, path, None, line(node))


def _declarations(root: Node) -> dict[str, int]:
    declarations: dict[str, int] = {}
    for node in root.children:
        if node.type == "function_declaration":
            name = node.child_by_field_name("name")
            if name is not None:
                declarations.setdefault(text(name), line(node))
        elif node.type in ("type_declaration", "var_declaration", "const_declaration"):
            for spec in _specs(node):
                for name in spec.children_by_field_name("name"):
                    declarations.setdefault(text(name), line(spec))
    return declarations


def _specs(node: Node) -> Iterator[Node]:
    for child in node.children:
        if child.type in ("type_spec", "type_alias", "var_spec", "const_spec"):
            yield child
        elif child.type in ("var_spec_list", "const_spec_list", "type_spec_list"):
            yield from _specs(child)


class GoResolver:
    """Resolves Go import paths through the repository's `go.mod` files."""

    def __init__(
        self, modules: Mapping[str, ModuleSyntax], config_files: Mapping[str, bytes]
    ) -> None:
        self.modules = modules
        self.roots: list[tuple[str, str]] = []  # (module path, directory), longest module first
        self.required: set[str] = set()  # modules the go.mod files require
        for path, data in config_files.items():
            if posixpath.basename(path) == "go.mod":
                content = data.decode("utf-8-sig", "replace")
                match = _MODULE.search(content)
                if match:
                    self.roots.append((match.group(1), posixpath.dirname(path)))
                self.required |= set(_REQUIRE.findall(content))
        self.roots.sort(key=lambda root: -len(root[0]))
        self.declared: dict[tuple[str, str], dict[str, set[str]]] = defaultdict(
            lambda: defaultdict(set)
        )
        self.by_directory: dict[str, list[tuple[str, dict[str, set[str]]]]] = defaultdict(list)
        for path, syntax in modules.items():
            for name in syntax.definitions:
                self.declared[(posixpath.dirname(path), syntax.package)][name].add(path)
        for (folder, package), names in self.declared.items():
            self.by_directory[folder].append((package, names))

    def directory(self, import_path: str) -> str | None:
        """The repository directory of an import path, when it belongs to one of its modules."""
        for module, root in self.roots:
            if import_path == module or import_path.startswith(module + "/"):
                rest = import_path[len(module) + 1 :]
                directory = posixpath.join(root, rest) if root and rest else (root or rest or ".")
                return None if self._in_nested_module(directory, root) else directory
        return None

    def _in_nested_module(self, directory: str, root: str) -> bool:
        """Whether a directory belongs to a module nested below `root` (with its own go.mod),
        which the outer module's import paths cannot reach."""
        for _, other in self.roots:
            inside_root = not root or other.startswith(root + "/")
            if (
                other != root
                and inside_root
                and (directory == other or directory.startswith(other + "/"))
            ):
                return True
        return False

    def _package(self, directory: str) -> tuple[str, dict[str, set[str]]] | None:
        packages = self.by_directory.get("" if directory == "." else directory, [])
        return packages[0] if len(packages) == 1 else None

    def references(self, path: str) -> Iterator[Reference]:
        syntax = self.modules[path]
        own = self.declared.get((posixpath.dirname(path), syntax.package), {})
        lookup = _Lookup(path, syntax, self._imported(syntax), own)
        for use in syntax.uses:
            found = lookup.resolve(use)
            if found is not None and len(found[0]) == 1:
                target = next(iter(found[0]))
                yield Reference(use.line, target, self.modules[target].definitions.get(found[1]))

    def _imported(self, syntax: ModuleSyntax) -> dict[str, dict[str, set[str]]]:
        """The repository's packages that a file imports, by the name it uses for each."""
        imported: dict[str, dict[str, set[str]]] = {}
        for item in syntax.imports:
            found = self._imported_package(item)
            if found is not None:
                package, names = found
                imported[item.local or package] = names
        return imported

    def _imported_package(self, item: Import) -> tuple[str, dict[str, set[str]]] | None:
        directory = self.directory(item.source) if item.kind == "import" else None
        return self._package(directory) if directory is not None else None

    def externals(self, path: str) -> set[str]:
        """Imported modules from outside the repository and the standard library."""
        packages = set()
        for item in self.modules[path].imports:
            first = item.source.split("/")[0]
            if "." not in first or self.directory(item.source) is not None:
                continue
            packages.add(self._module_of(item.source))
        return packages

    def _module_of(self, import_path: str) -> str:
        """The module an external import path belongs to: the longest module the go.mod files
        require, else the first three parts on well-known hosts, else the path itself."""
        required = [
            module
            for module in self.required
            if import_path == module or import_path.startswith(module + "/")
        ]
        if required:
            return max(required, key=len)
        if import_path.startswith(_KNOWN_HOSTS):
            return "/".join(import_path.split("/")[:3])
        return import_path


@dataclass(frozen=True)
class _Lookup:
    """Where the uses in one file lead: the files that declare each name, and the name."""

    path: str
    syntax: ModuleSyntax
    imported: Mapping[str, Mapping[str, set[str]]]
    own: Mapping[str, set[str]]

    def resolve(self, use: Use) -> tuple[set[str], str] | None:
        member = use.members[0] if use.members else None
        if member == PACKAGE_SELF:
            return self._in_package(use)
        if use.name in self.imported and member is not None:
            return self.imported[use.name].get(member, set()), member
        return None

    def _in_package(self, use: Use) -> tuple[set[str], str] | None:
        if use.name in self.syntax.definitions or use.name in self.syntax.shadowed:
            return None
        return self.own.get(use.name, set()) - {self.path}, use.name
