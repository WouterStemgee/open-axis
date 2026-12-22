"""File roles, the mixed-roles finding and split proposals agree about a directory, and a proposal
does not lead to a cycle or a directory that exists (SPEC §9.2.8, §9.2.9, ADR 0038)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from conftest import GitRepo
from open_axis.cli.cli import EXIT_OK, main
from open_axis.core.findings import RULES
from open_axis.dependencies import javascript

Run = Callable[..., Any]  # Any: the JSON a command printed
TAXES = "src/components/taxes"


@pytest.fixture
def run(capsys: pytest.CaptureFixture[str]) -> Run:
    def command(repo: Path, *args: str) -> Any:
        capsys.readouterr()  # what earlier commands printed
        assert main(["-C", str(repo), *args]) == EXIT_OK
        return json.loads(capsys.readouterr().out)

    return command


def _split(run: Run, repo: Path, path: str) -> dict[str, Any]:
    view: dict[str, Any] = run(repo, "architecture", "split", path, "--format", "json")
    return view


def _view(name: str, *uses: str) -> str:
    imports = "".join(f'import {{ {use} }} from "./{use}";\n' for use in uses)
    body = "".join(f"<{use} />" if use[0].isupper() else f"{{{use}(1)}}" for use in uses)
    return f"{imports}export function {name}() {{\n  return <div>{body}</div>;\n}}\n"


def _logic(name: str) -> str:
    return f"export function {name}(value: number) {{\n  return value + 1;\n}}\n"


# -- one answer for a directory -------------------------------------------------------------------

DIRECTORY = {
    f"{TAXES}/Overview.tsx": _view("Overview", "Block", "rates"),
    f"{TAXES}/Block.tsx": _view("Block", "rates"),
    f"{TAXES}/Report.tsx": _view("Report", "Table"),
    f"{TAXES}/Table.tsx": _view("Table"),
    f"{TAXES}/Export.tsx": _view("Export"),
    f"{TAXES}/rates.ts": _logic("rates"),
    f"{TAXES}/useTax.ts": 'import { useState } from "react";\n'
    "export function useTax() {\n  return useState(0);\n}\n",
    # Logic by its role, but it lists the views: moved, the model would depend on them.
    f"{TAXES}/registry.ts": 'import { Report } from "./Report";\nimport { Table } from "./Table";\n'
    "export const parts = () => [Report, Table];\n",
}
FEATURE_FIRST = {f"src/components/plan/model/{n}.ts": _logic(n) for n in ("due", "next")}
ROLE_FIRST = {
    f"src/hooks/{feature}/{n}.ts": _logic(n) for feature in ("plan", "home") for n in ("due", "eta")
}


@pytest.mark.parametrize(
    ("elsewhere", "destination", "words"),
    [
        ({}, f"{TAXES}/model", "into a subdirectory such as model/."),
        (FEATURE_FIRST, f"{TAXES}/model", "such as model/, a name this repository already uses"),
        (ROLE_FIRST, "src/hooks/taxes", "into src/hooks/taxes/, where this repository keeps them"),
    ],
)
def test_the_finding_its_view_and_the_split_send_files_to_one_place(
    git_repo: GitRepo, run: Run, *, elsewhere: dict[str, str], destination: str, words: str
) -> None:
    repo = git_repo({**DIRECTORY, **elsewhere})
    moving = [f"{TAXES}/rates.ts", f"{TAXES}/useTax.ts"]

    found = run(repo, "findings", "--model", "architecture", "--format", "json")
    [finding] = [item for item in found if item["rule"] == "architecture/mixed-roles"]
    [mixed] = run(repo, "architecture", "findings")["mixed_roles"]
    groups = {tuple(group["files"]): group for group in _split(run, repo, TAXES)["groups"]}

    assert words in finding["message"]
    assert mixed["move"] == moving
    assert mixed["destinations"] == {"model": destination}
    assert groups[tuple(moving)]["path"] == destination


def test_the_guidance_leaves_the_place_to_the_finding() -> None:
    guidance = RULES["architecture/mixed-roles"].guidance
    assert "the finding names" in guidance
    assert "model/" not in guidance


def test_a_directory_of_logic_sends_its_views_away_in_both(git_repo: GitRepo, run: Run) -> None:
    files = {f"src/tax/{n}.ts": _logic(n) for n in ("rates", "years", "shares", "limits")}
    files |= {f"src/tax/{n}.tsx": _view(n) for n in ("Card", "Tip")}
    repo = git_repo(files)

    [mixed] = run(repo, "architecture", "findings")["mixed_roles"]
    groups = {group["path"]: group["files"] for group in _split(run, repo, "src/tax")["groups"]}

    assert mixed["destinations"] == {"view": "src/tax/ui"}
    assert groups["src/tax/ui"] == mixed["move"] == ["src/tax/Card.tsx", "src/tax/Tip.tsx"]


# -- hooks that are views -------------------------------------------------------------------------


def _step(name: str, body: str) -> str:
    return (
        'import { useState } from "react";\n'
        "function Row() {\n  return <tr />;\n}\n"
        f"export function {name}() {{\n  const [open] = useState(false);\n  {body}\n}}\n"
    )


def test_a_hook_that_returns_a_screen_is_a_view(git_repo: GitRepo, run: Run) -> None:
    steps = {
        "src/steps/Money.tsx": _step("useMoneyStep", "return { body: <div>{open}</div> };"),
        "src/steps/Plan.tsx": _step("usePlanStep", "return { body: shown(open) };")
        + "function shown(open: boolean) {\n  return open ? <Row /> : null;\n}\n",
        "src/steps/useOpen.tsx": _step("useOpen", "return open;"),
    }
    repo = git_repo({**{f"src/steps/{n}.tsx": _view(n) for n in "ABCD"}, **steps})

    [directory] = run(repo, "architecture", "roles", "--format", "json")["directories"]
    roles = {Path(item["path"]).name: item["role"] for item in directory["files"]}
    found = run(repo, "findings", "--format", "json", "--limit", "100")

    assert (roles["Money.tsx"], roles["Plan.tsx"], roles["useOpen.tsx"]) == (
        *("component", "component"),
        "hook",
    )
    rules = {item["rule"] for item in found}
    assert not rules & {"architecture/mixed-roles", "maintainability/file-name-casing"}


def test_a_hook_file_that_is_a_view_keeps_its_hook_name(git_repo: GitRepo, run: Run) -> None:
    hook = _step("useMoney", "return <Row />;")
    repo = git_repo(
        {
            **{f"src/steps/Step{n}.tsx": _view(f"Step{n}") for n in "ABCD"},
            "src/steps/useMoney.tsx": hook,
        }
    )

    found = run(repo, "findings", "--format", "json", "--limit", "100")

    assert "maintainability/file-name-casing" not in {item["rule"] for item in found}


# -- proposals that can be followed ---------------------------------------------------------------


def _py(*uses: str) -> str:
    imports = "".join(f"from {use} import run as {use.rpartition('.')[2]}\n" for use in uses)
    calls = "".join(f"    {use.rpartition('.')[2]}()\n" for use in uses)
    return f"{imports}\n\ndef run():\n{calls or '    pass'}\n"


def test_no_merge_closes_a_cycle_through_an_existing_subdirectory(
    git_repo: GitRepo, run: Run
) -> None:
    # accounts uses brokers/, which uses sheet: together they would depend on brokers and back.
    files = {
        "core/accounts.py": _py("core.sheet", "core.brokers.parse"),
        "core/sheet.py": _py(),
        "core/brokers/parse.py": _py("core.sheet"),
    }
    repo = git_repo(files)

    view = _split(run, repo, "core")

    assert [group["files"] for group in view["groups"]] == []
    assert view["cycle_free"] is True


def test_a_grouping_is_checked_against_existing_subdirectories(
    git_repo: GitRepo, run: Run, tmp_path: Path
) -> None:
    repo = git_repo(
        {
            "core/accounts.py": _py("core.sheet", "core.brokers.parse"),
            "core/sheet.py": _py(),
            "core/brokers/parse.py": _py("core.sheet"),
        }
    )
    grouping = tmp_path / "grouping.toml"
    grouping.write_text('money = ["accounts", "sheet"]\n', encoding="utf-8")

    view = run(
        repo, *("architecture", "split", "core", "--check", str(grouping), "--format", "json")
    )

    assert view["cycle_free"] is False
    assert {
        frozenset((line["source"], line["target"])) for line in view["dependencies"]["lines"]
    } == {frozenset(("money", "core/brokers"))}


def test_cycles_between_existing_subdirectories_are_not_the_proposals(
    git_repo: GitRepo, run: Run
) -> None:
    files = {
        "core/tax_rates.py": _py(),
        "core/tax_rows.py": _py("core.tax_rates"),
        "core/a/one.py": _py("core.b.two"),
        "core/b/two.py": _py("core.a.one"),
    }
    repo = git_repo(files)

    view = _split(run, repo, "core")

    assert [group["name"] for group in view["groups"]] == ["tax"]
    assert (view["cycle_free"], view["dependencies"]["violations"]) == (True, [])


@pytest.mark.parametrize("existing", ["orders", "Orders"])
def test_a_group_named_like_a_subdirectory_goes_into_it(
    git_repo: GitRepo, run: Run, capsys: pytest.CaptureFixture[str], existing: str
) -> None:
    repo = git_repo(
        {
            "shop/orders_store.py": _py(),
            "shop/orders_view.py": _py("shop.orders_store"),
            f"shop/{existing}/totals.py": _py(),
        }
    )

    [group] = _split(run, repo, "shop")["groups"]
    assert main(["-C", str(repo), "architecture", "split", "shop"]) == EXIT_OK

    assert (group["name"], group["path"], group["existing"]) == (existing, f"shop/{existing}", True)
    assert f"{existing}/ (exists: move them into it)" in capsys.readouterr().out


# -- groups that hold together --------------------------------------------------------------------


def _alike(name: str) -> str:
    """Modules that resemble each other in wording and never use each other."""
    return (
        f"def {name}_invoice_reader(invoice, ledger):\n"
        "    ledger_total = invoice.ledger_total\n    return ledger_total + ledger.balance\n"
    )


def test_modules_that_only_resemble_each_other_have_no_good_split(
    git_repo: GitRepo, run: Run
) -> None:
    names = ("ada", "basic", "cobol", "delphi", "eiffel", "forth")
    hub = "".join(f"from readers.{n} import {n}_invoice_reader\n" for n in names)
    hub += "\n\ndef readers():\n    return [" + ", ".join(f"{n}_invoice_reader" for n in names)
    repo = git_repo({**{f"readers/{n}.py": _alike(n) for n in names}, "app/main.py": hub + "]\n"})

    view = _split(run, repo, "readers")

    assert view["groups"] == []
    assert view["note"].startswith("no good split: ")


def test_translation_catalogues_do_not_make_a_directory_flat(git_repo: GitRepo, run: Run) -> None:
    def files(folder: str) -> dict[str, str]:
        return {
            f"{folder}/part{n:02}.ts": f'export const part = {{ title: "Title {n}" }};\n'
            for n in range(12)
        }

    repo = git_repo({**files("src/i18n/nl"), **files("src/parts")})

    found = run(repo, "findings", "--model", "architecture", "--format", "json")
    ratings = run(repo, "ratings", "--format", "json")

    flat = [item for item in found if item["rule"] == "architecture/code-breakdown"]
    assert [item["location"]["component"] for item in flat] == ["src/parts"]
    assert [row["path"] for row in ratings["architecture"]["flat"]] == ["src/parts"]


# -- the cache -------------------------------------------------------------------------------------


def test_roles_are_read_once_per_content(
    git_repo: GitRepo, run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = git_repo(DIRECTORY)
    first = run(repo, "architecture", "roles", "--format", "json")

    def parsed(*_args: object) -> None:
        raise AssertionError("a file was parsed again")

    monkeypatch.setattr(javascript, "parse", parsed)
    monkeypatch.setattr("open_axis.roles.javascript.parser", parsed)

    assert run(repo, "architecture", "roles", "--format", "json") == first


def test_the_io_modules_of_a_project_are_part_of_the_key(git_repo: GitRepo, run: Run) -> None:
    source = 'import { send } from "@acme/wire";\nexport const save = () => send(1);\n'
    repo = git_repo({"src/save.ts": source})
    before = run(repo, "architecture", "roles", "--format", "json")
    (repo / "open-axis.toml").write_text('[roles]\nio_modules = ["^@acme/"]\n', encoding="utf-8")
    after = run(repo, "architecture", "roles", "--format", "json")

    assert [view["directories"][0]["files"][0]["role"] for view in (before, after)] == [
        "logic",
        "adapter",
    ]
