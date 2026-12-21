"""Swift: targets, imports and references to declarations of the same module (SPEC §9.2.1).

A Swift file imports no other files: every file of a module (a Swift package target, or the
folder of an app in an Xcode project, see `targets`) sees every top-level declaration of
the module, and `import X` brings in module `X`. So a name a file uses refers, in this order, to a
declaration of its own, to the one file of its module that declares it at the top level, or to
the one file of an imported module of the repository that does. A name declared in several files,
or also declared inside a type of the module (a member or a nested type, which code in an
extension of that type would mean), creates no edge.

Uses are type names, calls, global values, property wrappers (`@Clamped`) and extended types
(`extension Money`); `Module.Name` resolves in the imported module. Names bound in the file
(parameters, locals, closure parameters, generic parameters, nested declarations) shadow the
module's declarations of the same name.

Not resolved: members called on values, operators, compilation conditions in `#if` lines, and
members inherited from a superclass or protocol of the SDK.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field

from open_axis.dependencies.graph import Reference
from open_axis.dependencies.swift.names import KEYWORDS, SYSTEM_MODULES
from open_axis.dependencies.swift.targets import Target, targets
from open_axis.dependencies.swift.text import Token, blank, tokens
from open_axis.dependencies.syntax import Import, ModuleSyntax, Use

LANGUAGES = ("swift",)

_DIRECTIVE = re.compile(
    r"^[ \t]*#(?:if|elseif|else|endif|sourceLocation|warning|error)\b[^\n]*", re.MULTILINE
)
_IMPORT = re.compile(
    r"^[ \t]*(?:@\w+[ \t]+)*(?:(?:public|package|internal|fileprivate|private)[ \t]+)?import"
    r"[ \t]+(?:(?:typealias|struct|class|enum|protocol|let|var|func)[ \t]+)?([^\W\d]\w*)[^\n]*",
    re.MULTILINE,
)
_GENERICS = re.compile(
    r"\b(?:func|struct|class|enum|actor|protocol|typealias|init|subscript)\b[^\S\n]*\w*[^\S\n]*"
    r"<([^<>(){}]*(?:<[^<>(){}]*>[^<>(){}]*)*)>"
)
_GENERIC_NAME = re.compile(r"(?:^|,)\s*(?:each\s+)?([^\W\d]\w*)")
_TYPES = frozenset({"class", "struct", "enum", "protocol", "actor", "extension"})
_DECLARATIONS = frozenset(
    {*_TYPES - {"extension"}, "typealias", "associatedtype", "func", "let", "var", "macro"}
)
_OPENERS = _TYPES | _DECLARATIONS
_KEYWORDS = frozenset({*_TYPES, *_DECLARATIONS, *KEYWORDS})


def parse(source: str) -> ModuleSyntax:
    """Read the imports, top-level declarations, uses and bound names of a Swift file."""
    code = blank(source)
    imports = _imports(code)
    code = _IMPORT.sub(_spaces, _DIRECTIVE.sub(_spaces, code))
    reader = _Reader(tokens(code))
    reader.read()
    generics = {name for match in _GENERICS.finditer(code) for name in _generic_names(match)}
    return ModuleSyntax(
        imports=imports,
        definitions=reader.definitions,
        uses=tuple(reader.uses),
        members=reader.members,
        shadowed=frozenset(reader.shadowed | generics),
    )


def _imports(code: str) -> tuple[Import, ...]:
    """`import Kit`, `@testable import Kit`, `import struct Kit.Money`: module `Kit`."""
    return tuple(
        Import(match.group(1), match.group(1), None, code.count("\n", 0, match.start()) + 1)
        for match in _IMPORT.finditer(code)
    )


def _spaces(match: re.Match[str]) -> str:
    return " " * len(match.group())


def _generic_names(match: re.Match[str]) -> Iterator[str]:
    return (name.group(1) for name in _GENERIC_NAME.finditer(match.group(1)))


@dataclass
class _Reader:
    """Walks the tokens once, tracking which braces open a type body."""

    tokens: list[Token]
    definitions: dict[str, int] = field(default_factory=dict)
    members: dict[str, int] = field(default_factory=dict)
    shadowed: set[str] = field(default_factory=set)
    uses: list[Use] = field(default_factory=list)
    bodies: list[bool] = field(default_factory=list)  # per open brace: a type's body
    opens_type: bool = False  # the next brace opens a type's body
    since: list[str] = field(default_factory=list)  # names since the last `{` or `for`
    declared: set[int] = field(default_factory=set)  # token indexes of declared names

    def read(self) -> None:
        for index, token in enumerate(self.tokens):
            if token.name:
                self._name(index, token)
            elif token.text in "{}":
                self._brace(token.text)

    def _brace(self, brace: str) -> None:
        if brace == "{":
            self.bodies.append(self.opens_type)
        elif self.bodies:
            self.bodies.pop()
        self.opens_type = False
        self.since = []

    def _name(self, index: int, token: Token) -> None:
        keyword = token.text if token.text in _KEYWORDS and not token.escaped else ""
        if keyword:
            self._keyword(index, keyword)
        elif index not in self.declared:
            self.since.append(token.text)
            self._use(index, token)

    def _keyword(self, index: int, keyword: str) -> None:
        if keyword in _OPENERS:
            self.opens_type = keyword in _TYPES
        if keyword in _DECLARATIONS:
            self._declaration(index + 1)
        elif keyword in _STATEMENTS:
            _STATEMENTS[keyword](self, index)

    def _case(self, index: int) -> None:
        if self.bodies and self.bodies[-1]:
            self._enum_cases(index + 1)

    def _for(self, _index: int) -> None:
        self.since = []

    def _declaration(self, index: int) -> None:
        """The name after `func`, `let`, `struct` and the like, or the names of `let (a, b)`."""
        token = self._at(index)
        if token.name and token.text not in _KEYWORDS:
            self._declare(index, token)
        elif token.text == "(":
            self._bind_tuple(index + 1)

    def _enum_cases(self, index: int) -> None:
        """`case up, down(Int)` in a type's body: each case is a member."""
        depth = 0
        while (token := self._at(index)).text not in ("\n", ";", "}", ""):
            depth += {"(": 1, ")": -1}.get(token.text, 0)
            if token.name and depth == 0 and self._at(index - 1).text in ("case", ","):
                self._declare(index, token)
            index += 1

    def _parameters(self, index: int) -> None:
        """`for x in` and closure parameters `{ x in`; not an argument label `in:`."""
        if self._at(index + 1).text != ":":
            self.shadowed.update(name for name in self.since if _lower(name))

    def _declare(self, index: int, token: Token) -> None:
        self.declared.add(index)
        if not self.bodies:
            self.definitions.setdefault(token.text, token.line)
            return
        if self.bodies[-1]:
            self.members.setdefault(token.text, token.line)
        self.shadowed.add(token.text)

    def _bind_tuple(self, index: int) -> None:
        """`let (a, b) = ...`: the names up to the closing parenthesis are bound."""
        while (token := self._at(index)).text not in (")", ""):
            if token.name:
                self.shadowed.add(token.text)
                self.declared.add(index)
            index += 1

    def _use(self, index: int, token: Token) -> None:
        if _not_a_name_of_scope(self._at(index - 1), token):
            return
        after = self._at(index + 1)
        if _lower(token.text) and after.text == ":":
            self.shadowed.add(token.text)  # a parameter name or an argument label
        elif not _label(token, after):
            self.uses.append(Use(token.text, self._member(index), token.line))

    def _member(self, index: int) -> tuple[str, ...]:
        """The member a use names when written `Name.member`."""
        member = self._at(index + 2)
        return (member.text,) if self._at(index + 1).text == "." and member.name else ()

    def _at(self, index: int) -> Token:
        if 0 <= index < len(self.tokens):
            return self.tokens[index]
        return Token("", 0)


