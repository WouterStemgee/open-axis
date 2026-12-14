"""Code breakdown in the change check: loose files a change adds to a flat directory, or takes
from one (SPEC §9.2.4, §11.3)."""

from __future__ import annotations

from pathlib import Path

from conftest import GitRepo, git, write
from open_axis.assessment.change import CODE_BREAKDOWN, CheckResult, detect_change, run_check
from open_axis.core.config import load_config
from open_axis.core.findings import Finding
from open_axis.core.model import load_model

CONFIG = '[project]\nsource_roots = ["src"]\n'
RULE = "architecture/code-breakdown"


def _files(count: int, directory: str = "src/pkg") -> dict[str, str]:
    return {
        f"{directory}/m{index:02}.py": f"def f{index}():\n    return {index}\n"
        for index in range(count)
    }


def _repo(git_repo: GitRepo, count: int, config: str = CONFIG) -> Path:
    return git_repo({"open-axis.toml": config, **_files(count)})


def _check(repo: Path) -> CheckResult:
    config = load_config(repo, environ={})
    change = detect_change(repo, "main", staged=False)
    return run_check(repo, config, load_model(), change, models=("architecture",))


def _loose(
    findings: list[Finding],
) -> list[tuple[str | None, str, str | None, float, float | None]]:
    return [
        (f.change, f.location.path, f.location.component, f.measure.value, f.measure.base_value)
        for f in findings
        if f.rule == RULE and f.measure is not None
    ]


def test_the_file_that_passes_the_limit_is_introduced(git_repo: GitRepo) -> None:
    repo = _repo(git_repo, 10)
    write(repo, {"src/pkg/extra.py": "def extra():\n    return 0\n"})

    result = _check(repo)

    assert _loose(result.findings) == [("introduced", "src/pkg/extra.py", "src/pkg", 11, 10)]
    finding = result.findings[0]
    assert finding.severity == "low"
    assert finding.prop == "code_breakdown"
    assert finding.measure is not None
    assert finding.measure.threshold == 10
    assert "`open-axis architecture split src/pkg`" in finding.message
    verdict = result.verdicts[0]
    assert (verdict.status, verdict.failed) == ("worsened", False)
    assert verdict.detail.startswith("1 loose-files finding(s) introduced or worsened")


def test_adding_to_a_directory_over_the_limit_worsens_it(git_repo: GitRepo) -> None:
    repo = _repo(git_repo, 12)
    write(
        repo,
        {"src/pkg/b.py": "def b():\n    return 0\n", "src/pkg/a.py": "def a():\n    return 0\n"},
    )

    result = _check(repo)

    assert _loose(result.findings) == [("worsened", "src/pkg/a.py", "src/pkg", 14, 12)]
    assert [item.path for item in result.findings[0].related] == ["src/pkg/b.py"]


def test_a_directory_far_over_the_limit_is_medium(git_repo: GitRepo) -> None:
    repo = _repo(git_repo, 30)
    write(repo, {"src/pkg/extra.py": "def extra():\n    return 0\n"})

    assert [finding.severity for finding in _check(repo).findings] == ["medium"]


def test_moving_loose_files_into_a_subdirectory_fixes_the_directory(git_repo: GitRepo) -> None:
    repo = _repo(git_repo, 12)
    (repo / "src/pkg/sub").mkdir()
    for index in range(4):
        git(repo, "mv", f"src/pkg/m{index:02}.py", f"src/pkg/sub/m{index:02}.py")

    result = _check(repo)

    assert _loose(result.findings) == []
    assert _loose(result.resolved) == [("fixed", "src/pkg/m00.py", "src/pkg", 8, 12)]
    assert result.verdicts[0].detail == "no architecture drift"


def test_moving_some_loose_files_out_improves_the_directory(git_repo: GitRepo) -> None:
    repo = _repo(git_repo, 14)
    (repo / "src/pkg/sub").mkdir()
    for index in range(2):
        git(repo, "mv", f"src/pkg/m{index:02}.py", f"src/pkg/sub/m{index:02}.py")

    assert _loose(_check(repo).resolved) == [("improved", "src/pkg/m00.py", "src/pkg", 12, 14)]


def test_changes_that_add_no_loose_code_file_report_nothing(git_repo: GitRepo) -> None:
    repo = _repo(git_repo, 12)
    write(
        repo,
        {
            "src/pkg/m00.py": "def f0():\n    return 42\n",  # modified, not added
            "src/pkg/README.md": "Notes.\n",  # not a source file
            "src/pkg/sub/inner.py": "def inner():\n    return 0\n",  # in a subdirectory
        },
    )

    result = _check(repo)

    assert _loose(result.findings) == []
    assert _loose(result.resolved) == []


def test_defined_components_are_not_measured(git_repo: GitRepo) -> None:
    defined = '[architecture]\ncomponents = [{ name = "pkg", include = ["src/pkg/"] }]\n'
    repo = _repo(git_repo, 10, CONFIG + defined)
    write(repo, {"src/pkg/extra.py": "def extra():\n    return 0\n"})

    assert _loose(_check(repo).findings) == []


def test_code_breakdown_runs_alone_without_an_architecture_verdict(git_repo: GitRepo) -> None:
    repo = _repo(git_repo, 10)
    write(repo, {"src/pkg/extra.py": "def extra():\n    return 0\n"})
    config = load_config(repo, environ={})
    change = detect_change(repo, "main", staged=False)

    alone = run_check(repo, config, load_model(), change, models=(CODE_BREAKDOWN,))
    both = run_check(repo, config, load_model(), change, models=("architecture", CODE_BREAKDOWN))

    assert _loose(alone.findings) == [("introduced", "src/pkg/extra.py", "src/pkg", 11, 10)]
    assert (alone.verdicts, alone.notes) == ([], [])
    assert _loose(both.findings) == _loose(alone.findings)  # reported once, by the model
    assert [verdict.model for verdict in both.verdicts] == ["architecture"]
