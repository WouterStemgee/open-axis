"""Change-check scenarios in real git repositories (SPEC §7, §11)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from conftest import GitRepo, commit, git, write
from open_axis.assessment.change import CheckResult, detect_change, run_check
from open_axis.core.config import load_config
from open_axis.core.git import BaseRefError
from open_axis.core.model import load_model

SIMPLE = "def small(a):\n    return a + 1\n"
COMPLEX_BODY = """
def complicated(a, b, c, d, e):
    total = 0
    if a > 1:
        total += 1
    elif a < 0:
        total -= 1
    if b and c or d:
        total += 2
    for i in range(e):
        if i % 2:
            total += i
        elif i % 3:
            total -= i
    return total
"""
BLOCK = "".join(f"    value_{index} = compute({index})\n" for index in range(8))


def _check(repo: Path, *, staged: bool = False, base: str | None = "main") -> CheckResult:
    config = load_config(repo, environ={})
    change = detect_change(repo, base, staged=staged)
    return run_check(repo, config, load_model(), change)


def _summary(result: CheckResult) -> list[tuple[str, str, str | None]]:
    return [
        (finding.rule, finding.location.unit or finding.location.path, finding.change)
        for finding in result.findings
    ]


def test_clean_change_has_no_findings(git_repo: GitRepo) -> None:
    repo = git_repo({"app.py": SIMPLE})
    write(repo, {"app.py": SIMPLE + "\n\ndef other(x):\n    return x * 2\n"})

    result = _check(repo)

    assert result.findings == []
    assert result.verdicts[0].status == "achieved"
    assert not result.failed


def test_new_complex_unit_is_introduced_and_fails(git_repo: GitRepo) -> None:
    repo = git_repo({"app.py": SIMPLE})
    write(repo, {"app.py": SIMPLE + COMPLEX_BODY})

    result = _check(repo)

    assert ("maintainability/unit-complexity", "complicated", "introduced") in _summary(result)
    assert ("maintainability/unit-interfacing", "complicated", "introduced") in _summary(result)
    assert result.verdicts[0].status == "worsened"
    assert result.failed


def test_existing_debt_in_untouched_units_is_not_reported(git_repo: GitRepo) -> None:
    repo = git_repo({"app.py": SIMPLE + COMPLEX_BODY})
    write(repo, {"app.py": "def small(a):\n    return a + 2\n" + COMPLEX_BODY})

    result = _check(repo)

    assert result.findings == []


def test_growing_an_existing_unit_into_a_higher_category_is_worsened(git_repo: GitRepo) -> None:
    before = "def grow(a, b, c):\n    return a\n"
    repo = git_repo({"app.py": before})
    write(repo, {"app.py": "def grow(a, b, c, d, e):\n    return a\n"})

    result = _check(repo)

    assert _summary(result) == [("maintainability/unit-interfacing", "grow", "worsened")]
    assert result.findings[0].measure is not None
    assert result.findings[0].measure.base_value == 3


def test_simplifying_a_unit_is_reported_as_fixed(git_repo: GitRepo) -> None:
    repo = git_repo({"app.py": "def shrink(a, b, c, d, e):\n    return a\n"})
    write(repo, {"app.py": "def shrink(a):\n    return a\n"})

    result = _check(repo)

    assert result.findings == []
    assert [(finding.rule, finding.change) for finding in result.resolved] == [
        ("maintainability/unit-interfacing", "fixed")
    ]


def test_an_improved_unit_reports_its_new_value(git_repo: GitRepo) -> None:
    repo = git_repo({"app.py": "def shrink(a, b, c, d, e, f, g):\n    return a\n"})
    write(repo, {"app.py": "def shrink(a, b, c):\n    return a\n"})

    result = _check(repo)

    [improved] = result.resolved
    assert (improved.rule, improved.change, improved.risk) == (
        "maintainability/unit-interfacing",
        "improved",
        "moderate",
    )
    assert improved.measure is not None
    assert (improved.measure.value, improved.measure.base_value) == (3, 7)


def test_copying_a_block_introduces_duplication(git_repo: GitRepo) -> None:
    repo = git_repo({"a.py": f"def first():\n{BLOCK}    return 1\n"})
    write(repo, {"b.py": f"def second():\n{BLOCK}    return 2\n"})

    result = _check(repo)

    duplication = [
        finding for finding in result.findings if finding.rule == "maintainability/duplication"
    ]
    assert len(duplication) == 1
    assert duplication[0].change == "introduced"


def test_existing_duplication_is_not_reported_again(git_repo: GitRepo) -> None:
    files = {
        "a.py": f"def first():\n{BLOCK}    return 1\n",
        "b.py": f"def second():\n{BLOCK}    return 2\n",
    }
    repo = git_repo(files)
    write(repo, {"a.py": files["a.py"] + "\n\ndef extra():\n    return 0\n"})

    assert _check(repo).findings == []


def test_test_code_is_not_judged(git_repo: GitRepo) -> None:
    repo = git_repo({"app.py": SIMPLE})
    write(repo, {"tests/test_app.py": COMPLEX_BODY})

    result = _check(repo)

    assert result.findings == []
    assert result.verdicts[0].status == "unknown"


def test_staged_mode_ignores_unstaged_edits(git_repo: GitRepo) -> None:
    repo = git_repo({"app.py": SIMPLE})
    write(repo, {"app.py": SIMPLE + COMPLEX_BODY})

    assert _check(repo, staged=True).findings == []
    git(repo, "add", "app.py")
    assert _check(repo, staged=True).findings != []


def test_committed_changes_on_a_branch_are_judged(git_repo: GitRepo) -> None:
    repo = git_repo({"app.py": SIMPLE})
    git(repo, "switch", "-q", "-c", "feature")
    write(repo, {"app.py": SIMPLE + COMPLEX_BODY})
    commit(repo)

    assert _check(repo).findings != []


def test_repository_without_base_treats_everything_as_new(tmp_path: Path) -> None:
    repo = tmp_path / "fresh"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    write(repo, {"app.py": COMPLEX_BODY})

    result = _check(repo, base=None)

    assert result.change.base is None
    assert {finding.change for finding in result.findings} == {"introduced"}


def test_deleting_lines_inside_a_unit_marks_it_changed(git_repo: GitRepo) -> None:
    long_unit = (
        "def long_one(a, b, c):\n"
        + "".join(f"    a = a + {index}\n" for index in range(20))
        + "    return a\n"
    )
    repo = git_repo({"app.py": long_unit})
    shorter = long_unit.replace("    a = a + 5\n", "")
    write(repo, {"app.py": shorter})

    change = detect_change(repo, "main", staged=False)

    assert change.touches("app.py", 1, 21)


HEAVY_LIGHT = """class Heavy:
    def process(self, a, b, c, d):
        if a and b:
            return 1
        if c or d:
            return 2
        for i in range(a):
            if i % 2:
                return 3
            elif i % 3:
                return 4
        return 0


