"""Swift source text without comments and string literals, and its tokens (SPEC §9.2.1).

No Swift grammar ships as a wheel next to the others, so the Swift reader works on tokens. This
module blanks comments (block comments nest) and string literals (also multi-line and raw
`#"..."#` ones) with spaces, keeping newlines so that lines stay where they were. The code inside a
string interpolation (`"\\(total)"`) stays: it is code.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache

_CODE = re.compile(r'//|/\*|(#*)("""|")|[()]')
_COMMENT = re.compile(r"/\*|\*/")
_PARENS = {"(": 1, ")": -1}
_TOKEN = re.compile(
    r"`(?P<escaped>[^\W\d]\w*)`|(?P<name>[^\W\d]\w*)|\d\w*|(?P<newline>\n)|(?P<mark>[^\s\w])"
)


@dataclass(frozen=True)
class Token:
    """A name, a punctuation character or a newline, on its 1-based line.

    `escaped` marks a name written in backticks, which is never a keyword."""

    text: str
    line: int
    name: bool = False
    escaped: bool = False


def blank(source: str) -> str:
    """The source with comments and string literals replaced by spaces, newlines kept."""
    scanner = _Scanner(source)
    scanner.code(0, nested=False)
    return "".join(scanner.out)


def tokens(code: str) -> list[Token]:
    """Names, punctuation and newlines of blanked code; numbers are left out."""
    found: list[Token] = []
    line = 1
    for match in _TOKEN.finditer(code):
        kind = match.lastgroup
        if kind is not None:
            name = kind in ("name", "escaped")
            found.append(Token(match.group(kind), line, name, escaped=kind == "escaped"))
        line += kind == "newline"
    return found


class _Scanner:
    def __init__(self, source: str) -> None:
        self.source = source
        self.out = list(source)

    def code(self, position: int, *, nested: bool) -> int:
        """Walk code from `position`; in an interpolation, return after its closing parenthesis."""
        depth = 1
        while (match := _CODE.search(self.source, position)) is not None:
            position = match.end()
            depth += _PARENS.get(match.group(), 0)
            if nested and depth == 0:
                return position
            if match.group() not in _PARENS:
                position = self._skip(match)
        return len(self.source)

    def _skip(self, match: re.Match[str]) -> int:
        """Blank the comment or string literal that starts at `match`; return where it ends."""
        start = match.start()
        if match.group() == "//":
            end = self.source.find("\n", start)
            return self._blank(start, len(self.source) if end < 0 else end)
        if match.group() == "/*":
            return self._comment(start)
        return self._string(match)

    def _comment(self, start: int) -> int:
        depth = 0
        for match in _COMMENT.finditer(self.source, start):
            depth += 1 if match.group() == "/*" else -1
            if depth == 0:
                return self._blank(start, match.end())
        return self._blank(start, len(self.source))

    def _string(self, opening: re.Match[str]) -> int:
        start, position = opening.start(), opening.end()
        pattern = _string_pattern(len(opening.group(1)), opening.group(2))
        while (match := pattern.search(self.source, position)) is not None:
            position = match.end()
            if match.lastgroup == "interpolation":
                self._blank(start, position)
                position = self.code(position, nested=True)
                start = position - 1  # the closing parenthesis belongs to the literal
            elif match.lastgroup == "end":
                return self._blank(start, position)
        return self._blank(start, len(self.source))

    def _blank(self, start: int, end: int) -> int:
        for index in range(start, end):
            if self.out[index] != "\n":
                self.out[index] = " "
        return end


@cache
def _string_pattern(hashes: int, quote: str) -> re.Pattern[str]:
    """Interpolations, escapes and the end of a string literal with `hashes` raw delimiters.

    A single-line literal also ends at a newline, so an unterminated one cannot swallow the file."""
    escape = re.escape("\\" + "#" * hashes)
    end = re.escape(quote + "#" * hashes) + ("" if len(quote) > 1 else "|\n")
    return re.compile(
        rf"(?P<interpolation>{escape}\()|(?P<escape>{escape}.)|(?P<end>{end})", re.DOTALL
    )
