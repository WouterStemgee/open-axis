"""The reference extractor's TSX and JSX reader, with quotes in element text read as text.

Lizard splits the source into tokens before it knows where JSX element text is, and its string
pattern lets a quoted string run over line breaks. So an apostrophe in element text
(`<li>each row's shape</li>`) opened a string that ended at the next apostrophe, lines or
elements later. With an odd number of them, the string held the element's closing tag, the
element never closed, and the rest of the file became one unit. In element text a quote is text,
as Lizard already treats `//` there: this reader passes the quote on as text and reads what came
after it again, so a closing tag after it ends the element. It is documented next to the fixture
`tests/fixtures/units/sample.tsx`.

`logic_lines` reads a file this way to find the lines that hold logic, which unit size counts
(SPEC §8, ADR 0029): a line holds logic when it has a token outside JSX markup, other than a JSX
expression container's bare name, member access or literal (`{user.name}`, `{...props}`,
`{" "}`). Lizard's own tokenizer decides what is markup: a token is markup when it starts,
continues or ends an element. Comments are neither.

The token pattern below is Lizard 1.26's own (MIT licence), unchanged.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Iterator
from typing import Any

from lizard_languages.javascript_templates import LINE_COMMENT, template_tokens
from lizard_languages.js_style_regex_expression import js_style_regex_expression
from lizard_languages.tsx import TSXReader, TSXTokenizer, XMLTagWithAttrTokenizer
from lizard_languages.typescript import (
    JS_IDENTIFIER,
    NULLISH_COALESCING,
    OPTIONAL_ACCESS,
    OPTIONAL_NAME,
)

_QUOTES = ("'", '"')
_TSX_TOKENS = (
    "|" + LINE_COMMENT + r"|(?:<[A-Za-z][A-Za-z0-9]*(?:\.[A-Za-z][A-Za-z0-9]*)*>)"
    r"|(?:<\/[A-Za-z][A-Za-z0-9]*(?:\.[A-Za-z][A-Za-z0-9]*)*>)"
    r"|(?:#\w+)" + OPTIONAL_NAME + JS_IDENTIFIER + NULLISH_COALESCING + OPTIONAL_ACCESS
    + r"|(?:<\/\w+>)|(?:<\/?>)|(?:=>)"
)  # fmt: skip


class Reader(TSXReader):  # type: ignore[misc] # Lizard has no type stubs
    """Lizard's TSX and JSX reader with the tokens above."""

    @staticmethod
    @js_style_regex_expression(language="jsx")  # type: ignore[untyped-decorator] # no stubs
    def generate_tokens(
        source_code: str, addition: str = "", token_class: Any = None
    ) -> Iterator[str]:
        tokens = _Tokens(addition + _TSX_TOKENS, token_class, LogicLines(source_code))
        return tokens.read(source_code)


def logic_lines(text: str) -> set[int]:
    """The lines of TSX or JSX source that hold logic: every line but those with only JSX markup
    (SPEC §8). Read with the reader above, whichever reader counted the file's lines."""
    logic = LogicLines(text)

    @js_style_regex_expression(language="jsx")  # type: ignore[untyped-decorator] # no stubs
    def generate(source: str, addition: str, token_class: Any) -> Iterator[str]:
        return _Tokens(addition + _TSX_TOKENS, token_class, logic).read(source)

    for _ in generate(text, "", None):
        pass
    return logic.lines


# A JSX expression container that holds no logic: a bare name or member access, a spread of one,
# or a string or number literal.
_REFERENCE = re.compile(
    r"(?:\.\.\.)?[A-Za-z_$][\w$]*(?:\??\.[A-Za-z_$][\w$]*)*"
    r"|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|\d[\w.]*"
)


class LogicLines:
    """The lines of a file that hold logic, from its tokens in order.

    Code tokens between two markup tokens form a run; a run that fills a `{...}` container on
    its own and is a reference or literal is markup too.
    """

    def __init__(self, source: str) -> None:
        self.lines: set[int] = set()
        self._newlines = [at for at, character in enumerate(source) if character == "\n"]
        self._run: list[tuple[str, int, int]] = []  # code token, its first and last line
        self._opener = ""  # the markup token before the run

    def code(self, token: str, offset: int) -> None:
        first = bisect_right(self._newlines, offset) + 1
        self._run.append((token, first, first + token.count("\n")))

    def markup(self, token: str) -> None:
        if not (self._opener == "{" and token == "}" and self._reference()):
            self.end()
        self._run, self._opener = [], token

    def end(self) -> None:
        """Note the lines of the run of code tokens so far as lines with logic."""
        for _, first, last in self._run:
            self.lines.update(range(first, last + 1))

    def _reference(self) -> bool:
        return _REFERENCE.fullmatch("".join(token for token, _, _ in self._run)) is not None


class _Tokens:
    """Lizard's tokens, read again from where element text holds what Lizard took for more.

    Lizard's tokens cover the source without gaps, so a token's offset is the sum of the lengths
    before it.
    """

    def __init__(self, pattern: str, token_class: Any, logic: LogicLines) -> None:
        self.pattern = pattern
        self.token_class = token_class
        self.tokenizer = TSXTokenizer()
        self.logic = logic
        self.restart: int | None = None  # where to read again from, after text Lizard misread

    def read(self, source: str) -> Iterator[str]:
        start = 0
        while start < len(source):
            yield from self._read_from(source, start)
            if self.restart is None:
                break
            start, self.restart = self.restart, None
        self.logic.end()

    def _read_from(self, source: str, start: int) -> Iterator[str]:
        """Tokens from `start` up to the first that starts with text Lizard misread, if any."""
        raw = template_tokens(
            source[start:], self.pattern, self.token_class, split=False, macros=False
        )
        for token in raw:
            text = self._text_prefix(token)
            if not text:
                yield from self._tokens(token, start)
                start += len(token)
                continue
            for at, character in enumerate(text):
                yield from self._tokens(character, start + at)
            self.restart = start + len(text)
            return

    def _text_prefix(self, token: str) -> str:
        """What starts a token in element text but is text there: `//` or a quote."""
        if not token[1:] or not self.tokenizer.in_element_text():
            return ""
        if token.startswith("//"):
            return "//"
        return token[0] if token.startswith(_QUOTES) else ""

    def _tokens(self, token: str, offset: int) -> list[str]:
        """What Lizard's tokenizer makes of `token`, noting whether it was markup or code."""
        before = _innermost(self.tokenizer)
        tokens = list(self.tokenizer(token))
        if token.isspace() or token.startswith(("//", "/*")):
            return tokens
        if _markup(before) or _markup(_innermost(self.tokenizer)):
            self.logic.markup(token)
        else:
            self.logic.code(token, offset)
        return tokens


def _innermost(tokenizer: Any) -> Any:
    """The tokenizer that reads the next token: the deepest one that has not ended."""
    while tokenizer.sub_tokenizer is not None and not tokenizer.sub_tokenizer._ended:
        tokenizer = tokenizer.sub_tokenizer
    return tokenizer


def _markup(tokenizer: Any) -> bool:
    """Whether `tokenizer` reads JSX markup: an element's tag or children, not given up on."""
    return isinstance(tokenizer, XMLTagWithAttrTokenizer) and not tokenizer._aborted
