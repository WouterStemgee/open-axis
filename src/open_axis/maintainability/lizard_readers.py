"""The reference extractor's readers with the corrections Open Axis makes to them (ADR 0036).

- **C and C++ parameters.** Lizard lets any closing bracket of a parameter list close any opening
  one and keeps what is left for the next list. After a `<` that is a comparison
  (`static_assert(sizeof(int) < 8, "small")`) or a `>>` that closes two template lists, every
  later function in the file had 0 parameters.
- **JavaScript and TypeScript defaults.** Lizard counts a default value (`function f(a = 1)`,
  `const { a = 1 } = b`) as a decision point. SPEC §8 does not, so it adds nothing here.
- **C# strings.** Lizard reads a verbatim or raw string (`@"C:\\temp\\"`) as an ordinary one, so
  its last backslash escaped the closing quote and the string ran on over the code after it.
- **C#, Kotlin, PHP and Ruby** get their units from `grammar_units`; Lizard only counts their
  lines of code. For Python it also finds the docstrings, so that reader stays whole.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

from lizard_languages.clike import CLikeNestingStackStates, CLikeReader, CppRValueRefStates
from lizard_languages.clike_states import CLikeStates
from lizard_languages.csharp import CSharpReader
from lizard_languages.javascript import JavaScriptReader
from lizard_languages.kotlin import KotlinReader
from lizard_languages.php import PHPReader
from lizard_languages.ruby import RubyReader
from lizard_languages.tsx import TSXReader
from lizard_languages.typescript import TypeScriptReader
from lizard_languages.typescript_states import TypeScriptStates

from open_axis.maintainability import tsx_reader

# Lizard has no type stubs, so its readers and states are `Any` to mypy.


class _CStates(CLikeStates):  # type: ignore[misc] # no stubs
    """C and C++ states in which a bracket of a parameter list closes only its own kind."""

    def _state_dec(self, token: str) -> None:
        if token == ")":
            while self._in_template():  # its `<` was a comparison
                self.bracket_stack.pop()
        for part in (">", ">") if token == ">>" else (token,):
            if part != ">" or self._in_template():
                super()._state_dec(part)

    def _in_template(self) -> bool:
        return bool(self.bracket_stack) and self.bracket_stack[-1] == "<"


class _ScriptStates(TypeScriptStates):  # type: ignore[misc] # no stubs
    """JavaScript and TypeScript states for which a default value is not a decision point."""

    def _read_binding_candidate(
        self, closing: str, callback: Callable[[Any], None] | None = None, **options: Any
    ) -> Any:
        def without_defaults(summary: Any) -> None:
            summary = summary._replace(defaults=0, confirmed_defaults=0)
            if callback:
                callback(summary)
            else:
                self._pending_bindings = summary

        return super()._read_binding_candidate(closing, without_defaults, **options)

    def _read_parameter_binding(self, token: str) -> Any:
        event = super()._read_parameter_binding(token)
        if event.initializer_started:
            self.context.add_condition(-1)
        return event

    def _abandon_function(self) -> None:
        # Lizard takes the defaults it counted off again when a signature proves an expression.
        defaults = self._parameter_bindings.defaults
        super()._abandon_function()
        self.context.add_condition(defaults)


# A verbatim (`@"..."`) or raw (`"""..."""`) string, either of them interpolated or not.
_CSHARP_STRINGS = r'|\$?@\$?"(?:[^"]|"")*"|\$*(?P<quotes>"{3,}).*?(?P=quotes)'


class _CSharp(CSharpReader):  # type: ignore[misc] # no stubs
    @staticmethod
    def generate_tokens(source: str, addition: str = "", token_class: Any = None) -> Iterator[str]:
        # CSharpReader's own drops `addition`; all it adds itself is a token for `??`.
        tokens: Iterator[str] = CLikeReader.generate_tokens(
            source, _CSHARP_STRINGS + addition, token_class
        )
        return tokens


def _with_states(base: Any, *states: Any) -> Any:
    """`base` finding units with `states` instead of its own; without any, it finds none."""

    class Reader(base):  # type: ignore[misc] # no stubs
        def __init__(self, context: Any) -> None:
            super().__init__(context)
            self.parallel_states = [state(context) for state in states]

    return Reader


OWN: dict[Any, Any] = {
    CLikeReader: _with_states(CLikeReader, _CStates, CLikeNestingStackStates, CppRValueRefStates),
    CSharpReader: _with_states(_CSharp),
    JavaScriptReader: _with_states(JavaScriptReader, _ScriptStates),
    KotlinReader: _with_states(KotlinReader),
    PHPReader: _with_states(PHPReader),
    RubyReader: _with_states(RubyReader),
    TSXReader: _with_states(tsx_reader.Reader, _ScriptStates),
    TypeScriptReader: _with_states(TypeScriptReader, _ScriptStates),
}
