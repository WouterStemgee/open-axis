"""File roles and the rules on them: mixed directories, mixed-role modules and file name casing
(SPEC §9.2.9, §10.2, ADR 0025)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from conftest import GitRepo
from open_axis import roles
from open_axis.assessment.system import analyse_repository
from open_axis.cli.cli import main
from open_axis.core.config import ROLE_IO_MODULES, ConfigError, load_config
from open_axis.core.findings import Finding
from open_axis.core.model import load_model
from open_axis.dependencies import SourceModule
from open_axis.maintainability.analysis import Snapshot, analyse_sources
from open_axis.roles import casing, javascript
from open_axis.roles.classify import Defined, FileRole, Settings, classify, settings_of
from open_axis.roles.placed import file_roles
from open_axis.sources.scope import Category, ScopeRules
from open_axis.sources.scope import classify as categorise

FIXTURE = Path(__file__).parent / "fixtures" / "roles" / "react"
IO = tuple(re.compile(pattern) for pattern in ROLE_IO_MODULES)
SETTINGS = Settings(io_modules=IO)


def _fixture() -> tuple[Snapshot, dict[str, Any]]:
    expected: dict[str, Any] = json.loads((FIXTURE / "expected.json").read_text())
    sources = {
        path.relative_to(FIXTURE).as_posix(): path.read_bytes()
        for path in sorted(FIXTURE.rglob("*"))
        if path.is_file() and path.name != "expected.json"
    }
    rules = ScopeRules(source_roots=tuple(expected["roots"]))
    return analyse_sources(sources, rules, load_model()), expected


def _findings(snapshot: Snapshot, settings: Settings) -> list[Finding]:
    return [
        *roles.directory_findings(snapshot, settings),
        *roles.file_findings(snapshot, settings),
    ]


def _module(path: str, source: str) -> SourceModule:
    return SourceModule(path, "typescript", source)


def _exports(source: str, path: str = "src/a.tsx") -> dict[str, str]:
    return {item.name: item.role for item in javascript.exports(_module(path, source), IO)}


# -- the fixture -------------------------------------------------------------------------------


def test_the_fixture_gets_the_expected_roles_and_findings() -> None:
    snapshot, expected = _fixture()

    found = file_roles(snapshot, SETTINGS)
    findings = _findings(snapshot, SETTINGS)

    assert {path: item.role for path, item in found.items()} == expected["roles"]
    spread = {
        path: {export.name: export.role for export in item.exports}
        for path, item in found.items()
        if len({export.role for export in item.exports}) > 1
    }
    assert spread == expected["exports"]
    assert [
        {
            "rule": finding.rule,
            "severity": finding.severity,
            "path": finding.location.path,
            "line": finding.location.start_line,
            "related": [item.unit or item.path for item in finding.related],
            "value": finding.measure.value if finding.measure else None,
        }
        for finding in findings
    ] == expected["findings"]


def test_the_fixture_findings_say_what_to_do() -> None:
    snapshot, _ = _fixture()

    messages = {finding.rule: finding.message for finding in _findings(snapshot, SETTINGS)}

    assert messages["architecture/mixed-roles"] == (
        "Directory src/components/taxes holds view (7 component, 2 style) files next to model "
        "(1 hook, 1 logic) files: export-lines.ts, model.ts. Move the model files into a "
        "subdirectory such as model/, a name this repository already uses "
        "(src/components/plan/model)."
    )
    assert messages["maintainability/mixed-role-file"].startswith(
        "model.ts exports React code (usePerson, useTaxData) and, not used by it, I/O "
        "(markDeclared) and pure logic (monthName, moneyOr, share). Split it: move the I/O into an "
        "adapter module; move the pure logic into a module of its own"
    )
    assert messages["maintainability/file-name-casing"].endswith("Rename it TobDeclaration.tsx.")


def test_findings_are_weighted_and_fingerprinted_by_their_place() -> None:
    snapshot, _ = _fixture()
    loc = snapshot.module_loc()
    total = snapshot.volume().loc

    by_rule = {finding.rule: finding for finding in _findings(snapshot, SETTINGS)}

    moving = loc["src/components/taxes/export-lines.ts"] + loc["src/components/taxes/model.ts"]
    assert by_rule["architecture/mixed-roles"].weight == pytest.approx(moving / total)
    assert by_rule["maintainability/mixed-role-file"].weight == pytest.approx(
        loc["src/components/taxes/model.ts"] / total
    )
    assert by_rule["maintainability/file-name-casing"].weight is None
    assert by_rule["architecture/mixed-roles"].location.component == "src/components/taxes"
    assert len({finding.fingerprint for finding in by_rule.values()}) == 3


# -- export roles ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("export type A = string;\nexport interface B { a: A }\nexport enum C { X }", "types"),
        ('export const NAMES = { a: "b" } as const;', "types"),
        ("export const MAX_BYTES = 1024 * 1024;", "types"),
        ("export function useThing() { return 1; }", "hook"),
        ("export function Card() { return <div />; }", "component"),
        ("export const row = (x: number) => <td>{x}</td>;", "component"),
        ("export function Empty() { return null; }", "component"),
        ('import React from "react";\nexport class Old extends React.Component {}', "component"),
        ('import { createContext } from "react";\nexport const Ctx = createContext(0);', "hook"),
        ("export function f(a: number) { return useOther(a); }", "hook"),
        ('import styled from "styled-components";\nexport const Box = styled.div``;', "style"),
        ('import s from "./a.module.css";\nexport const cx = (n: string) => s[n];', "style"),
        ('export async function load() { return fetch("/x"); }', "adapter"),
        ('import axios from "axios";\nexport const get = () => axios.get("/x");', "adapter"),
        ('import { api } from "../lib/api";\nexport const save = () => api.post("/x");', "adapter"),
        ("export function total(xs: number[]) { return xs.reduce((a, b) => a + b, 0); }", "logic"),
        ('import type { ReactNode } from "react";\nexport const f = (n: ReactNode) => n;', "logic"),
    ],
)
def test_an_export_gets_the_first_role_that_applies(source: str, expected: str) -> None:
    assert set(_exports(source).values()) == {expected}


def test_a_component_wrapped_by_a_call_is_a_component() -> None:
    source = (
        'import { memo } from "react";\n'
        "function Card() { return <div />; }\n"
        "export default memo(Card);\n"
    )

    assert _exports(source) == {"default": "component"}


def test_a_declaration_does_what_the_module_declarations_it_uses_do() -> None:
    source = (
        "async function request(path: string) { return fetch(path); }\n"
        "const wrap = (path: string) => request(path);\n"
        "export const api = { get: (path: string) => wrap(path) };\n"
        "export const label = (name: string) => name.trim();\n"
    )

    assert _exports(source, "src/api.ts") == {"api": "adapter", "label": "logic"}


def test_export_clauses_take_the_roles_of_the_declarations_they_name() -> None:
    source = (
        "function useA() { return 1; }\n"
        "const b = (x: number) => x;\n"
        "type C = string;\n"
        "export { useA, b as bee };\n"
        "export type { C };\n"
    )

    assert _exports(source, "src/a.ts") == {"useA": "hook", "b": "logic", "C": "types"}


def test_pascal_case_makes_a_component_only_in_a_jsx_file() -> None:
    source = "export function Total(xs: number[]) { return xs.length; }"

    assert _exports(source, "src/a.tsx") == {"Total": "component"}
    assert _exports(source, "src/a.ts") == {"Total": "logic"}


def test_a_barrel_has_no_exports_of_its_own() -> None:
    source = 'export { a } from "./a";\nexport * from "./b";\n'

    assert javascript.exports(_module("src/index.ts", source), IO) == []


def test_a_script_without_exports_is_read_whole() -> None:
    source = 'import { createRoot } from "react-dom/client";\ncreateRoot(root).render(<App />);\n'

    assert _exports(source, "src/main.tsx") == {"": "component"}


# -- file roles --------------------------------------------------------------------------------


def _role(path: str, source: str | None = None, settings: Settings = SETTINGS) -> str | None:
    content = (source or "").encode()
    file = categorise(path, content, ScopeRules())
    code = file.category is Category.PRODUCTION and file.language is not None
    found = classify(file, source if code else None, settings)
    return found.role if found else None


@pytest.mark.parametrize(
    ("path", "source", "expected"),
    [
        ("src/a.test.ts", "export const x = 1;", "test"),
        ("src/Card.stories.tsx", "export default { title: 'Card' };", "story"),
        ("src/Card.module.css", None, "style"),
        ("src/theme.scss", None, "style"),
        ("src/locales/nl.json", None, "i18n"),
        ("src/i18n/nl/taxes.ts", "export const taxes = { a: 'b' };", "i18n"),
        ("src/messages.po", None, "i18n"),
        ("src/i18n/config.json", None, None),
        ("src/lib/i18n.ts", "export function t(key: string) { return key; }", "logic"),
        ("src/env.d.ts", "declare const x: number;", "types"),
        ("src/model.py", "def f():\n    return 1\n", None),
        ("src/data.json", None, None),
    ],
)
def test_a_file_gets_the_first_role_that_applies(
    path: str, source: str | None, expected: str | None
) -> None:
    assert _role(path, source) == expected


def test_a_defined_role_wins_over_the_source_text() -> None:
    settings = Settings(
        io_modules=IO, defined=(Defined("model", ("**/model/**",), ("**/legacy/**",), "model"),)
    )

    assert _role("src/model/Card.tsx", "export const Card = () => <div />;", settings) == "model"
    assert _role("src/model/legacy/Card.tsx", "export const C = () => <i />;", settings) == (
        "component"
    )
    assert _role("src/model/a.test.ts", "export const x = 1;", settings) == "test"


def test_sides_follow_neutral_and_defined_roles() -> None:
    settings = Settings(
        neutral=("types", "story", "i18n"),
        defined=(Defined("page", ("app/**",), side="view"), Defined("db", ("db/**",))),
    )

    assert [settings.side(role) for role in ("component", "adapter", "types", "test")] == [
        "view",
        "model",
        None,
        "test",
    ]
    assert (settings.side("page"), settings.side("db")) == ("view", "db")


# -- the directory rule ------------------------------------------------------------------------


def _component(name: str) -> str:
    return f"export function {name}() {{ return <div />; }}\n"


def _snapshot(files: dict[str, str]) -> Snapshot:
    sources = {path: text.encode() for path, text in files.items()}
    return analyse_sources(sources, ScopeRules(source_roots=("src",)), load_model())


def _views(count: int) -> dict[str, str]:
    return {f"src/ui/V{index}.tsx": _component(f"V{index}") for index in range(count)}


def _rules(snapshot: Snapshot, settings: Settings = SETTINGS) -> list[str]:
    return [finding.rule for finding in _findings(snapshot, settings)]


def test_one_model_file_next_to_the_views_is_not_mixed() -> None:
    snapshot = _snapshot({**_views(8), "src/ui/model.ts": "export const f = (x: number) => x;\n"})

    assert _rules(snapshot) == []


def test_two_model_files_next_to_the_views_are_mixed() -> None:
    snapshot = _snapshot(
        {
            **_views(5),
            "src/ui/a.ts": "export const f = (x: number) => x;\n",
            "src/ui/b.ts": "export function useB() { return 1; }\n",
        }
    )

    found = _findings(snapshot, SETTINGS)

    assert [(finding.rule, finding.severity) for finding in found] == [
        ("architecture/mixed-roles", "low")
    ]
    assert "subdirectory such as model/." in found[0].message


def test_a_small_directory_is_not_checked() -> None:
    snapshot = _snapshot(
        {
            **_views(3),
            "src/ui/a.ts": "export const f = (x: number) => x;\n",
            "src/ui/b.ts": "export const g = (x: number) => x;\n",
        }
    )

    assert _rules(snapshot) == []
    assert _rules(snapshot, Settings(min_files=5)) == ["architecture/mixed-roles"]


def test_tests_count_once_they_are_not_neutral() -> None:
    tests = {f"src/ui/V{index}.test.tsx": "test('x', () => {});\n" for index in range(2)}
    snapshot = _snapshot({**_views(6), **tests})

    assert _rules(snapshot) == []
    assert _rules(snapshot, Settings(neutral=("types",))) == ["architecture/mixed-roles"]


def _mixed_components(directory: str = "src/components/taxes") -> dict[str, str]:
    views = {f"{directory}/V{index}.tsx": _component(f"V{index}") for index in range(5)}
    return {
        **views,
        f"{directory}/a.ts": "export const f = (x: number) => x;\n",
        f"{directory}/b.ts": "export function useB() { return 1; }\n",
    }


def _hooks(directory: str) -> dict[str, str]:
    return {
        f"{directory}/useOne.ts": "export function useOne() { return 1; }\n",
        f"{directory}/useTwo.ts": "export function useTwo() { return 2; }\n",
    }


def _advice(snapshot: Snapshot) -> str:
    found = _findings(snapshot, SETTINGS)
    return next(f.message for f in found if f.rule == "architecture/mixed-roles").split(". ")[-1]


def test_a_role_first_repository_is_told_to_use_its_role_directory() -> None:
    flat = _snapshot({**_mixed_components(), **_hooks("src/hooks")})
    nested = _snapshot({**_mixed_components(), **_hooks("src/hooks/plan")})

    assert _advice(flat) == (
        "Move the model files into src/hooks/, where this repository keeps them (src/hooks)."
    )
    assert _advice(nested) == (
        "Move the model files into src/hooks/taxes/, where this repository keeps them (src/hooks)."
    )


def test_a_repository_that_nests_model_code_in_features_is_told_to_nest() -> None:
    snapshot = _snapshot(
        {
            **_mixed_components(),
            **_hooks("src/hooks"),
            **_hooks("src/components/plan/model"),
        }
    )

    assert _advice(snapshot) == (
        "Move the model files into a subdirectory such as model/, a name this repository already "
        "uses (src/components/plan/model)."
    )


def test_a_utility_directory_is_not_a_role_directory() -> None:
    snapshot = _snapshot({**_mixed_components(), **_hooks("src/lib")})

    assert _advice(snapshot).startswith("Move the model files into a subdirectory such as ")


# -- the module rule ---------------------------------------------------------------------------


def test_a_few_helpers_next_to_a_component_are_not_a_mixed_module() -> None:
    names = ("buttonClass", "linkClass", "iconClass")
    helpers = [f"export const {name} = (x: string) => x;\n" for name in names]
    two = _component("Button") + "".join(helpers[:2])
    snapshot = _snapshot({"src/a/Button.tsx": two, "src/b/Button.tsx": two + helpers[2]})

    found = _findings(snapshot, SETTINGS)

    assert [(finding.location.path, finding.severity) for finding in found] == [
        ("src/b/Button.tsx", "low")
    ]
    assert "where it is tested without React code." in found[0].message


def test_what_a_query_uses_itself_is_its_helper() -> None:
    """A server module keeps its cache key, parser and mapper beside its query: no reviewer moves
    them. The same functions beside a query that uses none of them are a module of their own."""
    pure = "".join(
        f"export function {name}(value: string) {{\n  return value.trim();\n}}\n"
        for name in ("cacheKey", "parseRow", "toRate")
    )
    using = (
        "function mapped(row: string) {\n  return toRate(parseRow(row));\n}\n"
        "export async function readRates(id: string) {\n"
        "  return mapped(await fetch(cacheKey(id)).then((found) => found.text()));\n}\n"
    )
    apart = "export async function readRates(id: string) {\n  return fetch(id);\n}\n"
    snapshot = _snapshot({"src/a/rates.ts": pure + using, "src/b/rates.ts": pure + apart})

    found = _findings(snapshot, SETTINGS)

    assert [finding.location.path for finding in found] == ["src/b/rates.ts"]
    assert "exports I/O (readRates) and, not used by it, pure logic (cacheKey" in found[0].message


# -- file name casing --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("stem", "expected"),
    [
        ("TobBlock", "PascalCase"),
        ("Tip", "PascalCase"),
        ("useTaxData", "camelCase"),
        ("export-lines", "kebab-case"),
        ("export_lines", "snake_case"),
        ("model", None),
        ("MAX", None),
        ("not-found", None),
    ],
)
def test_a_name_has_a_casing_only_when_it_is_clear(stem: str, expected: str | None) -> None:
    assert casing.casing(stem) == expected


@pytest.mark.parametrize(
    ("path", "target", "expected"),
    [
        ("src/tob-declaration.tsx", "PascalCase", "TobDeclaration.tsx"),
        ("src/TobBlock.module.css", "kebab-case", "tob-block.module.css"),
        ("src/export_lines.ts", "camelCase", "exportLines.ts"),
    ],
)
def test_a_renamed_file_keeps_its_extensions(path: str, target: str, expected: str) -> None:
    assert casing.renamed(path, target) == expected


def _roled(*names: str, role: str = "component") -> list[FileRole]:
    return [FileRole(f"src/{name}", role) for name in names]


def test_an_outlier_needs_three_siblings_and_three_quarters() -> None:
    three = _roled("Aa.tsx", "Bb.tsx", "Cc.tsx", "d-e.tsx")
    two = _roled("Aa.tsx", "Bb.tsx", "d-e.tsx")
    split = _roled("Aa.tsx", "Bb.tsx", "Cc.tsx", "d-e.tsx", "f-g.tsx")
    loose = _roled("Aa.tsx", "Bb.tsx", "Cc.tsx", "model.tsx", "d-e.tsx")

    assert [item.path for item, _, _ in casing.outliers(three)] == ["src/d-e.tsx"]
    assert casing.outliers(two) == []
    assert casing.outliers(split) == []
    assert [item.path for item, _, _ in casing.outliers(loose)] == ["src/d-e.tsx"]


def test_tests_and_other_roles_are_not_compared() -> None:
    files = [
        *_roled("A.test.tsx", "B.test.tsx", "C.test.tsx", "d-e.test.tsx", role="test"),
        *_roled("A.tsx", "B.tsx", "C.tsx"),
        *_roled("d-e.ts", role="logic"),
    ]

    assert casing.outliers(files) == []


# -- configuration and views -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("toml", "message"),
    [
        ("[roles]\nmin_files = 0\n", "roles.min_files"),
        ("[roles]\nmin_minority = true\n", "roles.min_minority"),
        ('[roles]\nio_modules = ["("]\n', "roles.io_modules[0]"),
        ('[roles]\ndefine = [{ name = "Model", include = ["a/"] }]\n', "roles.define[0].name"),
        ('[roles]\ndefine = [{ name = "m", include = ["a/"], side = "up" }]\n', "define[0].side"),
        ('[roles]\ndefine = [{ name = "m" }]\n', "roles.define[0].include"),
        ('[roles]\ndefine = [{ name = "m", include = ["a/"], kind = 1 }]\n', "unknown key"),
    ],
)
def test_invalid_role_configuration_names_the_key(tmp_path: Path, toml: str, message: str) -> None:
    (tmp_path / "open-axis.toml").write_text(toml)

    with pytest.raises(ConfigError, match=re.escape(message)):
        load_config(tmp_path, environ={})


def test_role_settings_come_from_configuration(tmp_path: Path) -> None:
    (tmp_path / "open-axis.toml").write_text(
        "[roles]\nmin_files = 4\nneutral = []\n"
        'define = [{ name = "page", include = ["app/**/page.tsx"], side = "view" }]\n'
    )

    settings = settings_of(load_config(tmp_path, environ={}))

    assert (settings.min_files, settings.min_minority, settings.neutral) == (4, 2, ())
    assert settings.defined == (Defined("page", ("app/**/page.tsx",), (), "view"),)
    assert len(settings.io_modules) == len(ROLE_IO_MODULES)


def _repository(git_repo: GitRepo) -> Path:
    files = {
        path.relative_to(FIXTURE).as_posix(): path.read_text()
        for path in sorted(FIXTURE.rglob("*"))
        if path.is_file() and path.name != "expected.json"
    }
    return git_repo({"open-axis.toml": '[project]\nsource_roots = ["src"]\n', **files})


def test_every_analysis_reports_the_role_findings(git_repo: GitRepo) -> None:
    repo = _repository(git_repo)

    result = analyse_repository(
        repo, load_config(repo, environ={}), load_model(), findings_models=()
    )

    assert {finding.rule for finding in result.findings} >= {
        "architecture/mixed-roles",
        "maintainability/mixed-role-file",
        "maintainability/file-name-casing",
    }


def test_architecture_views_list_roles_and_mixed_directories(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    from open_axis.agents.mcp import repository_server  # noqa: PLC0415

    repo = _repository(git_repo)
    response = repository_server(repo).handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "architecture_get_findings", "arguments": {}},
        }
    )
    assert main(["-C", str(repo), "architecture", "findings", "--path", "src/lib"]) == 0
    cli: dict[str, Any] = json.loads(capsys.readouterr().out)
    assert main(["-C", str(repo), "architecture", "roles", "src/components/taxes"]) == 0
    text = capsys.readouterr().out
    assert main(["-C", str(repo), "architecture", "roles", "--format", "json"]) == 0
    view: dict[str, Any] = json.loads(capsys.readouterr().out)

    assert response is not None
    [mixed] = response["result"]["structuredContent"]["mixed_roles"]
    assert mixed.pop("id").startswith("sha256:")
    assert mixed == {
        "path": "src/components/taxes",
        "severity": "medium",
        "code_files": 11,
        "sides": {"model": 2, "view": 9},
        "move": ["src/components/taxes/export-lines.ts", "src/components/taxes/model.ts"],
        "destinations": {"model": "src/components/taxes/model"},
        "status": "RAW",
    }
    assert cli["mixed_roles"] == []
    assert text.splitlines()[0] == "src/components/taxes  mixed roles"
    assert "  hook       model.ts  (adapter 1, hook 2, logic 3)" in text
    assert [directory["path"] for directory in view["directories"]] == [
        "src/components/plan/model",
        "src/components/taxes",
        "src/lib",
    ]
    model = next(
        item
        for directory in view["directories"]
        for item in directory["files"]
        if item["path"].endswith("taxes/model.ts")
    )
    assert (model["role"], model["side"], model["exports"][0]) == (
        "hook",
        "model",
        {"name": "usePerson", "line": 5, "role": "hook"},
    )
