"""The role rules in the change check: directories, modules and file names a change made mix
roles, or stop mixing them (SPEC §11.3, ADR 0028)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from conftest import GitRepo, git, write
from open_axis.agents.hooks import run_hook
from open_axis.assessment.change import MIXED_ROLES, CheckResult, detect_change, run_check
from open_axis.cli.cli import EXIT_OK, main
from open_axis.core.config import load_config
from open_axis.core.findings import Finding, fingerprint
from open_axis.core.model import load_model

CONFIG = '[project]\nsource_roots = ["src"]\n'
TAXES = "src/components/taxes"
MIXED = "architecture/mixed-roles"
MODULE = "maintainability/mixed-role-file"
CASING = "maintainability/file-name-casing"


def _component(name: str) -> str:
    return f"export function {name}() {{\n  return <div>{name}</div>;\n}}\n"


def _hook_module(name: str) -> str:
    return (
        'import { useState } from "react";\n'
        f"export function {name}() {{\n  const [value] = useState(0);\n  return value;\n}}\n"
    )


def _views(
    names: tuple[str, ...] = ("Overview", "Summary", "Header", "Footer", "Table"),
) -> dict[str, str]:
    return {f"{TAXES}/{name}.tsx": _component(name) for name in names}


def _hooks(*names: str, directory: str = TAXES) -> dict[str, str]:
    return {f"{directory}/{name}.ts": _hook_module(name) for name in names}


def _check(repo: Path, models: tuple[str, ...]) -> CheckResult:
    config = load_config(repo, environ={})
    change = detect_change(repo, "main", staged=False)
    return run_check(repo, config, load_model(), change, models=models)


Row = tuple[str | None, str, float | None, float | None]


def _rows(findings: list[Finding], rule: str) -> list[Row]:
    return [
        (f.change, f.location.path, f.measure.value, f.measure.base_value)
        for f in findings
        if f.rule == rule and f.measure is not None
    ]


# -- architecture/mixed-roles ------------------------------------------------------------------


def test_the_second_hook_in_a_component_folder_is_introduced(git_repo: GitRepo) -> None:
    repo = git_repo({"open-axis.toml": CONFIG, **_views(), **_hooks("useTax")})
    write(repo, _hooks("useRates"))

    result = _check(repo, ("architecture",))

    assert _rows(result.findings, MIXED) == [("introduced", f"{TAXES}/useRates.ts", 2, 0)]
    finding = result.findings[0]
    assert finding.fingerprint == fingerprint(MIXED, TAXES)
    assert finding.location.component == TAXES
    assert finding.severity == "low"
    assert "useRates.ts, useTax.ts" in finding.message
    assert "subdirectory such as model/" in finding.message
    verdict = result.verdicts[0]
    assert (verdict.status, verdict.failed) == ("worsened", False)
    assert verdict.detail.startswith("1 mixed-roles finding(s) introduced or worsened")


def test_another_hook_in_a_mixed_folder_worsens_it(git_repo: GitRepo) -> None:
    repo = git_repo({"open-axis.toml": CONFIG, **_views(), **_hooks("useTax", "useRates")})
    write(repo, _hooks("useYears"))

    result = _check(repo, ("architecture",))

    assert _rows(result.findings, MIXED) == [("worsened", f"{TAXES}/useYears.ts", 3, 2)]


def test_moving_the_hooks_out_fixes_the_folder(git_repo: GitRepo) -> None:
    repo = git_repo({"open-axis.toml": CONFIG, **_views(), **_hooks("useTax", "useRates")})
    (repo / TAXES / "model").mkdir()
    for name in ("useRates", "useTax"):
        git(repo, "mv", f"{TAXES}/{name}.ts", f"{TAXES}/model/{name}.ts")

    result = _check(repo, ("architecture",))

    assert _rows(result.findings, MIXED) == []
    assert _rows(result.resolved, MIXED) == [("fixed", f"{TAXES}/useRates.ts", 0, 2)]
    assert "no longer mixes roles" in result.resolved[0].message
    assert result.verdicts[0].detail == "no architecture drift"


def test_moving_some_hooks_out_improves_the_folder(git_repo: GitRepo) -> None:
    hooks = _hooks("useTax", "useRates", "useYears")
    repo = git_repo({"open-axis.toml": CONFIG, **_views(), **hooks})
    (repo / TAXES / "model").mkdir()
    git(repo, "mv", f"{TAXES}/useYears.ts", f"{TAXES}/model/useYears.ts")

    result = _check(repo, ("architecture",))

    assert _rows(result.resolved, MIXED) == [("improved", f"{TAXES}/useYears.ts", 2, 3)]


def test_a_change_that_does_not_mix_more_reports_nothing(git_repo: GitRepo) -> None:
    repo = git_repo({"open-axis.toml": CONFIG, **_views(), **_hooks("useTax", "useRates")})
    write(repo, {f"{TAXES}/Overview.tsx": _component("Overview") + "// a note\n"})

    result = _check(repo, ("architecture",))

    assert _rows(result.findings, MIXED) == []
    assert _rows(result.resolved, MIXED) == []


def test_mixed_roles_runs_alone_without_an_architecture_verdict(git_repo: GitRepo) -> None:
    repo = git_repo({"open-axis.toml": CONFIG, **_views(), **_hooks("useTax")})
    write(repo, _hooks("useRates"))

    alone = _check(repo, (MIXED_ROLES,))
    both = _check(repo, ("architecture", MIXED_ROLES))

    assert _rows(alone.findings, MIXED) == [("introduced", f"{TAXES}/useRates.ts", 2, 0)]
    assert (alone.verdicts, alone.notes) == ([], [])
    assert _rows(both.findings, MIXED) == _rows(alone.findings, MIXED)
    assert [verdict.model for verdict in both.verdicts] == ["architecture"]


# -- maintainability/mixed-role-file -----------------------------------------------------------

LOGIC = (
    "export function formatAmount(value: number) {\n  return value.toFixed(2);\n}\n"
    "export function formatRate(value: number) {\n  return `${value}%`;\n}\n"
    "export function formatShare(value: number) {\n  return `${value}/100`;\n}\n"
)
HOOKS = (
    'import { useState } from "react";\n'
    "export function useAmount() {\n  const [value] = useState(0);\n  return value;\n}\n"
)
MORE_LOGIC = "export function formatYear(value: number) {\n  return String(value);\n}\n"


def test_a_hook_added_to_a_module_of_logic_is_introduced(git_repo: GitRepo) -> None:
    repo = git_repo({"open-axis.toml": CONFIG, "src/lib/format.ts": LOGIC})
    write(repo, {"src/lib/format.ts": HOOKS + LOGIC})

    result = _check(repo, ("maintainability",))

    assert _rows(result.findings, MODULE) == [("introduced", "src/lib/format.ts", 2, 0)]
    finding = next(f for f in result.findings if f.rule == MODULE)
    assert finding.location.unit == "formatAmount"
    assert finding.message.startswith("format.ts exports React code (useAmount)")


def test_more_logic_in_a_mixed_module_worsens_it(git_repo: GitRepo) -> None:
    repo = git_repo({"open-axis.toml": CONFIG, "src/lib/format.ts": HOOKS + LOGIC})
    write(repo, {"src/lib/format.ts": HOOKS + LOGIC + MORE_LOGIC})

    result = _check(repo, ("maintainability",))

    assert _rows(result.findings, MODULE) == [("worsened", "src/lib/format.ts", 2, 2)]


def test_taking_the_hook_out_fixes_the_module(git_repo: GitRepo) -> None:
    repo = git_repo({"open-axis.toml": CONFIG, "src/lib/format.ts": HOOKS + LOGIC})
    write(repo, {"src/lib/format.ts": LOGIC, "src/lib/useAmount.ts": HOOKS})

    result = _check(repo, ("maintainability",))

    assert _rows(result.findings, MODULE) == []
    assert _rows(result.resolved, MODULE) == [("fixed", "src/lib/format.ts", 0, 2)]
    assert "no longer mixes roles" in result.resolved[0].message


def test_an_unchanged_mixed_module_reports_nothing(git_repo: GitRepo) -> None:
    repo = git_repo({"open-axis.toml": CONFIG, "src/lib/format.ts": HOOKS + LOGIC})
    write(repo, {"src/lib/other.ts": MORE_LOGIC})

    result = _check(repo, ("maintainability",))

    assert _rows(result.findings + result.resolved, MODULE) == []


# -- maintainability/file-name-casing ----------------------------------------------------------

PASCAL = ("Overview", "Summary", "Header")


def test_a_kebab_case_component_among_pascal_case_ones_is_introduced(git_repo: GitRepo) -> None:
    repo = git_repo({"open-axis.toml": CONFIG, **_views(PASCAL)})
    write(repo, {f"{TAXES}/tob-declaration.tsx": _component("TobDeclaration")})

    result = _check(repo, ("maintainability",))

    kebab = f"{TAXES}/tob-declaration.tsx"
    assert _rows(result.findings, CASING) == [("introduced", kebab, 3, None)]
    finding = next(f for f in result.findings if f.rule == CASING)
    assert "Rename it TobDeclaration.tsx" in finding.message


def test_renaming_the_outlier_fixes_it(git_repo: GitRepo) -> None:
    kebab = {f"{TAXES}/tob-declaration.tsx": _component("TobDeclaration")}
    repo = git_repo({"open-axis.toml": CONFIG, **_views(PASCAL), **kebab})
    git(repo, "mv", f"{TAXES}/tob-declaration.tsx", f"{TAXES}/TobDeclaration.tsx")

    result = _check(repo, ("maintainability",))

    assert _rows(result.findings, CASING) == []
    fixed = [f for f in result.resolved if f.rule == CASING]
    assert [(f.change, f.location.path) for f in fixed] == [
        ("fixed", f"{TAXES}/TobDeclaration.tsx")
    ]
    # the identity of the standing finding, at the old name
    assert fixed[0].fingerprint == fingerprint(CASING, f"{TAXES}/tob-declaration.tsx")


def test_a_file_in_the_casing_of_its_siblings_reports_nothing(git_repo: GitRepo) -> None:
    repo = git_repo({"open-axis.toml": CONFIG, **_views(PASCAL)})
    write(repo, {f"{TAXES}/TobDeclaration.tsx": _component("TobDeclaration")})

    assert _rows(_check(repo, ("maintainability",)).findings, CASING) == []


def test_role_findings_never_fail_on_a_severity(git_repo: GitRepo) -> None:
    repo = git_repo({"open-axis.toml": CONFIG, **_views(PASCAL)})
    write(repo, {f"{TAXES}/tob-declaration.tsx": _component("TobDeclaration")})

    assert main(["-C", str(repo), "check", "--fail-on", "low"]) == EXIT_OK


# -- the stop hook -----------------------------------------------------------------------------


def _stop(repo: Path, files: dict[str, str]) -> dict[str, Any]:
    def hook(event: str) -> str:
        body = {"session_id": "s1", "cwd": str(repo), "stop_hook_active": False}
        return run_hook(event, "claude-code", json.dumps(body), {})

    hook("session-start")
    write(repo, files)
    output = hook("stop")
    parsed: dict[str, Any] = json.loads(output) if output.strip() else {}
    return parsed


def test_stop_reports_a_hook_added_to_a_component_folder(git_repo: GitRepo) -> None:
    repo = git_repo({"open-axis.toml": CONFIG, **_views(), **_hooks("useTax")})

    output = _stop(repo, _hooks("useRates"))

    assert output["decision"] == "block"
    assert f"Directory {TAXES} holds view (5 component) files" in output["reason"]


def test_the_mixed_roles_check_in_the_stop_hook_can_be_switched_off(git_repo: GitRepo) -> None:
    config = CONFIG + "[agent]\nmixed_roles = false\n"
    repo = git_repo({"open-axis.toml": config, **_views(), **_hooks("useTax")})

    assert _stop(repo, _hooks("useRates")) == {}
