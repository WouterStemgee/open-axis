"""Extraction caches are keyed on the extractor's own code, not on the version alone (SPEC §17)."""

from __future__ import annotations

import hashlib
import json
from importlib.metadata import version
from pathlib import Path

from open_axis import __version__
from open_axis.core.cache import cache_dir, cached, source_fingerprint
from open_axis.maintainability.units import cached_extract

KOTLIN = "fun answer(): Int {\n    return 42\n}\n"


def _fingerprint(directory: Path) -> str:
    return source_fingerprint.__wrapped__(directory)


def test_the_fingerprint_follows_the_source(tmp_path: Path) -> None:
    (tmp_path / "reader.py").write_text("SIZE = 1\n")
    before = _fingerprint(tmp_path)
    assert _fingerprint(tmp_path) == before
    (tmp_path / "reader.py").write_text("SIZE = 2\n")
    assert _fingerprint(tmp_path) != before


def test_the_fingerprint_holds_the_file_names(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("X = 1\n")
    before = _fingerprint(tmp_path)
    (tmp_path / "a.py").rename(tmp_path / "b.py")
    assert _fingerprint(tmp_path) != before


def test_facts_cached_by_other_code_of_the_same_version_are_not_read() -> None:
    # Where a key of the version and Lizard's alone puts it, as a build before a fix wrote it.
    old_key = f"open-axis-{__version__}/lizard-{version('lizard')}"
    key = hashlib.sha256(f"{old_key}\0.kt\0{KOTLIN}".encode()).hexdigest()
    entry = cache_dir() / "facts" / key[:2] / f"{key}.json"
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text(json.dumps({"loc": 99, "code_lines": [], "units": []}))
    facts = cached_extract("Answer.kt", KOTLIN)

    assert facts is not None
    assert facts.loc == 3
    assert [unit.name for unit in facts.units] == ["answer"]


def test_a_tsx_file_and_a_ts_file_with_the_same_text_are_cached_apart() -> None:
    # Analysis reads both with the TypeScript reader; only the TSX file leaves out its markup.
    text = (
        "function Card() {\n  return (\n    <section>\n      <h2>Title</h2>\n"
        "    </section>\n  );\n}\n"
    )
    ts = cached_extract("card.ts", text, "source.ts")
    tsx = cached_extract("card.tsx", text, "source.ts")

    assert ts is not None
    assert tsx is not None
    assert (ts.units[0].markup, tsx.units[0].markup) == (0, 3)


def test_a_cached_value_is_computed_once_and_again_when_its_entry_is_damaged() -> None:
    computed: list[int] = []

    def compute() -> list[int]:
        computed.append(1)
        return [len(computed)]

    assert cached("numbers", ("a", "b"), compute) == [1]
    assert cached("numbers", ("a", "b"), compute) == [1]
    assert cached("numbers", ("a", "c"), compute) == [2]  # another key
    for entry in (cache_dir() / "numbers").rglob("*.json"):
        entry.write_text("{", encoding="utf-8")
    assert cached("numbers", ("a", "b"), compute) == [3]
