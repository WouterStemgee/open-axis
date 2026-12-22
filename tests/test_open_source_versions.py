"""Several versions of one package in one repository: one finding per package and risk, and notes
that agree with what ran (SPEC §9.5.1, §9.5.3, §10.3, ADR 0037)."""

from __future__ import annotations

import json
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from conftest import GitRepo, write
from open_axis.agents.mcp import repository_server
from open_axis.cli.cli import EXIT_OK, main

ADVISORY = {
    "id": "GHSA-test-0002",
    "summary": "A test advisory with a fix per release line",
    "severity": [{"type": "CVSS_V3", "score": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"}],
    "affected": [
        {
            "package": {"ecosystem": "npm", "name": "semver"},
            "ranges": [
                {
                    "type": "SEMVER",
                    "events": [
                        {"introduced": "6.0.0"},
                        {"fixed": "6.3.1"},
                        {"introduced": "7.0.0"},
                        {"fixed": "7.5.2"},
                    ],
                }
            ],
        }
    ],
    "database_specific": {"severity": "CRITICAL"},
}


def _lock(dependencies: dict[str, dict[str, Any]]) -> str:
    direct = {"root-a": "1.0.0"}
    packages = {
        "": {"dependencies": direct},
        "node_modules/root-a": {"version": "1.0.0", "license": "MIT"},
        **dependencies,
    }
    return json.dumps({"lockfileVersion": 3, "packages": packages})


SEMVERS: dict[str, dict[str, Any]] = {
    "node_modules/root-a": {
        "version": "1.0.0",
        "license": "MIT",
        "dependencies": {"semver": "^7", "nested": "^1"},
    },
    "node_modules/nested": {
        "version": "1.0.0",
        "license": "MIT",
        "dependencies": {"semver": "^6"},
    },
    "node_modules/semver": {"version": "6.0.0", "license": "MIT"},
    "node_modules/root-a/node_modules/semver": {"version": "7.0.0", "license": "MIT"},
}
FILES = {
    "package.json": '{"dependencies": {"root-a": "1.0.0"}}',
    "package-lock.json": _lock(SEMVERS),
    "app.js": "module.exports = 1;\n",
}


def _database(repo: Path) -> None:
    (repo / "osv" / "npm").mkdir(parents=True)
    with zipfile.ZipFile(repo / "osv" / "npm" / "all.zip", "w") as archive:
        archive.writestr("GHSA-test-0002.json", json.dumps(ADVISORY))


def _json(capsys: pytest.CaptureFixture[str], repo: Path, *args: str) -> Any:
    capsys.readouterr()
    assert main(["-C", str(repo), *args, "--format", "json"]) == EXIT_OK
    return json.loads(capsys.readouterr().out)


@pytest.fixture
def scanned(git_repo: GitRepo) -> Path:
    repo = git_repo({**FILES, "open-axis.toml": '[open_source]\nosv_database = "osv"\n'})
    _database(repo)
    return repo


def test_two_vulnerable_versions_are_one_finding_per_advisory(
    scanned: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    found = _json(capsys, scanned, "findings")
    ratings = _json(capsys, scanned, "ratings")

    vulnerable = {item["model"]: item for item in found if "semver" in item["message"]}
    assert vulnerable["open-source"]["message"] == (
        "pkg:npm/semver (6.0.0, 7.0.0): GHSA-test-0002 (critical), "
        "6.0.0 fixed in 6.3.1, 7.0.0 fixed in 7.5.2."
    )
    assert vulnerable["security"]["message"].startswith(
        "pkg:npm/semver (6.0.0, 7.0.0) has known vulnerability GHSA-test-0002; "
    )
    assert ratings["security"]["open_findings"] == {"critical": 1}
    counts = Counter(item["fingerprint"] for item in found)
    assert max(counts.values()) == 1


def test_a_change_that_adds_two_vulnerable_versions_has_one_finding(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = git_repo(
        {
            **FILES,
            "package-lock.json": _lock({}),
            "open-axis.toml": '[open_source]\nosv_database = "osv"\n',
        }
    )
    _database(repo)
    write(repo, {"package-lock.json": FILES["package-lock.json"]})

    report = _json(capsys, repo, "check", "--models", "open-source")

    assert [item["rule"] for item in report["findings"]] == ["open-source/vulnerability"]


def test_the_note_on_transitive_dependencies_agrees_with_what_ran(
    scanned: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with_database = _json(capsys, scanned, "open-source")["notes"]
    write(scanned, {"open-axis.toml": ""})
    without = _json(capsys, scanned, "open-source")["notes"]

    assert any(note.startswith("3 transitive dependencies: scanned for") for note in with_database)
    assert "not scanned for vulnerabilities: 3 transitive dependencies" in without
    assert not any("scanned for vulnerabilities only" in note for note in without)


def test_the_command_and_the_tool_give_the_same_risks(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    lock = _lock({"node_modules/root-a": {"version": "1.0.0", "license": "AGPL-3.0-only"}})
    exclude = '[[open_source.exclude]]\nlicense = "AGPL-3.0-only"\nreason = "bought a license"\n'
    repo = git_repo({**FILES, "package-lock.json": lock, "open-axis.toml": exclude})

    command = _json(capsys, repo, "open-source")
    response = repository_server(repo).handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "opensource_get_risks", "arguments": {"risk_min": "none"}},
        }
    )

    assert response is not None
    tool = response["result"]["structuredContent"]
    [row], [same] = command["dependencies"], tool["dependencies"]
    assert (row["risks"]["license"], row["excluded"]) == ("critical", ["license"])
    assert (same["risks"], same["excluded"]) == (row["risks"], row["excluded"])
    assert tool["risks"] == command["risks"]
