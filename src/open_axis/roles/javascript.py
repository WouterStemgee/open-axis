"""The roles of a JavaScript or TypeScript module's exports, read from its source text
(SPEC §9.2.9).

Each top-level declaration the module exports gets one role, by what its own text does:

- `types`: a type alias, an interface or an enum, or constant data (a literal without functions
  in it, or a value named in upper case);
- `component`: it holds JSX or calls `createElement`, is a class component, wraps a component
  of the module (`memo(Foo)`), or is a hook that uses a component of the module: a hook that
  returns a screen is a view, whatever its name;
- `hook`: it is named `use…`;
- `style`: it uses a name imported from a stylesheet or a CSS-in-JS library;
- `component`: in a JSX file, it is named in PascalCase and is not a context;
- `hook`: it calls a `use…` function, or uses a name imported from React or a React library (a
  context, a higher-order component);
- `adapter`: it calls `fetch` or a browser connection, or uses a name imported from an I/O module;
- `logic`: anything else, pure logic.

What a declaration uses includes what the module's own declarations it uses do.
A module without exports of its own is read as one export of its whole text.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import astuple, dataclass, replace
from functools import cache
from pathlib import Path, PurePosixPath

from tree_sitter import Node

from open_axis import __version__, dependencies
from open_axis.core.cache import cached, source_fingerprint
from open_axis.dependencies import SourceModule, javascript, read_syntax
from open_axis.dependencies.syntax import Import, grammar_versions, line, parser, text

TYPES, COMPONENT, STYLE, HOOK, ADAPTER, LOGIC = (
    "types",
    "component",
    "style",
    "hook",
    "adapter",
    "logic",
)
HOOK_NAME = re.compile(r"^use[A-Z0-9]")
CONSTANT_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")
PASCAL_CASE = re.compile(r"^[A-Z][A-Za-z0-9]*[a-z][A-Za-z0-9]*$")
STYLESHEET = re.compile(r"\.(css|scss|sass|less|styl)$", re.IGNORECASE)
CSS_IN_JS = re.compile(
    r"^(styled-components|@emotion/.+|@vanilla-extract/css|@stitches/.+|goober|@linaria/.+)$"
)
REACT = re.compile(
    r"^(react|react-dom|preact)(/.*)?$|^react-|/react(-[a-z]+)?$|^(next|swr|zustand|jotai|recoil)(/.*)?$"
)
_GLOBAL_IO = frozenset({"fetch", "XMLHttpRequest", "WebSocket", "EventSource"})
_JSX = frozenset({"jsx_element", "jsx_self_closing_element", "jsx_fragment"})
_TYPE_DECLARATIONS = frozenset(
    {"type_alias_declaration", "interface_declaration", "enum_declaration"}
)
_DECLARATIONS = _TYPE_DECLARATIONS | {
    "function_declaration",
    "generator_function_declaration",
    "class_declaration",
    "abstract_class_declaration",
}
_TYPE_CONTEXTS = frozenset(
    {"type_annotation", "type_arguments", "nested_type_identifier", "type_query"}
)
_FUNCTIONS = frozenset(
    {
        "function_declaration",
        "generator_function_declaration",
        "arrow_function",
        "function_expression",
    }
)
_LITERALS = frozenset(
    {"object", "array", "string", "template_string", "number", "true", "false", "null", "regex"}
)
_COMPUTED = _FUNCTIONS | {"method_definition"}
_COMPONENT_BASES = re.compile(r"(^|[\s.])(Pure)?Component$")


@dataclass(frozen=True)
class Export:
    """One export of a module: its name (`default` or empty for the whole module), the line it
    is declared on, its role, and the module's other exports it uses, at any depth."""

    name: str
    line: int
    role: str
    uses: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Imports:
    """The names a module imports, by what they are."""

    react: frozenset[str]
    style: frozenset[str]
    io: frozenset[str]


def exports(module: SourceModule, io_modules: tuple[re.Pattern[str], ...]) -> list[Export]:
    """The exports of a module with their roles, in order of their lines. They depend on nothing
    but the text, the file type and the I/O modules, so they are cached by those."""
    parts = (
        _extractor(),
        PurePosixPath(module.path).suffix.lower(),
        *(pattern.pattern for pattern in io_modules),
        module.text,
    )
    found = cached("roles", parts, lambda: [astuple(item) for item in _read(module, io_modules)])
    return [Export(name, number, role, tuple(uses)) for name, number, role, uses in found]


