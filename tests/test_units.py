"""Unit extraction against the normative fixtures in tests/fixtures/units (SPEC §8, §19)."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import lizard
import pytest

from conftest import GitRepo
from open_axis.maintainability.maintainability import LocatedUnit, risk_profile
from open_axis.maintainability.units import Unit, extract

FIXTURES = Path(__file__).parent / "fixtures" / "units"
SOURCES = sorted(path for path in FIXTURES.iterdir() if path.suffix != ".json")


@pytest.mark.parametrize("source", SOURCES, ids=[path.name for path in SOURCES])
def test_units_match_the_fixture(source: Path) -> None:
    expected = json.loads((FIXTURES / f"{source.name}.json").read_text(encoding="utf-8"))
    facts = extract(source.name, source.read_text(encoding="utf-8"))

    assert facts.loc == expected["loc"]
    # `markup` (JSX markup lines, SPEC §8) is left out of a fixture outside TSX and JSX: it is 0.
    units = [{"markup": 0, **unit} for unit in expected["units"]]
    assert [dataclasses.asdict(unit) for unit in facts.units] == units


# Where Open Axis reads a file differently from Lizard, on purpose: in sample.tsx Lizard reads the
# quotes in element text as strings, which hold a closing tag and the lines after it.
OWN_LINE_COUNT = frozenset({"sample.tsx"})
AGREEING = [path for path in SOURCES if path.name not in OWN_LINE_COUNT]


@pytest.mark.parametrize("source", AGREEING, ids=[path.name for path in AGREEING])
def test_line_count_agrees_with_the_reference_extractor(source: Path) -> None:
    text = source.read_text(encoding="utf-8")
    assert (
        extract(source.name, text).loc
        == lizard.analyze_file.analyze_source_code(source.name, text).nloc
    )


def test_python_receivers_are_not_parameters() -> None:
    facts = extract(
        "a.py",
        "class A:\n"
        "    def m(self, x):\n        return x\n\n"
        "    @classmethod\n    def c(cls):\n        return cls\n",
    )
    assert [(unit.name, unit.parameters) for unit in facts.units] == [("A.m", 1), ("A.c", 0)]


def test_docstrings_are_not_lines_of_code() -> None:
    facts = extract("a.py", '"""Module."""\n\ndef f():\n    """Doc."""\n    return 1\n')
    assert facts.code_lines == frozenset({3, 5})


def test_nested_units_are_separate() -> None:
    text = (
        "function outer(a) {\n"
        "  function inner(b) {\n    if (b) { return 1; }\n    return 2;\n  }\n"
        "  return inner(a);\n}\n"
    )
    names = [unit.name for unit in extract("a.js", text).units]
    assert names == ["outer", "inner"]


def test_go_methods_are_qualified_with_their_receiver() -> None:
    text = "package x\nfunc (r *Repo) Save() {}\nfunc (Repo) Load() {}\nfunc (s Set[T]) Add() {}\n"
    assert [unit.name for unit in extract("a.go", text).units] == [
        "Repo.Save",
        "Repo.Load",
        "Set.Add",
    ]


def test_reader_follows_the_language_not_the_extension() -> None:
    text = "export const f = (a: number) => a > 1 ? 1 : 2;\n"
    assert [unit.name for unit in extract("a.mts", text, "source.ts").units] == ["f"]


def test_php_parameters_are_the_declared_variables() -> None:
    """A default value neither swallows the next parameter nor adds the `$` text it quotes."""
    code = "<?php\nfunction f($text = '$name', $b = \"{$x}\", int ...$rest) {\n  return 1;\n}\n"
    assert [unit.parameters for unit in extract("a.php", code).units] == [3]


def test_scala_methods_end_at_their_own_brace() -> None:
    """Braces in strings, character literals and (nested) block comments do not count, and a
    nested method's lines are not the enclosing method's, except the line it starts on."""
    code = (
        "object A {\n"
        "  def outer(x: Int): Int = {\n"
        "    def inner(y: Int): Int = {\n"
        "      y * 2\n"
        "    }\n"
        '    val s = """\n'
        "      }\n"
        '    """\n'
        "    val c = '}'\n"
        "    inner(x) + 1\n"
        "  }\n"
        "\n"
        "  def next(z: Int): Int = {\n"
        "    z\n"
        "  }\n"
        "}\n"
    )
    units = {unit.name: unit for unit in extract("A.scala", code).units}
    assert (units["outer"].end_line, units["outer"].loc) == (11, 8)
    assert (units["inner"].start_line, units["inner"].end_line, units["inner"].loc) == (3, 5, 3)
    assert (units["next"].start_line, units["next"].end_line) == (13, 15)


