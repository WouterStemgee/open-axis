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
# quotes in element text as strings, which hold a closing tag and the lines after it; in
# idiomatic.cs a verbatim string that ends in a backslash holds the comment and blank line after it.
OWN_LINE_COUNT = frozenset({"sample.tsx", "idiomatic.cs"})
AGREEING = [path for path in SOURCES if path.name not in OWN_LINE_COUNT]


@pytest.mark.parametrize("source", AGREEING, ids=[path.name for path in AGREEING])
def test_line_count_agrees_with_the_reference_extractor(source: Path) -> None:
    text = source.read_text(encoding="utf-8")
    assert (
        extract(source.name, text).loc
        == lizard.analyze_file.analyze_source_code(source.name, text).nloc
    )


def test_the_analysis_reads_the_units_of_every_fixture(git_repo: GitRepo) -> None:
    """The same numbers through the whole pipeline: scope, reader choice, cache and snapshot."""
    from open_axis.assessment.system import working_snapshot  # noqa: PLC0415
    from open_axis.core.config import load_config  # noqa: PLC0415
    from open_axis.core.model import load_model  # noqa: PLC0415

    repo = git_repo({f"src/{path.name}": path.read_text(encoding="utf-8") for path in SOURCES})
    snapshot = working_snapshot(repo, load_config(repo, environ={}), load_model())

    for source in SOURCES:
        expected = json.loads((FIXTURES / f"{source.name}.json").read_text(encoding="utf-8"))
        facts = snapshot.files[f"src/{source.name}"].facts
        assert facts is not None
        units = [{"markup": 0, **unit} for unit in expected["units"]]
        assert (facts.loc, [dataclasses.asdict(unit) for unit in facts.units]) == (
            expected["loc"],
            units,
        ), source.name


def _reported(repo: Path, capsys: pytest.CaptureFixture[str]) -> set[tuple[str, str]]:
    """The rule and unit of every maintainability finding the command line reports."""
    from open_axis.cli.cli import main  # noqa: PLC0415

    arguments = ["findings", "--model", "maintainability", "--format", "json"]
    assert main(["-C", str(repo), *arguments]) == 0
    found = json.loads(capsys.readouterr().out)
    return {(item["rule"].split("/")[1], item["location"]["unit"]) for item in found}


# Ordinary code that the reference extractor misreads, and the findings it should give.
ORDINARY = {
    "Report.kt": (
        """
class Report(private val xs: List<Int>) {
    fun total(a: Int, b: Int, c: Int): Int {
        xs.forEach { x -> log(x) }
        return a
    }
    fun other(a: Int, b: Int, c: Int): Int {
        return a
    }
}
""",
        {("unit-interfacing", "total"), ("unit-interfacing", "other")},
    ),
    "Cart.cs": (
        """
class Cart {
    int A { set { if (value < 0) throw new X(); _a = value; } }
    void Move(int a, int b, int c, int d, int e, int f, int g) { }
    int Free() {
        string? s = Get(); string? t = null; int? u = null;
        return s?.a?.b?.c?.d + t?.a?.b?.c + u;
    }
}
""",
        {("unit-interfacing", "Cart::Move")},
    ),
    "small.cpp": (
        """
static_assert(sizeof(int) < 8, "small");
int five(int a, int b, int c, int d, int e) {
    return a;
}
""",
        {("unit-interfacing", "five")},
    ),
    "Shape.php": (
        """<?php
abstract class Shape {
    abstract public function area(): float;
    public function scale(int $a, int $b, int $c, int $d, int $e): ?float {
        return null;
    }
}
""",
        {("unit-interfacing", "Shape::scale")},
    ),
    "tax.rb": (
        """
def rate(order)
  base = case order.kind
         when :food then 6
         else 21
         end
  return 0 unless order.paid?
  return 1 unless order.sent?
  return 2 unless order.open?
  return 3 if order.export? && order.free?
  base
end
""",
        {("unit-complexity", "rate")},
    ),
    "tree.py": (
        """
class Tree:
    def key(self, a, b, c):
        if a:
            return 1
        def inner(): return 1
        return inner
""",
        {("unit-interfacing", "Tree.key")},
    ),
    "Card.tsx": (
        """
export function Card({ a = 1, b = 2, c = 3, d = 4, e = 5 }) {
  return <p>{a + b + c + d + e}</p>;
}
""",
        set(),
    ),
}


@pytest.mark.parametrize("name", ORDINARY)
def test_ordinary_code_is_reported_as_the_units_it_has(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    code, expected = ORDINARY[name]

    assert _reported(git_repo({f"src/{name}": code}), capsys) == expected


def test_kotlin_the_grammar_does_not_know_keeps_its_names_and_lines() -> None:
    """What the reader rewrites for the grammar never shows: not in a name, not in a line."""
    code = (
        "class A\n@B\nprivate constructor(val open: Int) {\n"
        '    fun String.open(x: Int) = "[]"\n    fun <T> open(x: T) = open.suspend\n}\n'
    )
    units = [(unit.name, unit.start_line) for unit in extract("A.kt", code).units]

    assert units == [("open", 4), ("open", 5)]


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
