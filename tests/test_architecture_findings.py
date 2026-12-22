"""What the architecture findings say about a repository, through the commands and the MCP server:
one finding per configured rule, each dependency reported once, triage that survives, and paths
that must exist (SPEC §9.2.7, §10.3, §10.4, §12.6, ADR 0037)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from conftest import GitRepo, write
from open_axis.agents.mcp import repository_server
from open_axis.cli.cli import EXIT_FAIL_ON, EXIT_OK, EXIT_USAGE, main

Run = Callable[..., Any]  # Any: the JSON a command printed

RULES = """
[architecture]
rules = [
  { from = "^src/ui/", to = "^src/db/", reason = "UI goes through services" },
  { from = "^src/ui/", to = "^src/secret/" },
]
"""


def _uses(module: str, name: str) -> str:
    return f"from src.{module} import {name}\n\n\ndef use():\n    return {name}()\n"


def _defines(name: str) -> str:
    return f"def {name}():\n    return 1\n"


ONE_COMPONENT = {
    "open-axis.toml": RULES,
    "src/db/store.py": _defines("load"),
    "src/secret/keys.py": _defines("key"),
    "src/ui/a.py": _uses("db.store", "load"),
    "src/ui/b.py": _defines("draw"),
}


@pytest.fixture
def run(capsys: pytest.CaptureFixture[str]) -> Run:
    """Run a command that prints JSON in a repository."""

    def command(repo: Path, *args: str) -> Any:
        capsys.readouterr()  # what earlier commands printed
        assert main(["-C", str(repo), *args]) == EXIT_OK
        return json.loads(capsys.readouterr().out)

    return command


def _findings(run: Run, repo: Path) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = run(
        repo, "findings", "--model", "architecture", "--format", "json", "--limit", "100"
    )
    return found


def _check(run: Run, repo: Path) -> dict[str, Any]:
    report: dict[str, Any] = run(repo, "check", "--models", "architecture", "--format", "json")
    return report


def _tool(repo: Path, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    response = repository_server(repo).handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    )
    assert response is not None
    result: dict[str, Any] = response["result"]
    return result


# -- one finding per configured rule -------------------------------------------------------------


def test_two_rules_broken_within_one_component_are_two_findings(
    git_repo: GitRepo, run: Run
) -> None:
    repo = git_repo({**ONE_COMPONENT, "src/ui/b.py": _uses("secret.keys", "key")})

    found = {item["location"]["path"]: item for item in _findings(run, repo)}

    assert set(found) == {"src/ui/a.py", "src/ui/b.py"}
    assert found["src/ui/a.py"]["message"] == (
        "The dependency of src/ui/a.py on src/db/store.py (1 reference within component src) "
        "matches an undesirable dependency (architecture rule 1: "
        '"""UI goes through services""").'
    )
    assert "(architecture rule 2)" in found["src/ui/b.py"]["message"]


def test_accepting_one_rules_finding_does_not_accept_another_rules(
    git_repo: GitRepo, run: Run
) -> None:
    repo = git_repo(ONE_COMPONENT)
    [finding] = _findings(run, repo)
    _accept(repo, finding["fingerprint"])
    write(repo, {"src/ui/c.py": _uses("secret.keys", "key")})

    status = {item["location"]["path"]: item["status"] for item in _findings(run, repo)}

    assert status == {"src/ui/a.py": "ACCEPTED", "src/ui/c.py": "RAW"}


def _accept(repo: Path, fingerprint: str) -> None:
    with (repo / ".git" / "config").open("a", encoding="utf-8") as config:
        config.write("[user]\n\tname = Test\n\temail = test@example.com\n")
    evidence = ["--evidence", "src/ui/a.py:1 kept on purpose for now."]
    assert (
        main(["-C", str(repo), "triage", fingerprint, "--status", "ACCEPTED", *evidence]) == EXIT_OK
    )


def test_the_check_points_at_the_file_that_breaks_the_other_rule(
    git_repo: GitRepo, run: Run
) -> None:
    repo = git_repo(ONE_COMPONENT)
    write(repo, {"src/ui/c.py": _uses("secret.keys", "key")})

    [finding] = _check(run, repo)["findings"]

    assert (finding["change"], finding["location"]["path"]) == ("introduced", "src/ui/c.py")
    assert finding["message"].endswith("(from src/ui/c.py); architecture rule 2.")


def test_the_check_points_at_the_new_file_when_a_rule_is_broken_again(
    git_repo: GitRepo, run: Run
) -> None:
    repo = git_repo(ONE_COMPONENT)
    write(repo, {"src/ui/z.py": _uses("db.store", "load")})

    [finding] = _check(run, repo)["findings"]

    assert (finding["change"], finding["location"]["path"]) == ("worsened", "src/ui/z.py")
    assert finding["measure"]["base_value"] == 1


def test_breaking_another_rule_instead_is_reported_and_fails_on_architecture(
    git_repo: GitRepo, run: Run
) -> None:
    repo = git_repo(ONE_COMPONENT)
    write(repo, {"src/ui/a.py": _uses("secret.keys", "key")})

    report = _check(run, repo)
    exit_code = main(
        ["-C", str(repo), "check", "--models", "architecture", "--fail-on", "architecture"]
    )

    [introduced] = [item for item in report["findings"] if item["change"] == "introduced"]
    assert "architecture rule 2" in introduced["message"]
    assert exit_code == EXIT_FAIL_ON


def test_a_renamed_file_that_breaks_the_same_rule_is_no_drift(git_repo: GitRepo, run: Run) -> None:
    repo = git_repo(ONE_COMPONENT)
    (repo / "src/ui/a.py").rename(repo / "src/ui/renamed.py")

    assert _check(run, repo)["findings"] == []


def test_the_order_and_the_reason_of_rules_do_not_change_a_fingerprint(
    git_repo: GitRepo, run: Run
) -> None:
    repo = git_repo(ONE_COMPONENT)
    [before] = _findings(run, repo)
    swapped = (
        '[architecture]\nrules = [\n  { from = "^src/ui/", to = "^src/secret/" },\n'
        '  { from = "^src/ui/", to = "^src/db/", reason = "Another wording" },\n]\n'
    )
    write(repo, {"open-axis.toml": swapped})

    [after] = _findings(run, repo)

    assert after["fingerprint"] == before["fingerprint"]
    assert "architecture rule 2" in after["message"]


def test_the_view_names_the_rule_its_reason_and_the_findings_status(
    git_repo: GitRepo, run: Run
) -> None:
    repo = git_repo(ONE_COMPONENT)
    [finding] = _findings(run, repo)
    _accept(repo, finding["fingerprint"])

    [row] = _tool(repo, "architecture_get_findings", {})["structuredContent"]["dependencies"]

    assert (row["id"], row["status"]) == (finding["fingerprint"], "ACCEPTED")
    assert row["configured_rule"] == "architecture rule 1"
    assert row["reason"] == '"""UI goes through services"""'


# -- each dependency once -------------------------------------------------------------------------

# `shared` is used by four modules and imports `screens`, which uses four others and `shared`.
CYCLE = {
    **{f"user{n}/use.py": f"from shared.base import base\n\nX{n} = base()\n" for n in range(4)},
    **{f"lib{n}/lib.py": f"def lib{n}():\n    return {n}\n" for n in range(4)},
    "shared/base.py": "def base():\n    return 1\n",
    "shared/bad.py": "from screens.main_screen import show\n\nY = show()\n",
    "screens/main_screen.py": "".join(f"from lib{n}.lib import lib{n}\n" for n in range(4))
    + "\n\ndef show():\n    return "
    + " + ".join(f"lib{n}()" for n in range(4))
    + "\n",
}
BACK = {
    "screens/back.py": "from shared.base import base\n\nZ = base()\n",
}


def _rules_at(found: list[dict[str, Any]], path: str) -> list[str]:
    return sorted(item["rule"] for item in found if item["location"]["path"] == path)


def test_a_dependency_on_a_less_stable_component_is_unstable(git_repo: GitRepo, run: Run) -> None:
    repo = git_repo(CYCLE)

    [row] = run(repo, "architecture", "findings")["unstable"]

    assert _rules_at(_findings(run, repo), "shared/bad.py") == ["architecture/unstable-dependency"]
    assert (row["source"], row["target"], row["status"]) == ("shared", "screens", "RAW")


def test_one_bad_import_on_a_cycle_is_one_architecture_finding(git_repo: GitRepo, run: Run) -> None:
    repo = git_repo({**CYCLE, **BACK})

    view = run(repo, "architecture", "findings")

    assert _rules_at(_findings(run, repo), "shared/bad.py") == ["architecture/cyclic-dependency"]
    assert view["unstable"] == []
    assert [(row["source"], row["less_stable_target"]) for row in view["dependencies"]] == [
        ("screens/back.py", False),
        ("shared/bad.py", True),
    ]


def test_an_import_that_breaks_a_rule_is_only_undesirable(git_repo: GitRepo, run: Run) -> None:
    layers = "[architecture]\nlayers = ['^screens/', '^shared/']\n"
    repo = git_repo({**CYCLE, **BACK, "open-axis.toml": layers})

    view = run(repo, "architecture", "findings")

    assert _rules_at(_findings(run, repo), "shared/bad.py") == [
        "architecture/undesirable-dependency"
    ]
    assert [row["rule"] for row in view["dependencies"]] == [
        "architecture/undesirable-dependency",
        "architecture/cyclic-dependency",
    ]


# -- triage ---------------------------------------------------------------------------------------


def _loose(count: int) -> dict[str, str]:
    return {f"src/pkg/m{n:02}.py": f"def f{n}():\n    return {n}\n" for n in range(count)}


MIXED = {
    **{f"src/view/V{n}.tsx": f"export const V{n} = () => <i>{n}</i>;\n" for n in range(5)},
    "src/view/model.ts": "export function add(a: number) {\n  return a + 1;\n}\n",
    "src/view/rates.ts": "export function rate(a: number) {\n  return a * 2;\n}\n",
}
STANDING = {  # rule -> files that raise it, and the file whose absence fixes it
    "architecture/code-breakdown": (_loose(11), "src/pkg/m00.py"),
    "architecture/mixed-roles": (MIXED, "src/view/rates.ts"),
    "architecture/unstable-dependency": (CYCLE, "shared/bad.py"),
    "architecture/cyclic-dependency": (CYCLE | BACK, "screens/back.py"),
    "architecture/undesirable-dependency": (ONE_COMPONENT, "src/ui/a.py"),
}


@pytest.mark.parametrize("rule", sorted(STANDING))
def test_an_accepted_finding_that_was_fixed_comes_back_raw(
    git_repo: GitRepo, run: Run, rule: str
) -> None:
    files, gone = STANDING[rule]
    repo = git_repo(files)
    finding = next(item for item in _findings(run, repo) if item["rule"] == rule)
    _accept(repo, finding["fingerprint"])

    (repo / gone).unlink()
    assert main(["-C", str(repo), "analyze"]) == EXIT_OK
    write(repo, {gone: files[gone]})

    ledger = (repo / ".open-axis" / "triage.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["status"] for line in ledger] == ["ACCEPTED", "FIXED"]
    again = {item["fingerprint"]: item["status"] for item in _findings(run, repo)}
    assert again[finding["fingerprint"]] == "RAW"


@pytest.mark.parametrize(
    ("rule", "commented", "earlier"),
    [
        ("architecture/code-breakdown", "src/pkg/m05.py", "src/pkg/a_first.py"),
        ("architecture/mixed-roles", "src/view/V3.tsx", "src/view/a.ts"),
    ],
)
def test_a_directory_is_accepted_from_any_of_its_own_files(
    git_repo: GitRepo, run: Run, *, rule: str, commented: str, earlier: str
) -> None:
    files, _ = STANDING[rule]
    mark = "#" if commented.endswith(".py") else "//"
    comment = f"{mark} open-axis: accept {rule} -- one file per case\n"
    repo = git_repo({**files, commented: files[commented] + comment})
    write(repo, {earlier: files[sorted(files)[-1]], "src/pkg/below/x.py": _defines("x")})

    [finding] = [item for item in _findings(run, repo) if item["rule"] == rule]

    assert finding["status"] == "ACCEPTED"


def test_a_comment_in_a_subdirectory_does_not_accept_the_directory(
    git_repo: GitRepo, run: Run
) -> None:
    comment = "# open-axis: accept architecture/code-breakdown -- one file per case\n"
    repo = git_repo({**_loose(11), "src/pkg/below/x.py": comment + _defines("x")})

    [finding] = _findings(run, repo)

    assert finding["status"] == "RAW"


# -- paths, folders and notes ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        ("findings", "--path"),
        ("worst", "--path"),
        ("roles",),
        ("internal",),
        ("deps",),
        ("split",),
        ("propose-layers",),
    ],
)
def test_an_unknown_path_is_a_usage_error(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str], command: tuple[str, ...]
) -> None:
    repo = git_repo(ONE_COMPONENT)

    assert main(["-C", str(repo), "architecture", *command, "src/nope"]) == EXIT_USAGE
    assert "src/nope" in capsys.readouterr().err


@pytest.mark.parametrize("tool", ["architecture_get_findings", "architecture_get_worst_dirs"])
def test_an_unknown_path_is_a_tool_error(git_repo: GitRepo, tool: str) -> None:
    repo = git_repo(ONE_COMPONENT)

    result = _tool(repo, tool, {"path": "src/nope"})

    assert result["isError"] is True
    assert "src/nope" in result["content"][0]["text"]


def test_a_path_is_written_in_any_usual_way(git_repo: GitRepo, run: Run) -> None:
    repo = git_repo({**ONE_COMPONENT, "docs/index.md": "# Hello\n"})

    totals = [
        run(repo, "architecture", "findings", "--path", path)["total"]
        for path in ("src/ui", "./src/ui/", "src/ui/a.py", ".", "docs", "src/secret")
    ]

    assert totals == [1, 1, 1, 1, 0, 0]


def test_a_subdirectory_gives_the_answer_of_its_repository(git_repo: GitRepo, run: Run) -> None:
    repo = git_repo(ONE_COMPONENT)

    for view in (["findings"], ["deps", "src/ui"], ["worst", "--format", "json"]):
        assert run(repo / "src" / "ui", "architecture", *view) == run(repo, "architecture", *view)


def test_outside_a_repository_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["-C", str(tmp_path), "architecture", "findings"]) == EXIT_USAGE
    assert "not a git repository" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("file", "table"),
    [("open-axis.toml", "[architecture]"), ("pyproject.toml", "[tool.open-axis.architecture]")],
)
def test_the_layer_snippet_fits_a_file_that_has_the_table(
    git_repo: GitRepo, run: Run, file: str, table: str
) -> None:
    settings = f"{table}\nutility = []\n"
    repo = git_repo({**CYCLE, file: settings})

    view = run(repo, "architecture", "propose-layers", "--format", "json")
    write(repo, {file: settings + view["snippet"]})

    assert view["snippet_place"] == f"in the {table} table of {file}"
    assert run(repo, "architecture", "findings")["rules"] > 0


def test_the_layer_snippet_can_be_appended_to_a_file_without_the_table(
    git_repo: GitRepo, run: Run
) -> None:
    settings = "[tool.open-axis.project]\nbase = 'main'\n"
    repo = git_repo({**CYCLE, "pyproject.toml": settings})

    view = run(repo, "architecture", "propose-layers", "--format", "json")
    write(repo, {"pyproject.toml": settings + view["snippet"]})

    assert view["snippet_place"] == "at the end of pyproject.toml"
    assert run(repo, "architecture", "findings")["rules"] > 0


# -- one top-level component ----------------------------------------------------------------------

# Two directories of one top-level component import each other; every unit is a line or two.
HIDDEN_CYCLE = {
    "src/a/one.py": "from src.b.two import two\n\n\ndef one():\n    return two\n",
    "src/b/two.py": "from src.a.one import one\n\n\ndef two():\n    return one\n",
}


def test_with_one_top_level_component_component_properties_are_not_measured(
    git_repo: GitRepo, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = git_repo(HIDDEN_CYCLE)

    ratings = run(repo, "ratings", "--format", "json")
    assert main(["-C", str(repo), "ratings"]) == EXIT_OK
    text = capsys.readouterr().out

    reason = (
        "only one top-level component: src; set project.source_roots or "
        "maintainability.component_depth to look inside it"
    )
    assert ratings["not_measured_reasons"] == dict.fromkeys(
        ("component_entanglement", "component_independence"), reason
    )
    # Hand-checked: every measured property is at its best, 5.5, and modularity is left out.
    assert ratings["sub_characteristics"] == {
        "analysability": 5.5,
        "modifiability": 5.5,
        "modularity": None,
        "reusability": 5.5,
        "testability": 5.5,
    }
    assert ratings["maintainability"] == pytest.approx(5.5)
    assert "  modularity               not measured\n" in text
    assert f"  component_independence   not measured ({reason})\n" in text
    assert "only one top-level component: src" in run(repo, "architecture", "findings")["note"]


def test_looking_inside_the_component_measures_them_and_finds_the_cycle(
    git_repo: GitRepo, run: Run
) -> None:
    repo = git_repo({**HIDDEN_CYCLE, "open-axis.toml": "[maintainability]\ncomponent_depth = 2\n"})

    ratings = run(repo, "ratings", "--format", "json")
    view = run(repo, "architecture", "findings")

    # Both modules are exposed, and of the 4 references between them the 2 of one direction close
    # the cycle.
    assert ratings["properties"]["component_independence"]["value"] == 0.0
    assert ratings["properties"]["component_entanglement"]["value"] == 50.0
    assert ratings["sub_characteristics"]["modularity"] < 5.5
    assert {row["rule"] for row in view["dependencies"]} == {"architecture/cyclic-dependency"}
    assert "only one" not in view["note"]


def test_the_unchecked_direction_is_described_in_one_way(
    git_repo: GitRepo, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = git_repo(CYCLE)

    note = run(repo, "architecture", "findings")["note"]
    assert main(["-C", str(repo), "ratings"]) == EXIT_OK

    assert "dependencies on less stable components" in note
    assert f"  {note}\n" in capsys.readouterr().out
