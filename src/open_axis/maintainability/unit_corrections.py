"""Corrections to the reference extractor where it deviates from SPEC §4 and §8, documented next
to the fixtures in `tests/fixtures/units/`. `lizard_readers` and `tsx_reader` correct how it reads a
file; the languages of `grammar_units` do not take their units from it at all (ADR 0036).

- **Scala ends.** Lizard ends a method on the line of the next token, which belongs to the next
  definition or the enclosing type. A braced body (`= {` or procedure syntax) ends at its own
  closing brace; an expression body (`= if (c) {...} else {...}`, `= x match {...}`) on the last
  code line before the next definition. A nested method's lines leave the enclosing method's LOC,
  except the line it starts on.
- **TSX and JSX markup.** Lizard counts every line of code in a unit towards its size. In TSX and
  JSX, unit size leaves out the unit's lines that hold only JSX markup (ADR 0029); the unit's
  `markup` is their number, read by `tsx_reader` whichever reader counted the file's lines. Its
  LOC, complexity and parameters stay Lizard's. Fixtures: `sample.tsx`, `markup.tsx`, `logic.tsx`.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from functools import cached_property
from typing import TYPE_CHECKING

from open_axis.maintainability import tsx_reader

if TYPE_CHECKING:
    from open_axis.maintainability.units import Unit

JSX = (".tsx", ".jsx")  # the files whose unit size leaves out JSX markup, by their own suffix


@dataclass(frozen=True)
class Source:
    """A file as the corrections need it."""

    text: str
    style: str  # the suffix that picked the reference extractor's reader
    code_lines: frozenset[int]
    jsx: bool = False  # a TSX or JSX file, whichever reader read it

    @cached_property
    def blanked(self) -> list[str]:
        """The lines of a Scala file, with string literals and comments blanked."""
        return _blanked(self.text).split("\n")


def corrected(units: list[Unit], file: Source) -> list[Unit]:
    """The units of a file with the corrections for its language and, in TSX and JSX, the lines
    of JSX markup that unit size leaves out."""
    if file.style == ".scala":
        units = _without_nested([_scala(unit, file) for unit in units], file.code_lines)
    return without_markup(units, file) if file.jsx else units


# -- Scala ------------------------------------------------------------------------------------

_DEPTH = {"(": 1, "[": 1, ")": -1, "]": -1}
Position = tuple[int, int, str]  # line, column, character


def _scala(unit: Unit, file: Source) -> Unit:
    if unit.end_line <= unit.start_line:
        return unit
    brace = _body_brace(file.blanked, unit.start_line, unit.end_line)
    end = _closing_line(file.blanked, brace) if brace else None
    if end is None:  # an expression body: up to the next definition
        end = max(
            (line for line in file.code_lines if unit.start_line <= line < unit.end_line),
            default=unit.start_line,
        )
    loc = sum(1 for line in file.code_lines if unit.start_line <= line <= end)
    return replace(unit, end_line=end, loc=loc)


def _body_brace(lines: list[str], start: int, limit: int) -> Position | None:
    """Where a braced body opens: the first `{` after the signature's `=`, or, without `=`, the
    signature's own `{` (procedure syntax). ``None`` for an expression body."""
    chars = list(_chars(lines, start, limit))
    index = _signature_end(chars)
    if index is not None and chars[index][2] == "=":
        index = next(
            (at for at in range(index + 1, len(chars)) if not chars[at][2].isspace()), None
        )
    if index is None or chars[index][2] != "{":
        return None
    return chars[index]


def _signature_end(chars: Sequence[Position]) -> int | None:
    """The index of the `=` or `{` that ends a definition's signature, outside brackets."""
    depth = 0
    for index, (_, _, char) in enumerate(chars):
        depth += _DEPTH.get(char, 0)
        if depth == 0 and (char == "{" or _assignment(chars, index)):
            return index
    return None


