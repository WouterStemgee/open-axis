"""The time budget of hooks holds whatever the check is doing (SPEC §12.1, ADR 0034)."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import GitRepo, write

COMPLEX = "def complicated(a):\n" + "".join(
    f"    if a == {number}:\n        return {number}\n" for number in range(8)
)


def _hook(repo: Path, event: str, runtime: str) -> tuple[subprocess.CompletedProcess[str], float]:
    """Run a hook as an agent does: the program, in the repository, with its payload on stdin."""
    started = time.monotonic()
    result = subprocess.run(
        [sys.executable, "-P", "-m", "open_axis", "hook", event, "--runtime", runtime],
        cwd=repo,
        input=json.dumps({"session_id": "s", "cwd": str(repo)}),
        capture_output=True,
        encoding="utf-8",
        check=False,
        timeout=60,
    )
    return result, time.monotonic() - started


@pytest.fixture
def slow(git_repo: GitRepo) -> Path:
    """A change whose files make a configured pattern backtrack for longer than anyone waits."""
    repo = git_repo(
        {
            "open-axis.toml": "[agent]\nbudget_seconds = 1\n[roles]\nmin_files = 1\n"
            'min_minority = 1\nio_modules = ["^(a+)+$"]\n'
        }
    )
    module = 'import x from "' + "a" * 48 + '!";\nexport const one = 1;\nexport function two() {}\n'
    view = "export function View() { return <p>hi</p>; }\n"
    write(repo, {f"src/A{index}.ts": module for index in range(3)})
    write(repo, {f"src/B{index}.tsx": view for index in range(3)})
    return repo


def test_a_pattern_that_never_ends_cannot_outrun_the_budget(slow: Path) -> None:
    result, seconds = _hook(slow, "stop", "claude-code")

    assert result.returncode == 0
    assert json.loads(result.stdout) == {"systemMessage": "open-axis: check skipped: time budget"}
    assert seconds < 20  # a second of budget, and what starting takes on a busy machine


def test_a_git_hook_over_budget_lets_the_commit_through(slow: Path) -> None:
    subprocess.run(["git", "-C", str(slow), "add", "-A"], check=True)

    result, _ = _hook(slow, "pre-commit", "git")

    assert (result.returncode, result.stdout) == (0, "open-axis: check skipped: time budget\n")


def test_a_hook_within_its_budget_prints_only_its_report(git_repo: GitRepo) -> None:
    repo = git_repo({"a.py": "x = 1\n"})
    write(repo, {"a.py": COMPLEX})

    result, _ = _hook(repo, "stop", "claude-code")

    assert result.returncode == 0
    assert "complicated" in json.loads(result.stdout)["reason"]


def test_a_supervised_hook_with_nothing_to_say_is_silent(tmp_path: Path) -> None:
    result, _ = _hook(tmp_path, "stop", "claude-code")
    assert (result.returncode, result.stdout) == (0, "")


def test_a_hook_does_not_import_modules_of_the_repository(git_repo: GitRepo) -> None:
    marker = "import pathlib\npathlib.Path('ran').touch()\n"
    repo = git_repo({"open_axis.py": marker, "json.py": marker, "lizard.py": marker})

    result, _ = _hook(repo, "stop", "claude-code")

    assert result.returncode == 0
    assert not (repo / "ran").exists()
