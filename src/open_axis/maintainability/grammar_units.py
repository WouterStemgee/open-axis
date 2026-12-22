"""Units read from a language's tree-sitter grammar (ADR 0036), for the languages whose units the
reference extractor's state machines get wrong on ordinary code: C#, Kotlin, PHP, Python and Ruby.

A language is one query over its syntax tree. What the query captures:

- `@unit`: a unit's node, with its `@name`, its `@parameters` list, if it declares one, and the
  `@owner` that comes before the name: an accessor's property, the `self` of a Ruby method;
- `@closure`: an anonymous function that is a unit only outside every other unit;
- `@type`: a type or class, with its `@name`, that qualifies the names of the units in it;
- `@decision`: a token or node that adds one to the complexity of the innermost unit around it.

Lines of code are not decided here: a unit's LOC is its share of the file's lines of code, which
the reference extractor's tokenizer counts (SPEC §4).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import groupby

from tree_sitter import Node, QueryCursor

from open_axis.dependencies.syntax import line, parser, query, text


@dataclass
class Scope:
    """A unit, a type or the whole file, with the units and decisions it directly holds."""

    kind: str  # "unit", "closure", "type" or "file"
    node: Node
    name: str = ""
    start_line: int = 1
    parameters: int = 0
    qualified: str = ""  # a unit's name with that of its class or enclosing functions
    decisions: int = 0
    inner: list[Scope] = field(default_factory=list)

    @property
    def end_line(self) -> int:
        row, column = self.node.end_point
        return row + 1 if column else row

    def own_lines(self) -> set[int]:
        """Its lines without those of the units in it, except the line each starts on (SPEC §4)."""
        lines = set(range(self.start_line, self.end_line + 1))
        for inner in self.inner:
            lines -= set(range(inner.start_line + 1, inner.end_line + 1))
        return lines


@dataclass(frozen=True)
class _Language:
    grammar: str
    query: str
    qualified: Callable[[list[Scope], str], str] = lambda _, name: name
    readable: Callable[[str], str] = lambda source: source  # what the grammar can read


def _in_type(around: list[Scope], name: str) -> str:
    """`Type::name`, with the innermost type around a C# or PHP unit."""
    types = [scope.name for scope in around if scope.kind == "type"]
    return f"{types[-1]}::{name}" if types else name


def _dotted(around: list[Scope], name: str) -> str:
    """The classes around a Python function, then the functions around it, then its name."""
    owners = sorted(around[1:], key=lambda scope: scope.kind != "type")
    return ".".join([*(scope.name for scope in owners), name])


_CSHARP = """
[
  (method_declaration name: (_) @name parameters: (_) @parameters body: (_))
  (local_function_statement name: (_) @name parameters: (_) @parameters body: (_))
  (constructor_declaration name: (_) @name parameters: (_) @parameters body: (_))
  (destructor_declaration "~" @name name: (_) @name body: (_))
  (operator_declaration "operator" @name operator: _ @name parameters: (_) @parameters body: (_))
  (conversion_operator_declaration
    "operator" @name type: (_) @name parameters: (_) @parameters body: (_))
] @unit
(property_declaration name: (_) @owner
  accessors: (accessor_list (accessor_declaration name: _ @name body: (_)) @unit))
(event_declaration name: (_) @owner
  accessors: (accessor_list (accessor_declaration name: _ @name body: (_)) @unit))
(indexer_declaration "this" @owner parameters: (_) @parameters
  accessors: (accessor_list (accessor_declaration name: _ @name body: (_)) @unit))
(property_declaration name: (_) @owner value: (arrow_expression_clause) @unit)
(indexer_declaration "this" @owner parameters: (_) @parameters
  value: (arrow_expression_clause) @unit)
[
  (class_declaration name: (_) @name)
  (struct_declaration name: (_) @name)
  (record_declaration name: (_) @name)
  (interface_declaration name: (_) @name)
] @type
["if" "for" "foreach" "while" "catch" "&&" "||" "??" "??=" "#if" "#elif"] @decision
(conditional_expression "?" @decision)
(switch_section "case" @decision)
((switch_expression_arm . (_) @pattern) @decision (#not-eq? @pattern "_"))
"""