def _assignment(chars: Sequence[Position], index: int) -> bool:
    """An `=` that is neither part of `==`, `!=`, `<=`, `>=` nor of `=>`."""
    if chars[index][2] != "=":
        return False
    before = chars[index - 1][2] if index else " "
    after = chars[index + 1][2] if index + 1 < len(chars) else " "
    return before not in ("=", "!", "<", ">") and after not in ("=", ">")


def _closing_line(lines: list[str], opening: Position) -> int | None:
    """The line of the brace that closes the one at `opening`."""
    depth = 0
    for line, column, char in _chars(lines, opening[0], len(lines) + 1):
        if (line, column) < opening[:2]:
            continue
        depth += {"{": 1, "}": -1}.get(char, 0)
        if depth == 0:
            return line
    return None


def _chars(lines: list[str], start: int, limit: int) -> Iterator[Position]:
    """Every character of lines `start` up to (not including) `limit`, with a newline after each
    line."""
    for number in range(start, min(limit, len(lines) + 1)):
        for column, char in enumerate(lines[number - 1] + "\n"):
            yield number, column, char


def _without_nested(units: list[Unit], code_lines: frozenset[int]) -> list[Unit]:
    """Units whose LOC leaves out the lines of the units nested in them, except the line each
    nested unit starts on (SPEC §4)."""
    return [replace(unit, loc=len(_own_lines(unit, units, code_lines))) for unit in units]


def _own_lines(unit: Unit, units: list[Unit], code_lines: frozenset[int]) -> set[int]:
    lines = {line for line in code_lines if unit.start_line <= line <= unit.end_line}
    for inner in units:
        if unit.start_line < inner.start_line and inner.end_line <= unit.end_line:
            lines -= set(range(inner.start_line + 1, inner.end_line + 1))
    return lines


# -- TSX and JSX markup ----------------------------------------------------------------------


def without_markup(units: list[Unit], file: Source) -> list[Unit]:
    """Units that know how many of their own lines of code hold only JSX markup (SPEC §8): the
    lines without logic that `tsx_reader` finds. Unit size leaves them out."""
    logic = tsx_reader.logic_lines(file.text)
    return [
        replace(unit, markup=len(_own_lines(unit, units, file.code_lines) - logic))
        for unit in units
    ]


# -- Scala's string literals and comments ------------------------------------------------------

_LITERAL = re.compile(r'"""|/\*|//|"|\'(?:\\.|[^\'\\\n])\'|\'')


def _blanked(text: str) -> str:
    """`text` with string literals and comments replaced by spaces, keeping line breaks, so the
    braces inside them do not count."""
    out: list[str] = []
    position = 0
    while (match := _LITERAL.search(text, position)) is not None:
        out.append(text[position : match.start()])
        close = _literal_end(text, match)
        out.append(re.sub(r"[^\n]", " ", text[match.start() : close]))
        position = close
    out.append(text[position:])
    return "".join(out)


def _line_end(text: str, position: int) -> int:
    newline = text.find("\n", position)
    return len(text) if newline < 0 else newline


def _triple_end(text: str, position: int) -> int:
    close = text.find('"""', position)
    return len(text) if close < 0 else close + 3


_COMMENT_MARK = re.compile(r"/\*|\*/")


def _block_comment_end(text: str, position: int) -> int:
    """The end of a block comment; Scala's nest."""
    depth = 1
    while depth:
        found = _COMMENT_MARK.search(text, position)
        if found is None:
            return len(text)
        depth += 1 if found.group(0) == "/*" else -1
        position = found.end()
    return position


def _quoted_end(text: str, position: int) -> int:
    """The end of a string, honouring backslash escapes."""
    while position < len(text):
        char = text[position]
        position += 2 if char == "\\" else 1
        if char == '"':
            return position
    return len(text)


_ENDS: dict[str, Callable[[str, int], int]] = {
    "//": _line_end,
    "/*": _block_comment_end,
    '"""': _triple_end,
    '"': _quoted_end,
}


def _literal_end(text: str, match: re.Match[str]) -> int:
    """Where the literal or comment that `match` opens ends (exclusive). A character or symbol
    literal is the match itself."""
    end = _ENDS.get(match.group(0))
    return end(text, match.end()) if end else match.end()