@cache
def _extractor() -> str:
    """What reads the roles: this subpackage's code, the import reader's and the grammars."""
    code = (Path(__file__).parent, Path(dependencies.__file__).parent)
    return "/".join([__version__, *map(source_fingerprint, code), grammar_versions()])


def _read(module: SourceModule, io_modules: tuple[re.Pattern[str], ...]) -> list[Export]:
    path = module.path
    root = parser(javascript.grammar_for(path)).parse(module.text.encode("utf-8")).root_node
    imports = _imports(read_syntax(module).imports, io_modules)
    reader = _Reader(imports, _top_level(root), path.lower().endswith((".tsx", ".jsx")))
    found = sorted(reader.exported(root), key=lambda item: (item.line, item.name))
    names = {item.name for item in found}
    found = [replace(item, uses=tuple(sorted(names & set(item.uses)))) for item in found]
    if found or _forwards_only(root):
        return found
    return [Export("", 1, reader.role("", root))]


def _forwards_only(root: Node) -> bool:
    """A barrel: a module whose exports all come from other modules."""
    statements = [node for node in root.children if node.type == "export_statement"]
    return bool(statements) and all(
        node.child_by_field_name("source") is not None for node in statements
    )


def _imports(imports: Iterable[Import], io_modules: tuple[re.Pattern[str], ...]) -> _Imports:
    pairs = [(item.local, item.source) for item in imports if item.kind == "import"]
    return _Imports(
        react=_matching(pairs, (REACT,)),
        style=_matching(pairs, (STYLESHEET, CSS_IN_JS)),
        io=_matching(pairs, io_modules),
    )


def _matching(
    pairs: list[tuple[str, str]], patterns: tuple[re.Pattern[str], ...]
) -> frozenset[str]:
    """The names imported from a module that one of the patterns matches."""
    return frozenset(
        name for name, specifier in pairs if any(pattern.search(specifier) for pattern in patterns)
    )


def _top_level(root: Node) -> dict[str, Node]:
    """The module's top-level declarations by name, exported or not."""
    named: dict[str, Node] = {}
    for node in root.children:
        declaration = node.child_by_field_name("declaration") or node
        for name, value in _declared(declaration):
            named.setdefault(name, value)
    return named


def _declared(node: Node) -> Iterator[tuple[str, Node]]:
    """The names a declaration binds, each with the node that gives its value."""
    if node.type in _DECLARATIONS:
        yield from _named(node, node)
    elif node.type in ("lexical_declaration", "variable_declaration"):
        for declarator in node.children:
            if declarator.type == "variable_declarator":
                yield from _named(declarator, declarator.child_by_field_name("value") or declarator)


def _named(node: Node, value: Node) -> Iterator[tuple[str, Node]]:
    name = node.child_by_field_name("name")
    if name is not None:
        yield text(name), value


