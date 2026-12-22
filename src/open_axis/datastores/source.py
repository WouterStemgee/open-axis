"""A source file with its comments blanked and its string literals collected (SPEC §9.2.3).

Entity declarations are found in the code with its comments blanked, so a commented-out
declaration declares nothing; SQL is found in string literals only. Both come from one walk over
the tree-sitter syntax tree of the file.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from pathlib import Path

from open_axis import __version__
from open_axis.core.cache import cached, source_fingerprint
from open_axis.dependencies import SourceModule, javascript
from open_axis.dependencies.syntax import grammar_versions, line, parser

_GRAMMARS = {
    "python": "python",
    "java": "java",
    "kotlin": "kotlin",
    "csharp": "c_sharp",
    "go": "go",
    "rust": "rust",
    "php": "php",
    "ruby": "ruby",
}
_PREFIXES = "rRbBuUfF@$"


@dataclass(frozen=True)
class Literal:
    """A string literal: the line it starts on and its text without prefix and quotes."""

    line: int
    value: str


@dataclass(frozen=True)
class Source:
    """A module's text with comments replaced by spaces (`code`), the same with the inside of
    every string literal replaced too (`bare`), and its string literals. All three keep the
    module's character offsets and lines, so a match found in `bare` can be read in `code`."""

    path: str
    language: str
    code: str
    bare: str
    literals: tuple[Literal, ...]

    def in_code(self, index: int) -> bool:
        """Whether a character is code: not in a comment and not inside a string literal."""
        return self.bare[index] == self.code[index] and not self.code[index].isspace()


def grammar_of(module: SourceModule) -> str | None:
    if module.language in javascript.LANGUAGES:
        return javascript.grammar_for(module.path)
    return _GRAMMARS.get(module.language)


def read(module: SourceModule) -> Source:
    """Blank the comments of a module, and the insides of its string literals in `bare`, and
    collect its outermost string literals."""
    grammar = grammar_of(module)
    text = module.text
    if grammar is None:
        return Source(module.path, module.language, text, text, ())
    found = cached("literals", (_extractor(), grammar, text), lambda: _found(grammar, text))
    code, bare = list(text), list(text)
    literals: list[Literal] = []
    for start, end, comment, number in found:
        if comment:
            _blank(code, start, end)
            _blank(bare, start, end)
        else:
            literals.append(Literal(number, _value(text[start:end])))
            _blank(bare, start + 1, end - 1)
    literals.sort(key=lambda literal: literal.line)
    return Source(module.path, module.language, "".join(code), "".join(bare), tuple(literals))


@cache
def _extractor() -> str:
    """What finds comments and literals: this subpackage's code and the grammars."""
    return f"{__version__}/{source_fingerprint(Path(__file__).parent)}/{grammar_versions()}"


def _found(grammar: str, text: str) -> list[tuple[int, int, bool, int]]:
    """The outermost comments and string literals: their first character, the one after their
    last, whether each is a comment, and its line."""
    data = text.encode("utf-8", "replace")
    found: list[tuple[int, int, bool, int]] = []
    nodes = [parser(grammar).parse(data).root_node]
    while nodes:
        node = nodes.pop()
        if "comment" in node.type or "string" in node.type:
            found.append((node.start_byte, node.end_byte, "comment" in node.type, line(node)))
        else:
            nodes.extend(node.children)
    chars = _char_offsets(data, sorted({offset for item in found for offset in item[:2]}))
    return [(chars[start], chars[end], comment, number) for start, end, comment, number in found]


def _char_offsets(data: bytes, offsets: list[int]) -> dict[int, int]:
    """The character index of each of some byte offsets (node boundaries, so character
    boundaries) in UTF-8 text, decoding each stretch between them once."""
    result: dict[int, int] = {}
    previous, chars = 0, 0
    for offset in offsets:
        chars += len(data[previous:offset].decode("utf-8", "replace"))
        result[offset], previous = chars, offset
    return result


def _blank(chars: list[str], start: int, end: int) -> None:
    for index in range(start, max(start, end)):
        if chars[index] != "\n":
            chars[index] = " "


def _value(literal: str) -> str:
    """A literal without its prefix and its own delimiters (quotes inside it stay)."""
    body = literal.lstrip(_PREFIXES)
    width = 3 if body[:3] in ('"""', "'''") else 1
    return body[width:-width] if len(body) >= 2 * width else ""


def closing(text: str, opening: int) -> int:
    """The index of the bracket that closes the one at `opening`, in text without literals
    (`Source.bare`); the end of the text when it is never closed."""
    close = {"(": ")", "{": "}", "[": "]"}[text[opening]]
    depth = 0
    for index in range(opening, len(text)):
        if text[index] == text[opening]:
            depth += 1
        elif text[index] == close:
            depth -= 1
            if depth == 0:
                return index
    return len(text)
