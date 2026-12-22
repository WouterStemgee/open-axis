"""Duplication detection (SPEC §9.1.3)."""

from __future__ import annotations

import json

import pytest

from conftest import GitRepo
from open_axis.cli.cli import main
from open_axis.maintainability.duplication import CodeLines, comparable_lines, detect
from open_axis.sources.languages import language_named

BLOCK = [f"value_{index} = compute({index})" for index in range(8)]


def _file(path: str, lines: list[str], start: int = 1) -> CodeLines:
    return CodeLines(path, tuple((start + offset, text) for offset, text in enumerate(lines)))


def test_identical_blocks_in_two_files_form_one_clone_class() -> None:
    result = detect([_file("a.py", BLOCK), _file("b.py", BLOCK)])

    assert len(result.classes) == 1
    clone = result.classes[0]
    assert clone.occurrences == 2
    assert clone.loc == 8
    assert clone.redundant_loc == 8
    assert result.redundant_lines == {"b.py": set(range(1, 9))}


def test_three_occurrences_make_twice_the_block_redundant() -> None:
    result = detect([_file(name, BLOCK) for name in ("a.py", "b.py", "c.py")])

    assert result.redundant_loc == 16
    assert result.classes[0].occurrences == 3


def test_blocks_shorter_than_six_lines_are_not_clones() -> None:
    assert detect([_file("a.py", BLOCK[:5]), _file("b.py", BLOCK[:5])]).classes == []


def test_runs_of_brackets_are_not_clones() -> None:
    brackets = ["}", ")", "}", "]", "}", ")", "}"]
    assert detect([_file("a.js", brackets), _file("b.js", brackets)]).classes == []


def test_overlapping_repetition_in_one_file_is_not_a_clone() -> None:
    repeated = ["x = x + 1"] * 7
    assert detect([_file("a.py", repeated)]).classes == []


def test_clone_within_one_file_is_marked_same_file() -> None:
    lines = [*BLOCK, "separator = True", *BLOCK]
    clone = detect([_file("a.py", lines)]).classes[0]
    assert clone.same_file
    assert clone.redundant_loc == 8


def test_comparable_lines_strip_whitespace_and_skip_imports() -> None:
    text = ["import os", "  x = 1  ", "", "y = 2"]
    lines = comparable_lines("a.py", text, {1, 2, 4}, "import |from ")
    assert lines.lines == ((2, "x = 1"), (4, "y = 2"))


def test_multi_line_import_blocks_are_not_compared() -> None:
    go = [
        "package x",
        "import (",
        '"fmt"',
        '"os"',
        '"io"',
        '"strings"',
        '"bytes"',
        '"errors"',
        ")",
        "func f() {}",
    ]
    lines = comparable_lines("a.go", go, range(1, len(go) + 1), "import |package ")
    assert lines.lines == ((10, "func f() {}"),)


_TAIL = "".join(f"            total += Rate({index});\n" for index in range(8))
_KR_CSHARP = (
    "namespace Shop {{\n    public class {name} {{\n        public int Sum() {{\n"
    "            using (var db = Open()) {{\n{tail}            }}\n        }}\n    }}\n}}\n"
)
_ROUTES = "".join(f"const {name} = require('{name}');\n" for name in "abcdefg")


@pytest.mark.parametrize(
    ("files", "redundant"),
    [
        # The method line, the `using` statement, 8 lines of the block and 3 closing brackets: a
        # window with the fourth has too few lines with a letter or digit.
        (
            {f"{name}.cs": _KR_CSHARP.format(name=name, tail=_TAIL) for name in ("Tax", "Fee")},
            [13],
        ),
        ({f"{name}.js": f"{_ROUTES}\n{name}(a, b);\n" for name in ("users", "orders")}, []),
        # The function line, 8 lines of the block and 2 closing brackets.
        (
            {
                f"src/{name}.rs": f"mod {name} {{\n    fn run() {{\n{_TAIL}    }}\n}}\n"
                for name in ("one", "two")
            },
            [11],
        ),
    ],
    ids=["csharp-braces-on-the-same-line", "require-lines", "rust-inline-modules"],
)
def test_only_import_lines_are_left_out(
    files: dict[str, str],
    redundant: list[int],
    git_repo: GitRepo,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Through `open-axis findings`: a body that a namespace, `using` or `mod` line opens is
    compared, and lines that only bind a `require` are not."""
    repo = git_repo(files)

    asked = ["findings", "--property", "duplication", "--format", "json"]
    assert main(["-C", str(repo), *asked]) == 0
    found = json.loads(capsys.readouterr().out)

    assert [finding["measure"]["value"] for finding in found] == redundant


@pytest.mark.parametrize(
    ("line", "is_import"),
    [
        ("using Shop.Core;", True),
        ("global using static Shop.Core.Rates;", True),
        ("using Lines = System.Collections.Generic.List<int>;", True),
        ("using Point = (int X, int Y);", True),
        ("using (var db = Open())", False),
        ("using var db = Open();", False),
        ("using Dictionary<string, int> map = Open();", False),
    ],
)
def test_csharp_using_directives_and_statements(line: str, is_import: bool) -> None:
    csharp = language_named("csharp")
    assert csharp is not None
    assert comparable_lines("a.cs", [line], {1}, csharp.imports).lines == (
        () if is_import else ((1, line),)
    )