@dataclass
class _Reader:
    """Reads the roles of one module's exports."""

    imports: _Imports
    top_level: dict[str, Node]
    jsx_file: bool

    def exported(self, root: Node) -> Iterator[Export]:
        for statement in root.children:
            if (
                statement.type == "export_statement"
                and statement.child_by_field_name("source") is None
            ):
                yield from self._statement(statement)

    def _statement(self, statement: Node) -> Iterator[Export]:
        """`export <declaration>`, `export default <value>` or `export { ... }`."""
        declaration = statement.child_by_field_name("declaration")
        value = statement.child_by_field_name("value")
        if declaration is not None:
            for name, node in _declared(declaration):
                yield self._export(name, line(node), node)
        elif value is not None:
            yield self._export("default", line(statement), value)
        for clause in statement.children:
            if clause.type == "export_clause":
                typed = _is_type_export(statement)
                yield from filter(None, (self._specifier(item, typed) for item in clause.children))

    def _specifier(self, specifier: Node, typed: bool) -> Export | None:
        """A name an export clause exports: a declaration of the module, or a type."""
        if specifier.type != "export_specifier":
            return None
        name = text(specifier.child_by_field_name("name"))
        node = self.top_level.get(name)
        if typed or (node is None and _is_type_export(specifier)):
            return Export(name, line(specifier), TYPES)
        return None if node is None else self._export(name, line(specifier), node)

    def _export(self, name: str, number: int, node: Node) -> Export:
        """An export with everything its declaration uses, narrowed to exports by the caller."""
        return Export(name, number, self.role(name, node), tuple(self._uses(name, node) - {name}))

    def role(self, name: str, node: Node | None) -> str:
        """The role of one exported declaration."""
        if node is None:
            return LOGIC
        if node.type in _TYPE_DECLARATIONS:
            return TYPES
        if node.type == "identifier" and text(node) in self.top_level:
            return self.role(text(node), self.top_level[text(node)])
        return self._by_body(name, node)

    def _by_body(self, name: str, node: Node) -> str:
        """The first role whose condition holds, in the order of the module docstring."""
        used = self._uses(name, node)
        checks: tuple[tuple[str, Callable[[], bool]], ...] = (
            (TYPES, lambda: _is_literal(node) or _is_constant(name, node)),
            (COMPONENT, lambda: _renders(node, used) or self._wraps_component(node)),
            (COMPONENT, lambda: bool(HOOK_NAME.match(name)) and self._uses_component(used)),
            (HOOK, lambda: bool(HOOK_NAME.match(name))),
            (STYLE, lambda: bool(used & self.imports.style)),
            (COMPONENT, lambda: self._named_component(name, node)),
            (HOOK, lambda: bool(used & self.imports.react) or any(map(HOOK_NAME.match, used))),
            (ADAPTER, lambda: bool(used & (self.imports.io | _GLOBAL_IO))),
        )
        return next((role for role, holds in checks if holds()), LOGIC)

    def _uses_component(self, used: set[str]) -> bool:
        """Whether one of the module's own declarations that a hook uses renders."""
        return any(
            _renders(self.top_level[name], set()) for name in sorted(used & self.top_level.keys())
        )

    def _named_component(self, name: str, node: Node) -> bool:
        """In a JSX file, a declaration named in PascalCase that is not a context."""
        return self.jsx_file and bool(PASCAL_CASE.match(name)) and not _is_context(node)

    def _uses(self, name: str, node: Node) -> set[str]:
        """The identifiers a declaration uses, with those of the module's own declarations it
        uses, at any depth."""
        used: set[str] = set()
        pending = [(name, node)]
        seen = {name}
        while pending:
            _, current = pending.pop()
            found = _identifiers(current)
            used |= found
            local = sorted(found & self.top_level.keys() - seen)
            seen.update(local)
            pending.extend((other, self.top_level[other]) for other in local)
        return used

    def _wraps_component(self, node: Node) -> bool:
        """`memo(Foo)`, `forwardRef(Foo)`: a call whose argument is a component of the module."""
        arguments = (
            node.child_by_field_name("arguments") if node.type == "call_expression" else None
        )
        return arguments is not None and any(
            child.type == "identifier"
            and text(child) in self.top_level
            and _renders(self.top_level[text(child)], _identifiers(self.top_level[text(child)]))
            for child in arguments.children
        )


def _is_type_export(node: Node) -> bool:
    return any(child.type == "type" for child in node.children)


def _is_literal(node: Node) -> bool:
    """Constant data: a literal without functions in it, also behind `as const` or `satisfies`."""
    while node.type in ("as_expression", "satisfies_expression", "parenthesized_expression"):
        node = node.named_children[0]
    return node.type in _LITERALS and not _has_any(node, _COMPUTED)


def _is_context(node: Node) -> bool:
    """`createContext(...)` or `React.createContext(...)`."""
    callee = node.child_by_field_name("function") if node.type == "call_expression" else None
    return callee is not None and text(callee).split(".")[-1] == "createContext"


def _is_constant(name: str, node: Node) -> bool:
    """A value named in upper case (`MAX_BYTES`) that is not a function."""
    return bool(CONSTANT_NAME.match(name)) and node.type not in _FUNCTIONS


def _renders(node: Node, used: set[str]) -> bool:
    """Whether a declaration renders: JSX, `createElement`, or a class component."""
    return "createElement" in used or _has_jsx(node) or _is_class_component(node)


def _has_jsx(node: Node) -> bool:
    return _has_any(node, _JSX)


def _has_any(node: Node, types: frozenset[str]) -> bool:
    """Whether a node or one below it is of one of these types."""
    stack = [node]
    while stack:
        current = stack.pop()
        if current.type in types:
            return True
        stack.extend(current.children)
    return False


def _is_class_component(node: Node) -> bool:
    if node.type not in ("class_declaration", "abstract_class_declaration", "class"):
        return False
    heritage = next((child for child in node.children if child.type == "class_heritage"), None)
    return heritage is not None and bool(
        _COMPONENT_BASES.search(text(heritage).split("<")[0].strip())
    )


def _identifiers(node: Node) -> set[str]:
    """The value identifiers a declaration uses, outside type annotations."""
    found: set[str] = set()
    stack = [node]
    while stack:
        current = stack.pop()
        if current.type in _TYPE_CONTEXTS:
            continue
        if current.type == "identifier":
            found.add(text(current))
        stack.extend(current.children)
    return found