@pytest.mark.parametrize(
    ("signature", "count"),
    [
        ("function f($a = <<<'EOT'\nhello $name\nEOT, $b = 1)", 2),  # nowdoc text is not code
        ("function g($é, $b,)", 2),  # non-ASCII names; a trailing comma
        ("function h(array $o = ['a' => 1, 'b' => 2], ?int ...$rest)", 2),
        ("function k()", 0),
    ],
)
def test_php_parameter_lists(signature: str, count: int) -> None:
    code = f"<?php\n{signature} {{\n  return 1;\n}}\n"

    assert [unit.parameters for unit in extract("a.php", code).units] == [count]


def test_scala_expression_bodies_end_before_the_next_definition() -> None:
    code = (
        "object A {\n"
        "  def f(c: Boolean): Int = if (c) {\n"
        "    1\n"
        "  } else {\n"
        "    2\n"
        "  }\n"
        "\n"
        "  def p(x: Int) {\n"
        "    println(x)\n"
        "  }\n"
        "  def m(x: Int) = x match {\n"
        '    case 1 => "a"\n'
        '    case _ => "b"\n'
        "  }\n"
        "  def h(f: Int => Int): Int => Int = { y =>\n"
        "    f(y)\n"
        "  }\n"
        "}\n"
    )
    ends = {unit.name: (unit.start_line, unit.end_line) for unit in extract("A.scala", code).units}

    assert ends == {"f": (2, 6), "p": (8, 10), "m": (11, 14), "h": (15, 17)}


def test_kotlin_expression_bodies_continue_on_lines_that_continue_them() -> None:
    code = (
        "class A {\n"
        "    fun elvis(x: String?) = x\n"
        "        ?.trim()\n"
        '        ?: "none"\n'
        '    @Deprecated("old")\n'
        "    fun both(a: Boolean, b: Boolean) = a &&\n"
        "        b\n"
        "    private val size = 1\n"
        "    fun local(): Int {\n"
        "        class Box(val v: Int) {\n"
        '            override fun toString() = "Box"\n'
        "            fun twice() = v * 2\n"
        "        }\n"
        "        return Box(size).twice()\n"
        "    }\n"
        "    fun guarded(x: Int) = try {\n"
        "        x / size\n"
        "    } catch (e: ArithmeticException) {\n"
        "        0\n"
        "    }\n"
        "}\n"
    )
    ends = {unit.name: (unit.start_line, unit.end_line) for unit in extract("A.kt", code).units}

    assert ends == {
        "elvis": (2, 4),
        "both": (6, 7),
        "local": (9, 15),
        "toString": (11, 11),
        "twice": (12, 12),
        "guarded": (16, 20),
    }


