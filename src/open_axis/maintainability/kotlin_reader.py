"""The reference extractor's Kotlin reader, with expression bodies that end where Kotlin ends them.

Lizard ends an expression body (`fun name() = expression`) only at `fun`, `class`, `interface`,
`val`, `var` or an unmatched `}`. Anything else after it, such as a `companion object`, an
`override` modifier, an annotation or a `return` statement after a local function, became part of
the function, with its lines and branches; functions nested in it were lost. Kotlin itself ends an
expression at a line break unless the expression is incomplete or the next line continues it, and
this reader does the same. It is documented next to the fixture `tests/fixtures/units/sample.kt`.
"""

from __future__ import annotations

from typing import Any

from lizard_languages.kotlin import KotlinReader, KotlinStates

# A line that ends with one of these continues on the next line.
_CONTINUES_AFTER = frozenset(
    {
        "=", ".", "?", "?:", "&&", "||", "!", ",", ":", "::", "->", "..", "..<", "@",
        "+", "-", "*", "/", "%", "==", "!=", "===", "!==", "<", ">", "<=", ">=",
        "+=", "-=", "*=", "/=", "%=", "as", "is", "in", "!in", "!is", "to", "else",
        "if", "while", "for", "when", "try", "return", "throw", "and", "or", "xor",
    }
)  # fmt: skip
# A line that starts with one of these continues the line before it.
_CONTINUES_BEFORE = frozenset(
    {
        ".", "?", "?.", "?:", "&&", "||", "::", "..", "..<", ":", "=", "->",
        "+", "-", "*", "/", "%", "==", "!=", "===", "!==", "<", ">", "<=", ">=",
        "as", "is", "in", "!in", "!is", "to", "else", "catch", "finally", "and", "or", "xor",
    }
)  # fmt: skip
_HEADERS = frozenset({"if", "for", "while"})


class _States(KotlinStates):  # type: ignore[misc] # Lizard has no type stubs
    """Kotlin's states, with an expression body that a complete line ends."""

    def __init__(self, context: Any, **options: Any) -> None:
        super().__init__(context, **options)
        self._header = False  # inside the parentheses of an `if`, `for` or `while`
        self._after_header = False  # just after them: the next line is the branch
        self._kept: tuple[int, int] | None = None  # end line and LOC after the body's last token

    def __call__(self, token: str, reader: Any = None) -> bool | None:
        done: bool | None = super().__call__(token, reader)
        if self._kept is not None:
            self._keep()
        return done

    def _keep(self) -> None:
        function = self.context.current_function
        self._kept = (int(function.end_line), int(function.nloc))

    def _expect_function_impl(self, token: str) -> None:
        super()._expect_function_impl(token)
        if token == "=":
            self._keep()

    def _end_expression_body(self, token: str) -> None:
        """End the body at its last token: Lizard has already counted the line of the token that
        ends it, which belongs to what comes next: the enclosing function, if any."""
        context = self.context
        if self._kept is not None:
            function = context.current_function
            stacked = context.stacked_functions
            enclosing = stacked[-1] if stacked else context.global_pseudo_function
            enclosing.nloc += int(function.nloc) - self._kept[1]
            function.end_line, function.nloc = self._kept
            self._kept = None
        super()._end_expression_body(token)

    def _expression_body(self, token: str) -> None:
        if self._expr_nesting == 0 and self._ends_before(token):
            self._end_expression_body(token)
            return
        self._follow_headers(token)
        super()._expression_body(token)

    def _ends_before(self, token: str) -> bool:
        """Whether `token` starts a new line after a complete expression."""
        return (
            bool(self.context.newline)
            and not self._after_header
            and self.last_token not in _CONTINUES_AFTER
            and token not in _CONTINUES_BEFORE
        )

    def _follow_headers(self, token: str) -> None:
        if self._expr_nesting == 0:
            self._after_header = False
            self._header = self._header or token in _HEADERS
        elif token == ")" and self._expr_nesting == 1 and self._header:
            self._header = False
            self._after_header = True

    def _local_class_header(self, token: str) -> None:
        if token == "{":  # the local class's body, read with these states too
            self.next(self._state_global)
            scope = self.context.current_function
            self.sub_state(_States(self.context, accessor_declaration_scope=scope))
        else:
            super()._local_class_header(token)

    def _when_cases(self, token: str) -> None:
        if token != "{":
            return

        def callback() -> None:
            self.context.add_condition(inc=-1)
            self.next(self._when_return_state)

        self.sub_state(_States(self.context, in_when_cases=True), callback)


class Reader(KotlinReader):  # type: ignore[misc] # Lizard has no type stubs
    """Lizard's Kotlin reader with the states above."""

    def __init__(self, context: Any) -> None:
        super().__init__(context)
        self.parallel_states = [_States(context)]