class SwiftResolver:
    """Resolves names to the files of a module that declare them, and imports to the modules of
    the repository's Swift packages and Xcode projects."""

    def __init__(
        self, modules: Mapping[str, ModuleSyntax], config_files: Mapping[str, bytes]
    ) -> None:
        self.modules = modules
        self.target_of = targets(sorted(modules), config_files)
        self.declared: dict[Target, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        self.members: dict[Target, set[str]] = defaultdict(set)
        named: dict[str, set[Target]] = defaultdict(set)
        for path, target in self.target_of.items():
            named[target.name].add(target)
            self.members[target] |= modules[path].members.keys()
            for name in modules[path].definitions:
                self.declared[target][name].add(path)
        self.named = {name: next(iter(found)) for name, found in named.items() if len(found) == 1}

    def references(self, path: str) -> Iterator[Reference]:
        target = self.target_of.get(path)
        if target is None:
            return
        syntax = self.modules[path]
        lookup = _Lookup(syntax, self.declared[target], self.members[target])
        lookup.imported.update(self._imported(syntax, target))
        for use in syntax.uses:
            found = lookup.resolve(use)
            if found is not None:
                yield Reference(use.line, found[0], self.modules[found[0]].definitions[found[1]])

    def _imported(self, syntax: ModuleSyntax, own: Target) -> dict[str, Mapping[str, set[str]]]:
        """The declarations of the repository's modules a file imports, by module name."""
        found = {item.source: self.named.get(item.source) for item in syntax.imports}
        return {
            name: self.declared[target]
            for name, target in found.items()
            if target is not None and target != own
        }

    def externals(self, path: str) -> set[str]:
        """Imported modules that are neither in the repository nor part of Swift or the SDKs."""
        return {
            item.source
            for item in self.modules[path].imports
            if item.source not in self.named
            and item.source not in SYSTEM_MODULES
            and not item.source.startswith("_")
        }


# Keywords that start what binds names: enum cases, `for` loops, and parameters before `in`.
_STATEMENTS: dict[str, Callable[[_Reader, int], None]] = {
    "case": _Reader._case,
    "for": _Reader._for,
    "in": _Reader._parameters,
}


@dataclass
class _Lookup:
    """Where the names one file uses are declared: in the file, its module or imported modules."""

    syntax: ModuleSyntax
    own: Mapping[str, set[str]]
    members: set[str]
    imported: dict[str, Mapping[str, set[str]]] = field(default_factory=dict)

    def resolve(self, use: Use) -> tuple[str, str] | None:
        """The one file that declares a used name, and the name: in the file's own module first,
        then `Module.Name`, then in the imported modules."""
        if self._bound(use.name):
            return None
        if use.name in self.own:
            return _single(self.own[use.name], use.name)
        if use.name in self.imported and use.members:
            return _single(self.imported[use.name].get(use.members[0]), use.members[0])
        return _single(self._imported(use.name), use.name)

    def _bound(self, name: str) -> bool:
        """Declared in the file, bound in it, or a member of a type of the module."""
        scopes = (self.syntax.definitions, self.syntax.shadowed, self.members)
        return any(name in scope for scope in scopes)

    def _imported(self, name: str) -> set[str]:
        return {path for names in self.imported.values() for path in names.get(name, ())}


def _not_a_name_of_scope(before: Token, token: Token) -> bool:
    """A member (`.name`), a macro (`#name`) or a lower-case attribute such as `@objc`."""
    return before.text in (".", "#") or (before.text == "@" and _lower(token.text))


def _label(token: Token, after: Token) -> bool:
    """A lower-case name followed by another name: an argument label (`for action: ...`)."""
    return _lower(token.text) and after.name and after.text not in _KEYWORDS


def _lower(name: str) -> bool:
    """A value's name rather than a type's: it does not start with a capital."""
    return not name[0].isupper()


def _single(paths: set[str] | None, name: str) -> tuple[str, str] | None:
    return (next(iter(paths)), name) if paths and len(paths) == 1 else None