class Light:
    def process(self, a):
        return a
"""


def test_same_named_methods_in_different_classes_are_not_paired(git_repo: GitRepo) -> None:
    repo = git_repo({"app.py": HEAVY_LIGHT})
    shifted = "".join(f"CONSTANT_{index} = {index}\n" for index in range(20)) + HEAVY_LIGHT
    write(
        repo,
        {
            "app.py": shifted.replace(
                "        return 0", "        # still the same\n        return 0"
            )
        },
    )

    result = _check(repo)

    assert result.findings == []
    assert result.resolved == []


def test_colour_configuration_does_not_hide_findings(git_repo: GitRepo) -> None:
    repo = git_repo({"app.py": "def grow(a, b, c):\n    return a\n"})
    git(repo, "config", "color.ui", "always")
    write(repo, {"app.py": "def grow(a, b, c, d, e):\n    return a\n"})

    assert [finding.change for finding in _check(repo).findings] == ["worsened"]


def test_another_copy_of_an_existing_clone_is_worsened(git_repo: GitRepo) -> None:
    files = {
        "a.py": f"def first():\n{BLOCK}    return 1\n",
        "b.py": f"def second():\n{BLOCK}    return 2\n",
    }
    repo = git_repo(files)
    write(repo, {"c.py": f"def third():\n{BLOCK}    return 3\n"})

    duplication = [f for f in _check(repo).findings if f.rule == "maintainability/duplication"]

    assert [finding.change for finding in duplication] == ["worsened"]
    assert duplication[0].measure is not None
    assert duplication[0].measure.base_value == 8


def test_untracked_rename_is_a_rename(git_repo: GitRepo) -> None:
    repo = git_repo({"svc.py": SIMPLE + COMPLEX_BODY})
    (repo / "svc.py").rename(repo / "service.py")

    result = _check(repo)

    assert [(item.status, item.path, item.base_path) for item in result.change.files] == [
        ("renamed", "service.py", "svc.py")
    ]
    assert result.findings == []
    assert result.resolved == []


DIFFERENT_COMPLEX = """
def complicated(items, limit, scale, offset, mode):
    found = []
    while items and len(found) < limit:
        head = items.pop()
        if head is None:
            continue
        if mode == "up" and head > offset:
            found.append(head * scale)
        elif mode == "down" or head < 0:
            found.append(head - offset)
        else:
            break
    return found
