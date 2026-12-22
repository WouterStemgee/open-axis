"""Kotlin that the tree-sitter grammar does not know (ADR 0036)."""

from __future__ import annotations

import re
from collections.abc import Callable

# One such spot can cost the grammar every declaration of a file.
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


def readable_kotlin(source: str) -> str:
    """The source with what the grammar does not know replaced by something it does, of the same
    length and on the same lines. Only names and tokens that measure nothing change."""
    for gap, replacement in _KOTLIN_GAPS:
        source = gap.sub(replacement, source)
    return source