def test_an_apostrophe_in_jsx_text_does_not_fold_the_rest_of_the_file_into_one_unit() -> None:
    code = (
        "function Privacy() {\n"
        "  return (\n"
        "    <ul>\n"
        "      <li>each row's shape</li>\n"
        "      <li>your accounts' settings</li>\n"
        "      <li>the demo's account</li>\n"
        "    </ul>\n"
        "  );\n"
        "}\n"
        "\n"
        "function Short() {\n"
        "  return <p>don't</p>;\n"
        "}\n"
        "\n"
        "function After(x: number) {\n"
        "  if (x > 1) {\n"
        "    return <b>won't</b>;\n"
        "  }\n"
        "  return x;\n"
        "}\n"
    )
    units = {
        unit.name: (unit.start_line, unit.end_line, unit.mccabe)
        for unit in extract("a.tsx", code).units
    }

    assert units == {"Privacy": (1, 9, 1), "Short": (11, 13, 1), "After": (15, 20, 2)}


COMPONENT = (
    "export function Card({ title, items }) {\n"
    "  return (\n"
    '    <section className="card">\n'
    "      <h2>{title}</h2>\n"
    "      <p>{items.length}</p>\n"
    "      <p>{items.length > 0 ? 'some' : 'none'}</p>\n"
    "    </section>\n"
    "  );\n"
    "}\n"
)


# Analysis reads a TSX file with the TypeScript reader and a JSX file with the JavaScript one
# (`source.ts`, `source.js`); they count the markup lines the JSX reader leaves out.
@pytest.mark.parametrize(
    ("name", "reader", "expected"),
    [
        ("a.tsx", None, (8, 3, 5)),
        ("a.jsx", None, (8, 3, 5)),
        ("a.tsx", "source.ts", (9, 4, 5)),
        ("a.jsx", "source.js", (9, 4, 5)),
    ],
)
def test_unit_size_leaves_out_lines_that_hold_only_jsx_markup(
    name: str, reader: str | None, expected: tuple[int, int, int]
) -> None:
    (unit,) = extract(name, COMPONENT, reader).units

    assert (unit.loc, unit.markup, unit.size) == expected


@pytest.mark.parametrize("name", ["markup.tsx", "logic.tsx"])
def test_unit_size_does_not_depend_on_the_reader_that_counted_the_lines(name: str) -> None:
    text = (FIXTURES / name).read_text(encoding="utf-8")

    def sizes(reader: str | None) -> dict[str, int]:
        units = extract(name, text, reader).units
        return {unit.name: unit.size for unit in units if unit.name != "(anonymous)"}

    assert sizes("source.ts") == sizes(None)


def test_unit_size_is_the_unit_loc_outside_tsx_and_jsx() -> None:
    (unit,) = extract("a.js", COMPONENT).units

    assert (unit.markup, unit.size) == (0, unit.loc)


def test_markup_moves_a_unit_into_a_lower_size_category_but_keeps_its_weight() -> None:
    # HoldingCard in markup.tsx: 31 LOC, 27 of them markup only (ADR 0029).
    card = Unit("HoldingCard", 7, 45, loc=31, mccabe=11, parameters=1, markup=27)
    units = [LocatedUnit("markup.tsx", "typescript", card)]

    size = risk_profile(units, "unit_size", (15, 30, 60), 62)
    complexity = risk_profile(units, "unit_complexity", (5, 10, 25), 62)

    assert size == {"moderate": 0.0, "high": 0.0, "very_high": 0.0}
    assert complexity == {"moderate": 0.0, "high": 50.0, "very_high": 0.0}


def test_the_analysis_reads_tsx_and_jsx_with_their_own_reader(git_repo: GitRepo) -> None:
    from open_axis.assessment.system import working_snapshot  # noqa: PLC0415
    from open_axis.core.config import load_config  # noqa: PLC0415
    from open_axis.core.model import load_model  # noqa: PLC0415

    sample = (FIXTURES / "sample.tsx").read_text(encoding="utf-8")
    repo = git_repo({"src/sample.tsx": sample, "src/sample.jsx": sample})
    config = load_config(repo, environ={})
    snapshot = working_snapshot(repo, config, load_model())

    for path in ("src/sample.tsx", "src/sample.jsx"):
        facts = snapshot.files[path].facts
        assert facts is not None
        assert facts == extract(path, sample)