"""


def test_a_unit_moved_to_another_file_is_not_new(git_repo: GitRepo) -> None:
    repo = git_repo({"app.py": SIMPLE + COMPLEX_BODY})
    write(repo, {"app.py": SIMPLE, "helpers.py": COMPLEX_BODY.lstrip("\n")})

    result = _check(repo)

    assert [item.status for item in result.change.files] == ["modified", "added"]
    assert result.findings == []
    assert result.resolved == []
    assert {(item.rule, item.change) for item in result.unchanged} == {
        ("maintainability/unit-complexity", "unchanged"),
        ("maintainability/unit-interfacing", "unchanged"),
    }
    assert not result.failed


def test_a_moved_unit_that_grew_is_worsened(git_repo: GitRepo) -> None:
    repo = git_repo({"app.py": SIMPLE + COMPLEX_BODY})
    grown = COMPLEX_BODY.replace(
        "    return total\n",
        "    if a and b and c and d:\n        total *= 2\n    return total\n",
    )
    write(repo, {"app.py": SIMPLE, "helpers.py": grown.lstrip("\n")})

    result = _check(repo)

    assert ("maintainability/unit-complexity", "complicated", "worsened") in _summary(result)
    assert result.resolved == []


def test_a_unit_renamed_while_moving_is_not_new(git_repo: GitRepo) -> None:
    repo = git_repo({"app.py": SIMPLE + COMPLEX_BODY})
    renamed = COMPLEX_BODY.replace("def complicated(", "def calculate(").lstrip("\n")
    write(repo, {"app.py": SIMPLE, "helpers.py": renamed})

    result = _check(repo)

    assert result.findings == []
    assert result.resolved == []


def test_large_changes_pair_moved_units_by_name_only() -> None:
    from open_axis.maintainability.maintainability_change import (  # noqa: PLC0415
        MOVE_PAIRS,
        _moved_partners,
        _Placed,
        _Side,
    )
    from open_axis.maintainability.units import Unit  # noqa: PLC0415

    def placed(path: str, names: list[str]) -> list[_Placed]:
        lines = tuple(f"def {name}(a):  return a * 2 + 1" for name in names)
        side = _Side(None, path, [], lines)  # type: ignore[arg-type]  # no snapshot needed here
        return [_Placed(side, Unit(name, i + 1, i + 1, 1, 1, 1)) for i, name in enumerate(names)]

    small = _moved_partners(placed("new.py", ["b"]), placed("old.py", ["a"]))
    assert small == {0: 0}  # renamed and moved: similar bodies pair up
    count = int(MOVE_PAIRS**0.5) + 1
    names = [f"f{index}" for index in range(count)]
    large = _moved_partners(placed("new.py", ["b", *names]), placed("old.py", ["a", *names]))
    assert 0 not in large  # too many pairs: only units of the same name pair up
    assert all(large[index] == index for index in range(1, count + 1))


def test_a_different_unit_with_a_moved_name_is_new(git_repo: GitRepo) -> None:
    repo = git_repo({"app.py": SIMPLE + COMPLEX_BODY})
    write(repo, {"app.py": SIMPLE, "helpers.py": DIFFERENT_COMPLEX.lstrip("\n")})

    result = _check(repo)

    assert ("maintainability/unit-complexity", "complicated", "introduced") in _summary(result)
    assert ("maintainability/unit-complexity", "fixed") in {
        (item.rule, item.change) for item in result.resolved
    }


@pytest.mark.skipif(sys.platform == "win32", reason="creating symlinks needs privileges on Windows")
def test_symlinks_are_read_as_git_stores_them(git_repo: GitRepo) -> None:
    repo = git_repo({"impl.py": SIMPLE + COMPLEX_BODY})
    (repo / "alias.py").symlink_to("impl.py")

    assert _check(repo).findings == []


def test_staged_mode_without_a_base_reads_only_the_index(tmp_path: Path) -> None:
    repo = tmp_path / "fresh"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    write(repo, {"staged.py": SIMPLE, "untracked.py": COMPLEX_BODY})
    git(repo, "add", "staged.py")

    assert _check(repo, staged=True, base=None).findings == []


def test_explicit_missing_base_is_an_error(git_repo: GitRepo) -> None:
    repo = git_repo({"app.py": SIMPLE})
    with pytest.raises(BaseRefError):
        _check(repo, base="origin/develop")


def test_emptying_a_file_counts_as_a_production_change(git_repo: GitRepo) -> None:
    repo = git_repo({"app.py": SIMPLE + COMPLEX_BODY})
    write(repo, {"app.py": ""})

    result = _check(repo)

    assert result.verdicts[0].detail == "the change only removed production code"
    assert {finding.change for finding in result.resolved} == {"fixed"}


def test_oversized_files_are_excluded_without_being_read(git_repo: GitRepo) -> None:
    repo = git_repo({"app.py": SIMPLE})
    write(repo, {"big.py": "x = 1\n" * 200_000})

    result = _check(repo)

    assert result.findings == []


def test_an_edit_in_the_second_of_the_commit_is_seen(git_repo: GitRepo) -> None:
    """The file keeps its size and its timestamp; an untracked file makes the check use a copy of
    the index, which has to stay as old as the index for git to read the file again."""
    repo = git_repo({"a.py": "x = 0\n"})
    second = 1_700_000_000
    os.utime(repo / "a.py", (second, second))
    git(repo, "update-index", "--refresh")
    write(repo, {"a.py": "x = 7\n", "new.py": "y = 1\n"})
    os.utime(repo / "a.py", (second, second))
    os.utime(repo / ".git" / "index", (second, second))

    change = detect_change(repo, "main", staged=False)

    assert [item.path for item in change.files] == ["a.py", "new.py"]
