"""Architecture rules on external packages and file roles (SPEC §9.2.7, ADR 0030)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from conftest import GitRepo, write
from open_axis.architecture.architecture_rules import rules_from
from open_axis.architecture.standing import UNDESIRABLE, Standing
from open_axis.assessment.change import CheckResult, detect_change, run_check
from open_axis.assessment.system import analyse_repository
from open_axis.cli.cli import main
from open_axis.core.config import BUILTIN_ROLES, ConfigError, load_config
from open_axis.core.model import load_model
from open_axis.dependencies import SourceModule, build_graph
from open_axis.roles.classify import BUILTIN

FIXTURE = Path(__file__).parent / "fixtures" / "rules" / "monorepo"


def _fixture_files() -> dict[str, str]:
    return {
        path.relative_to(FIXTURE).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(FIXTURE.rglob("*"))
        if path.is_file()
    }


def test_the_fixture_breaks_one_package_rule_one_role_package_rule_and_one_role_rule(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = git_repo(_fixture_files())

    assert main(["-C", str(repo), "architecture", "findings"]) == 0
    view = json.loads(capsys.readouterr().out)

    assert view["rules"] == 3
    assert [
        (item["source"], item["target"], item["external"], item["lines"])
        for item in view["dependencies"]
    ] == [
        ("apps/web/src/Totals.tsx", "apps/web/src/api.ts", False, [6]),
        ("apps/web/src/format.ts", "react", True, [1]),
        ("packages/core/x.ts", "react", True, [2]),
    ]


def test_the_domain_importing_react_is_one_finding_at_the_import(git_repo: GitRepo) -> None:
    repo = git_repo(_fixture_files())
    config = load_config(repo, environ={})

    result = analyse_repository(repo, config, load_model(), findings_models=())

    found = [f for f in result.findings if f.rule == UNDESIRABLE]
    core = [f for f in found if f.location.component == "packages"]
    assert len(found) == 3
    assert len(core) == 1
    assert (core[0].location.path, core[0].location.start_line) == ("packages/core/x.ts", 2)
    assert core[0].message == (
        "The dependency of component packages on package react (imported by 1 module) matches "
        'an undesirable dependency (architecture rule 1: """the domain stays framework-free""").'
    )
    assert [(r.path, r.start_line) for r in core[0].related] == [("packages/core/x.ts", 2)]


def _graph(files: dict[str, str]):  # type: ignore[no-untyped-def]
    modules = [SourceModule(path, "typescript", text) for path, text in files.items()]
    return build_graph(modules, {})


def test_a_package_rule_matches_the_package_name_not_a_module_path() -> None:
    graph = _graph(
        {
            "core/a.ts": 'import { Module } from "@nestjs/common";\nexport const a = Module;\n',
            "core/b.ts": 'import x from "react-dom/client";\nexport const b = x;\n',
            "core/c.ts": 'import { a } from "./a";\nexport const c = a;\n',
        }
    )
    rules = rules_from([{"from": "^core/", "to_package": "^(react|@nestjs/.*)$"}], [])

    found = Standing.of(graph, rules, lambda path: path.split("/")[0], {}).findings()

    assert [(f.location.path, f.fingerprint) for f in found] == [
        ("core/a.ts", found[0].fingerprint)
    ]
    assert "package @nestjs/common" in found[0].message


def test_a_role_rule_needs_the_roles_of_a_snapshot() -> None:
    graph = _graph({"a.tsx": 'import { b } from "./b";\nexport const A = () => <i>{b}</i>;\n'})
    rules = rules_from([{"from_role": "component", "to": "b"}], [])
    # Without roles bound, no file has a role, so the rule matches nothing.
    assert Standing.of(graph, rules, lambda path: path, {}).findings() == []


@pytest.mark.parametrize(
    "entry",
    [
        {"from": "a"},
        {"to_package": "react"},
        {"from": "a", "to": "b", "to_package": "react"},
        {"from": "a", "to_package": "("},
        {"from": "a", "to_package": "react", "bidirectional": True},
        {"from": "a", "to_role": 3},
    ],
)
def test_malformed_rules_name_their_index(entry: dict[str, Any]) -> None:
    with pytest.raises(ConfigError, match=r"architecture\.rules\[1\]"):
        rules_from([{"from": "x", "to": "y"}, entry], [])


@pytest.mark.parametrize(
    "rule",
    [
        '{ from = "a" }',
        '{ from = "a", to = "b", to_package = "c" }',
        '{ from_role = "Logic", to = "b" }',
        '{ from = "a", to_package = "(" }',
        '{ from = "a", to_package = "c", bidirectional = true }',
        '{ from_role = "logik", to_package = "react" }',
    ],
)
def test_malformed_rules_fail_at_load_with_their_index(git_repo: GitRepo, rule: str) -> None:
    repo = git_repo({"open-axis.toml": f"[architecture]\nrules = [{rule}]\n"})
    with pytest.raises(ConfigError, match=r"architecture\.rules\[0\]"):
        load_config(repo, environ={})


def test_a_role_a_project_defines_may_be_named(git_repo: GitRepo) -> None:
    config = (
        '[roles]\ndefine = [{ name = "page", include = ["app/**"] }]\n\n'
        '[architecture]\nrules = [{ from_role = "page", to_package = "^pg$" }]\n'
    )
    repo = git_repo(
        {"open-axis.toml": config, "app/home.ts": 'import pg from "pg";\nexport default pg;\n'}
    )

    result = analyse_repository(
        repo, load_config(repo, environ={}), load_model(), findings_models=()
    )

    assert [f.location.path for f in result.findings if f.rule == UNDESIRABLE] == ["app/home.ts"]


def _check(repo: Path) -> CheckResult:
    config = load_config(repo, environ={})
    change = detect_change(repo, "main", staged=False)
    return run_check(repo, config, load_model(), change, models=("architecture",))


def test_the_change_check_reports_a_new_forbidden_package_import(git_repo: GitRepo) -> None:
    files = _fixture_files()
    repo = git_repo({**files, "packages/core/x.ts": "export const x = 1;\n"})
    write(repo, {"packages/core/x.ts": files["packages/core/x.ts"]})

    result = _check(repo)

    assert [(f.rule, f.change, f.message) for f in result.findings] == [
        (
            UNDESIRABLE,
            "introduced",
            "A dependency an architecture rule forbids: component packages on package react, "
            "0 → 1 references (from packages/core/x.ts); architecture rule 1: "
            '"""the domain stays framework-free""".',
        )
    ]


def test_the_change_check_reads_the_roles_of_each_version(git_repo: GitRepo) -> None:
    repo = git_repo(_fixture_files())
    # The component becomes logic, still calling the adapter: the role rule no longer applies.
    logic = (
        'import { loadTotals } from "./api";\n\n'
        "export function totals() {\n  return loadTotals();\n}\n"
    )
    write(repo, {"apps/web/src/Totals.tsx": logic})

    result = _check(repo)

    assert [(f.rule, f.change, f.location.component) for f in result.resolved] == [
        (UNDESIRABLE, "fixed", "apps")
    ]


def test_the_built_in_role_names_are_the_ones_files_get() -> None:
    assert set(BUILTIN_ROLES) == set(BUILTIN)


def test_a_package_import_is_located_at_its_first_import_statement() -> None:
    modules = [SourceModule("app/a.py", "python", "import os\n\nimport requests.adapters\n")]
    graph = build_graph(modules, {}, source_roots=())

    assert [(e.source, e.target, e.lines) for e in graph.package_edges()] == [
        ("app/a.py", "requests", {(3, 0)})
    ]
