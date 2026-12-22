"""Unit extraction and lines of code, using Lizard as the reference extractor (ADR 0002), and
the extraction cache keyed by content hash (SPEC §17)."""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache
from importlib.metadata import version
from pathlib import Path
from typing import Any

import lizard
from lizard_languages import CLikeReader, get_reader_for

from open_axis import __version__
from open_axis.core.cache import cache_dir, source_fingerprint
from open_axis.dependencies.syntax import grammar_versions
from open_axis.maintainability import grammar_units, lizard_readers, unit_corrections

_RECEIVERS = frozenset({"self", "cls", "this"})


@dataclass(frozen=True)
class Unit:
    """A function, method or constructor with its metrics (SPEC §4, §8)."""

    name: str
    start_line: int
    end_line: int
    loc: int
    mccabe: int
    parameters: int
    markup: int = 0  # lines of code that hold only JSX markup, in TSX and JSX (SPEC §8)

    @property
    def size(self) -> int:
        """Unit size: its LOC without the lines that hold only JSX markup (SPEC §8)."""
        return self.loc - self.markup


@dataclass(frozen=True)
class SourceFacts:
    """Everything the maintainability model needs from one source file."""

    loc: int
    code_lines: frozenset[int]
    units: tuple[Unit, ...]


class _CodeLineRecorder:
    """A Lizard extension that records which lines carry code tokens.

    It runs after Lizard's own comment, preprocessor and line counters, so the lines it records
    are exactly the lines Lizard counts as lines of code.
    """

    def __init__(self) -> None:
        self.lines: set[int] = set()

    def __call__(self, tokens: Iterator[str], reader: Any) -> Iterator[str]:
        for token in tokens:
            if token != "\n" and not token.isspace():
                last = int(reader.context.current_line)
                self.lines.update(range(last - token.count("\n"), last + 1))
            yield token


class _Builder(lizard.FileInfoBuilder):  # type: ignore[misc] # Lizard has no type stubs
    """Lizard's file builder, also remembering lines Lizard takes back out of its line count.

    Lizard decides that some tokens are not code only after counting them (for example Python
    docstrings and standalone triple-quoted strings) and then subtracts their lines.
    """

    def __init__(self, path: str) -> None:
        super().__init__(path)
        self.uncounted: set[int] = set()

    def add_nloc(self, count: int) -> None:
        if count < 0:
            last = int(self.current_line)
            self.uncounted.update(range(last + count + 1, last + 1))
        super().add_nloc(count)


def extract(path: str, text: str, reader_path: str | None = None) -> SourceFacts:
    """Extract units and code lines from a file's text. Never executes the code.

    ``reader_path`` picks the reference extractor's language reader by a representative file name
    when the real extension is one it does not know (for example ``.mts``).
    """
    style = Path(reader_path or path).suffix.lower()
    lines, functions = _read(path, text, reader_path or path)
    if style in grammar_units.LANGUAGES:
        units = [_grammar_unit(scope, lines) for scope in grammar_units.read(style, text)]
    else:
        units = [_unit(function, _qualified(function, style)) for function in functions]
    jsx = Path(path).suffix.lower() in unit_corrections.JSX
    units = unit_corrections.corrected(units, unit_corrections.Source(text, style, lines, jsx))
    return SourceFacts(
        loc=len(lines), code_lines=lines, units=tuple(sorted(units, key=_unit_order))
    )


def _read(path: str, text: str, reader_path: str) -> tuple[frozenset[int], list[Any]]:
    """A file's lines of code and its functions, as the reference extractor reads them."""
    recorder = _CodeLineRecorder()
    builder = _Builder(path)
    reader = get_reader_for(reader_path) or CLikeReader
    reader = lizard_readers.OWN.get(reader, reader)(builder)
    tokens = reader.generate_tokens(text)
    for processor in lizard.get_extensions([recorder]):
        tokens = processor(tokens, reader)
    for _ in reader(tokens, reader):
        pass
    return frozenset(recorder.lines - builder.uncounted), builder.fileinfo.function_list


