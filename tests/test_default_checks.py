"""What a check covers when nobody names models: the README's promise, through every entry point
(SPEC §11.1, §12.2)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from conftest import GitRepo, commit, write
from open_axis.agents.hooks import run_hook
from open_axis.agents.mcp import repository_server
from open_axis.cli.cli import EXIT_OK, main

# Assembled at run time, so Open Axis's own scan of this file finds nothing.
_SHELL = "os.sys" + 'tem("pay " + name)'
_LOAD = "pick" + "le.loads(name)"
UNSAFE = (
    f"import os\nimport pickle\n\nfrom ui.view import show\n\n\n"
    f"def total(name):\n    {_SHELL}\n    show()\n    return {_LOAD}\n"
)
INTRODUCED = {
    "security/open-axis/command-injection",
    "security/open-axis/unsafe-deserialization",
    "architecture/cyclic-dependency",
}


@pytest.fixture
def repo(git_repo: GitRepo) -> Path:
    path = git_repo(
        {
            "open-axis.toml": '[project]\nsource_roots = ["src"]\n',
            "src/shop/pay.py": "def total(name):\n    return name\n",
            "src/ui/view.py": "from shop.pay import total\n\n\ndef show():\n    return total(1)\n",
        }
    )
    _hook(path, "session-start")
    return path


def _hook(repo: Path, event: str) -> dict[str, Any]:
    output = run_hook(event, "claude-code", json.dumps({"session_id": "s", "cwd": str(repo)}), {})
    parsed: dict[str, Any] = json.loads(output) if output.strip() else {}
    return parsed


def _check(repo: Path, capsys: pytest.CaptureFixture[str], *options: str) -> dict[str, Any]:
    assert main(["-C", str(repo), "check", "--format", "json", *options]) == EXIT_OK
    data: dict[str, Any] = json.loads(capsys.readouterr().out)
    return data


def test_the_stop_hook_reports_security_and_cycles(repo: Path) -> None:
    write(repo, {"src/shop/pay.py": UNSAFE})

    reason = _hook(repo, "stop")["reason"]

    assert "src/shop/pay.py:8" in reason
    assert "src/shop/pay.py:10" in reason
    assert "allow-list" in reason  # the guidance for command-injection
    assert "cycle" in reason


def test_check_and_the_mcp_tool_cover_the_same(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, {"src/shop/pay.py": UNSAFE})
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "check_changes", "arguments": {}},
    }

    cli = _check(repo, capsys)
    response = repository_server(repo).handle(request)
    assert response is not None
    mcp = response["result"]["structuredContent"]

    for result in (cli, mcp):
        assert {finding["rule"] for finding in result["findings"]} >= INTRODUCED
        assert [verdict["model"] for verdict in result["verdicts"]] == [
            "maintainability",
            "security",
            "open-source",
        ]


def test_check_says_what_it_did_not_cover_unless_models_are_named(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    named = _check(repo, capsys, "--models", "maintainability")

    assert any(
        note.startswith("not checked: reliability") for note in _check(repo, capsys)["notes"]
    )
    assert named["notes"] == []
    assert [verdict["model"] for verdict in named["verdicts"]] == ["maintainability"]


def test_a_new_dependency_without_a_cycle_is_left_to_the_architecture_model(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, {"src/jobs/run.py": "from shop.pay import total\n\n\ndef go():\n    total(1)\n"})

    assert _check(repo, capsys)["findings"] == []
    assert [f["rule"] for f in _check(repo, capsys, "--models", "architecture")["findings"]] == [
        "architecture/new-dependency"
    ]


def test_a_dependency_the_team_forbade_is_reported(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rule = '[architecture]\nrules = [{ from = "^src/jobs/", to = "^src/shop/" }]\n'
    write(repo, {"open-axis.toml": f'[project]\nsource_roots = ["src"]\n\n{rule}'})
    commit(repo, "rule")
    write(repo, {"src/jobs/run.py": "from shop.pay import total\n\n\ndef go():\n    total(1)\n"})

    assert [finding["rule"] for finding in _check(repo, capsys)["findings"]] == [
        "architecture/undesirable-dependency"
    ]


def test_the_stop_hook_runs_the_models_the_repository_chose(repo: Path) -> None:
    config = '[project]\nsource_roots = ["src"]\n\n[agent]\nmodels = ["maintainability"]\n'
    write(repo, {"open-axis.toml": config, "src/shop/pay.py": UNSAFE})

    reason = _hook(repo, "stop")["reason"]

    assert "cycle" in reason
    assert "allow-list" not in reason


def test_an_unknown_model_in_the_configuration_is_an_error(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, {"open-axis.toml": '[agent]\nmodels = ["privacy"]\n'})

    assert main(["-C", str(repo), "check"]) != EXIT_OK
    assert "agent.models: unknown model 'privacy'" in capsys.readouterr().err


def test_every_checked_model_gets_its_file(repo: Path, tmp_path: Path) -> None:
    write(repo, {"src/shop/pay.py": UNSAFE})
    out = tmp_path / "out"

    assert main(["-C", str(repo), "check", "--out", str(out)]) == EXIT_OK

    assert {path.stem for path in out.glob("*.json")} == {
        "architecture",  # its cycle, without a verdict
        "maintainability",
        "open-source",
        "security",
    }
    architecture = json.loads((out / "architecture.json").read_text(encoding="utf-8"))
    assert [finding["rule"] for finding in architecture["findings"]] == [
        "architecture/cyclic-dependency"
    ]
