"""The reference extractor's TSX and JSX reader, with quotes in element text read as text.

Lizard splits the source into tokens before it knows where JSX element text is, and its string
pattern lets a quoted string run over line breaks. So an apostrophe in element text
(`<li>each row's shape</li>`) opened a string that ended at the next apostrophe, lines or
elements later. With an odd number of them, the string held the element's closing tag, the
element never closed, and the rest of the file became one unit. In element text a quote is text,
as Lizard already treats `//` there: this reader passes the quote on as text and reads what came
after it again, so a closing tag after it ends the element. It is documented next to the fixture
`tests/fixtures/units/sample.tsx`.

The token pattern below is Lizard 1.26's own (MIT licence), unchanged.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from lizard_languages.javascript_templates import LINE_COMMENT, template_tokens
from lizard_languages.js_style_regex_expression import js_style_regex_expression
from lizard_languages.tsx import TSXReader, TSXTokenizer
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
        tokenizer = TSXTokenizer()
        return _Tokens(addition + _TSX_TOKENS, token_class, tokenizer).read(source_code)


class _Tokens:
    """Lizard's tokens, read again from where element text holds what Lizard took for more.

    Lizard's tokens cover the source without gaps, so a token's offset is the sum of the lengths
    before it.
    """

    def __init__(self, pattern: str, token_class: Any, tokenizer: Any) -> None:
        self.pattern = pattern
        self.token_class = token_class
        self.tokenizer = tokenizer
        self.restart: int | None = None  # where to read again from, after text Lizard misread

    def read(self, source: str) -> Iterator[str]:
        start = 0
        while start < len(source):
            yield from self._read_from(source, start)
            if self.restart is None:
                return
            start, self.restart = self.restart, None

    def _read_from(self, source: str, start: int) -> Iterator[str]:
        """Tokens from `start` up to the first that starts with text Lizard misread, if any."""
        raw = template_tokens(
            source[start:], self.pattern, self.token_class, split=False, macros=False
        )
        for token in raw:
            text = self._text_prefix(token)
            if not text:
                yield from self.tokenizer(token)
                start += len(token)
                continue
            for character in text:
                yield from self.tokenizer(character)
            self.restart = start + len(text)
            return

    def _text_prefix(self, token: str) -> str:
        """What starts a token in element text but is text there: `//` or a quote."""
        if not token[1:] or not self.tokenizer.in_element_text():
            return ""
        if token.startswith("//"):
            return "//"
        return token[0] if token.startswith(_QUOTES) else ""