def _unit_order(unit: Unit) -> tuple[int, str]:
    return (unit.start_line, unit.name)


def _unit(function: Any, name: str) -> Unit:
    return Unit(
        name=name,
        start_line=int(function.start_line),
        end_line=int(function.end_line),
        loc=int(function.nloc),
        mccabe=int(function.cyclomatic_complexity),
        parameters=_parameter_count(list(function.parameters), int(function.parameter_count)),
    )


def _grammar_unit(scope: grammar_units.Scope, code_lines: frozenset[int]) -> Unit:
    return Unit(
        name=scope.qualified,
        start_line=scope.start_line,
        end_line=scope.end_line,
        loc=len(scope.own_lines() & code_lines),
        mccabe=scope.decisions + 1,
        parameters=scope.parameters,
    )


_IDENTIFIER = re.compile(r"[A-Za-z_]\w*")


def _qualified(function: Any, style: str) -> str:
    """The unit's name, qualified with its receiver type where Lizard leaves it out."""
    name = str(function.name)
    receiver = _go_receiver(str(function.long_name)) if style == ".go" else None
    return f"{receiver}.{name}" if receiver else name


def _go_receiver(long_name: str) -> str | None:
    """The receiver type of a Go method from Lizard's long name, such as ``(r *Repo[T])Save``."""
    if not long_name.startswith("(") or ")" not in long_name:
        return None
    inner = re.sub(r"\[.*?\]", "", long_name[1 : long_name.index(")")])
    identifiers = _IDENTIFIER.findall(inner)
    return identifiers[-1] if identifiers else None


def _parameter_count(names: list[str], count: int) -> int:
    """Drop a leading receiver parameter (SPEC §8)."""
    if not names:
        return count
    first = names[0].replace("&", " ").replace("mut ", " ").strip()
    return count - 1 if first in _RECEIVERS else count


@cache
def _extractor() -> str:
    # The extractor is this subpackage's code: a change to it, released or not, starts a new cache.
    code = source_fingerprint(Path(__file__).parent)
    return f"open-axis-{__version__}/{code}/lizard-{version('lizard')}/{grammar_versions()}"


def cached_extract(path: str, text: str, reader_path: str | None = None) -> SourceFacts | None:
    """Extract facts, reusing an earlier result for identical content and file type. ``None``
    when the extractor cannot read the file: it costs that file only (SPEC §16.4)."""
    suffixes = f"{Path(path).suffix.lower()}\0{Path(reader_path or path).suffix.lower()}"
    key = hashlib.sha256(f"{_extractor()}\0{suffixes}\0{text}".encode()).hexdigest()
    entry = cache_dir() / "facts" / key[:2] / f"{key}.json"
    cached = _load(entry)
    if cached is not None:
        return cached
    try:
        facts = extract(path, text, reader_path)
    except Exception:  # a third-party parser on untrusted text, for example nested too deeply
        return None
    _store(entry, facts)
    return facts


def _load(entry: Path) -> SourceFacts | None:
    try:
        data = json.loads(entry.read_text(encoding="utf-8"))
        units = tuple(Unit(**unit) for unit in data["units"])
        return SourceFacts(loc=data["loc"], code_lines=frozenset(data["code_lines"]), units=units)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _store(entry: Path, facts: SourceFacts) -> None:
    data = {
        "loc": facts.loc,
        "code_lines": sorted(facts.code_lines),
        "units": [unit.__dict__ for unit in facts.units],
    }
    try:
        entry.parent.mkdir(parents=True, exist_ok=True)
        temporary = entry.with_suffix(f".{os.getpid()}.tmp")
        temporary.write_text(json.dumps(data), encoding="utf-8")
        temporary.replace(entry)
    except OSError:
        return  # a cache that cannot be written is only slower, never wrong