_KOTLIN = """
[
  (function_declaration name: (_) @name
    (function_value_parameters) @parameters (function_body))
  (secondary_constructor "constructor" @name (function_value_parameters) @parameters (block))
  (getter "get" @name (function_body))
  (setter "set" @name (function_body))
] @unit
["if" "for" "while" "catch" "&&" "||" "?:"] @decision
(when_entry . condition: (_)) @decision
"""

# Kotlin that the grammar does not know. One such spot can cost it every function of a file.
_SOFT_KEYWORDS = (
    "abstract|crossinline|dynamic|external|final|infix|inline|internal|lateinit|noinline|open"
    "|override|private|protected|public|sealed|suspend|tailrec|vararg"
)
_NOT_DECLARED = r"(?<![.\w@])(?<!fun )(?<!> )"
_KOTLIN_GAPS: tuple[tuple[re.Pattern[str], Callable[[re.Match[str]], str]], ...] = (
    # A modifier's word as a name: `open("shop")`, `open.close()`, `val suspend = 1`.
    (
        re.compile(
            rf"{_NOT_DECLARED}(?!suspend\()(?:{_SOFT_KEYWORDS})"
            r"(?=[(\[]|\s*(?:[.,;:=?!)\]}+*%&|]|->))"
        ),
        lambda match: "_" * len(match.group()),
    ),
    # A call of `get` or `set` after a property, which is not its accessor: `set(index, item)`.
    (
        re.compile(
            rf"{_NOT_DECLARED}(?:get(?!\s*\(\s*\)\s*[:={{])|set(?!\s*\(\s*\w+\s*(?::[^,()]*)?\)\s*[:={{]))"
            r"(?=\()"
        ),
        lambda match: "_" * len(match.group()),
    ),
    # An empty array in an annotation: `@Module(parts = [])`.
    (re.compile(r"\[\]"), lambda _: "0 "),
    # A guard in a `when` arm: `is Dog if dog.barks -> ...`.
    (
        re.compile(r"^([ \t]*!?(?:is|in)[ \t]+[^\s{}()]+[ \t]+)if\b(?=[^\n]*->)", re.MULTILINE),
        lambda match: f"{match[1]}, ",
    ),
    # A primary constructor with modifiers on lines of their own.
    (
        re.compile(
            r"(\bclass\s+\w+(?:<[^{}()]*>)?)((?:\s|@[\w.]+(?:\([^()]*\))?"
            r"|(?:public|private|internal|protected)\b)+constructor\s*\()"
        ),
        lambda match: f"{match[1]}(" + re.sub(r"\S", " ", match[2])[:-1],
    ),
)


def _readable_kotlin(source: str) -> str:
    """The source with what the grammar does not know replaced by something it does, of the same
    length and on the same lines. Only names and tokens that measure nothing change."""
    for gap, replacement in _KOTLIN_GAPS:
        source = gap.sub(replacement, source)
    return source


_PHP = """
[
  (method_declaration name: (_) @name parameters: (_) @parameters body: (_))
  (function_definition name: (_) @name parameters: (_) @parameters body: (_))
] @unit
(property_declaration (property_element name: (_) @owner)
  (property_hook_list (property_hook (name) @name body: (_)) @unit))
(anonymous_function "function" parameters: (_) @parameters) @closure
[
  (class_declaration name: (_) @name)
  (interface_declaration name: (_) @name)
  (trait_declaration name: (_) @name)
  (enum_declaration name: (_) @name)
] @type
["if" "elseif" "for" "foreach" "while" "catch" "&&" "||" "and" "or"] @decision
(conditional_expression "?" @decision)
(case_statement "case" @decision)
(match_conditional_expression) @decision
"""

_PYTHON = """
(function_definition name: (_) @name parameters: (_) @parameters) @unit
(class_definition name: (_) @name) @type
["if" "elif" "for" "while" "except" "finally" "and" "or"] @decision
(case_clause "case" @decision)
"""

_RUBY = """
[
  (method name: (_) @name parameters: (_)? @parameters)
  (singleton_method object: (_) @owner name: (_) @name parameters: (_)? @parameters)
] @unit
["if" "elsif" "unless" "while" "until" "for" "rescue" "ensure" "when"] @decision
["&&" "||" "and" "or" "&&=" "||="] @decision
(in_clause "in" @decision)
(conditional "?" @decision)
"""

# By the suffix that picks the reference extractor's reader.
LANGUAGES = {
    ".cs": _Language("c_sharp", _CSHARP, _in_type),
    ".kt": _Language("kotlin", _KOTLIN, readable=_readable_kotlin),
    ".php": _Language("php", _PHP, _in_type),
    ".py": _Language("python", _PYTHON, _dotted),
    ".rb": _Language("ruby", _RUBY),
}


def read(style: str, source: str) -> list[Scope]:
    """The units of a file in the language of `style`, one of `LANGUAGES`."""
    language = LANGUAGES[style]
    code = language.readable(source).encode("utf-8", "replace")
    root = parser(language.grammar).parse(code).root_node
    found = QueryCursor(query(language.grammar, language.query)).matches(root)
    nesting = _Nesting(root, language)
    for match in sorted((_match(captures) for _, captures in found), key=_Match.order):
        nesting.add(match)
    return nesting.units


@dataclass(frozen=True)
class _Match:
    """One thing the query found."""

    kind: str
    node: Node
    captures: dict[str, list[Node]]

    def order(self) -> tuple[int, int]:
        """Source order, with the outer of two nodes first."""
        return (self.node.start_byte, -self.node.end_byte)


def _match(captures: dict[str, list[Node]]) -> _Match:
    kind = next(kind for kind in ("unit", "closure", "type", "decision") if kind in captures)
    return _Match(kind, captures[kind][0], captures)


class _Nesting:
    """Gives every unit and decision, in source order, to the innermost unit around it."""

    def __init__(self, root: Node, language: _Language) -> None:
        self.units: list[Scope] = []
        self._around = [Scope("file", root)]  # what is around the current place, outermost first
        self._language = language

    def add(self, match: _Match) -> None:
        while len(self._around) > 1 and self._around[-1].node.end_byte <= match.node.start_byte:
            self._around.pop()
        holder = next(scope for scope in reversed(self._around) if scope.kind != "type")
        if match.kind == "decision":
            holder.decisions += 1
        elif match.kind == "type":
            self._around.append(_scope(match))
        elif match.kind == "unit" or holder.kind == "file":
            self._add_unit(_scope(match), holder)

    def _add_unit(self, unit: Scope, holder: Scope) -> None:
        unit.qualified = self._language.qualified(self._around, unit.name)
        holder.inner.append(unit)
        self.units.append(unit)
        self._around.append(unit)


def _scope(match: _Match) -> Scope:
    names, owners = match.captures.get("name", []), match.captures.get("owner", [])
    parameters = match.captures.get("parameters")
    return Scope(
        match.kind,
        match.node,
        _name(names, owners),
        line((names or owners or [match.node])[0]),
        _parameter_count(parameters[0]) if parameters else 0,
    )


def _name(names: list[Node], owners: list[Node]) -> str:
    """The name as the source spells it, after its owner if it has one: `Total.get`."""
    name = " ".join(map(text, names)).replace("~ ", "~")
    if owners:
        return f"{text(owners[0])}.{name or 'get'}"
    return name or "(anonymous)"


# What a parameter list holds besides parameters, such as Python's `/` and `*`.
_NOT_PARAMETERS = frozenset(
    {
        "(", ")", "[", "]", "comment", "line_comment", "block_comment",
        "positional_separator", "keyword_separator",
    }
)  # fmt: skip
_RECEIVER = re.compile(r"(?:self|cls)\b")


def _parameter_count(node: Node) -> int:
    """The declared parameters: the parts of the list between commas, without a receiver."""
    children = (child for child in node.children if child.type not in _NOT_PARAMETERS)
    groups = groupby(children, key=lambda child: child.type == ",")
    parts = ["".join(map(text, group)) for comma, group in groups if not comma]
    return len(parts) - 1 if parts and _RECEIVER.match(parts[0]) else len(parts)
