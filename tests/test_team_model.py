"""Team security models: a team's own CWE-to-category file (SPEC §9.3.2, §16)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from conftest import GitRepo, write
from open_axis.agents.mcp import repository_server
from open_axis.assessment.system import working_snapshot
from open_axis.core.config import ConfigError, load_config
from open_axis.core.findings import Finding, Location
from open_axis.core.model import load_model
from open_axis.security.cwe_ancestry import Ancestry
from open_axis.security.findings_models import analyse
from open_axis.security.security_models import categorize
from open_axis.security.team_model import load, model_for

MODEL: dict[str, Any] = {
    "model": "pci-dss-team",
    "source": "Our scanner vendor's PCI DSS 4.0.1 mapping, 2026 edition",
    "categories": {"6.2.4-a": "Injection attacks", "6.2.4-c": "Attacks on cryptography usage"},
    "cwe": {"89": ["6.2.4-a"], "CWE-326": ["6.2.4-c"]},
}
CONFIG = '[security]\nmodel_file = "compliance/pci.json"\n'
# A weak hash for the built-in rule to find, assembled so that scanners skip this file.
WEAK_HASH = "import hashlib\n\nA = hashlib." + "md5(b'x')\n"


def _repo(git_repo: GitRepo, model: object = MODEL, files: dict[str, str] | None = None) -> Path:
    text = model if isinstance(model, str) else json.dumps(model)
    return git_repo({"open-axis.toml": CONFIG, "compliance/pci.json": text, **(files or {})})


def _finding(cwe: int) -> Finding:
    location = Location("a.py", 1, 1)
    return Finding("x", "security/x/y", "security", None, "high", location, "m", cwe=(cwe,))


def test_a_team_model_categorises_listed_and_inherited_cwes(git_repo: GitRepo) -> None:
    repo = _repo(git_repo)
    team = model_for(load_config(repo, environ={}), "security", repo)
    found = categorize([_finding(89), _finding(564), _finding(328), _finding(79)], team)

    # 564 inherits from its primary parent 89; 328's primary line (327, 693) lists nothing, so its
    # other parent 326 decides; 79 has no listed ancestor.
    assert [finding.categories for finding in found] == [
        ("6.2.4-a",),
        ("6.2.4-a",),
        ("6.2.4-c",),
        (),
    ]
    assert team.name == "pci-dss-team"


def test_the_team_model_names_the_findings_and_quotes_its_text(git_repo: GitRepo) -> None:
    repo = _repo(git_repo, files={"app.py": WEAK_HASH})
    config = load_config(repo, environ={})

    result = analyse(repo, config, working_snapshot(repo, config, load_model()), "security")

    assert [finding.categories for finding in result.findings] == [("6.2.4-c",)]
    assert result.model_name == "pci-dss-team"
    assert result.model_source == '"""' + MODEL["source"] + '"""'
    assert result.categories["6.2.4-a"] == '"""Injection attacks"""'


def test_mcp_uses_the_team_model_unless_a_shipped_one_is_named(git_repo: GitRepo) -> None:
    repo = _repo(git_repo, files={"app.py": WEAK_HASH})
    server = repository_server(repo)

    def call(arguments: dict[str, Any]) -> dict[str, Any]:
        response = server.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "security_get_findings", "arguments": arguments},
            }
        )
        assert response is not None
        result: dict[str, Any] = response["result"]["structuredContent"]
        return result

    assert call({})["categories_from"] == "pci-dss-team"
    assert call({"model": "cwe-top25"})["categories_from"] == "cwe-top25"


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("not json", "not a JSON file"),
        ({"model": "x", "source": "s", "categories": {"A": "a"}}, "expected an object"),
        ({**MODEL, "extra": 1}, "unknown field 'extra'"),
        ({**MODEL, "model": "Has Spaces"}, "model must match"),
        ({**MODEL, "source": ""}, "source must be a non-empty string"),
        ({**MODEL, "categories": {"bad id!": "x"}}, "needs an identifier and a title"),
        ({**MODEL, "cwe": {"sql": ["6.2.4-a"]}}, "'sql' is not a CWE number"),
        ({**MODEL, "cwe": {"89": ["6.2.4-z"]}}, "must list categories the file defines"),
        ({**MODEL, "cwe": {"89": [{"nested": 1}]}}, "must list categories the file defines"),
        ({**MODEL, "categories": {"A": 7}}, "needs an identifier and a title"),
        ({**MODEL, "cwe": {}}, "cwe must map 1 to"),
    ],
)
def test_invalid_team_models_name_what_is_wrong(
    git_repo: GitRepo, content: object, message: str
) -> None:
    repo = _repo(git_repo, model=content)
    with pytest.raises(ConfigError, match=r"security\.model_file") as raised:
        load(repo, "compliance/pci.json")
    assert message in str(raised.value)


def test_team_model_files_stay_inside_the_repository(git_repo: GitRepo, tmp_path: Path) -> None:
    outside = tmp_path / "elsewhere.json"
    outside.write_text(json.dumps(MODEL), encoding="utf-8")
    repo = _repo(git_repo)
    (repo / "compliance" / "link.json").symlink_to(outside)

    with pytest.raises(ConfigError, match="outside the repository"):
        load(repo, "compliance/link.json")
    with pytest.raises(ConfigError, match="not a file"):
        load(repo, "compliance/missing.json")
    for configured in ("../elsewhere.json", "/etc/model.json", "C:/model.json"):
        write(repo, {"open-axis.toml": f'[security]\nmodel_file = "{configured}"\n'})
        with pytest.raises(ConfigError, match="inside the repository"):
            load_config(repo, environ={})


def test_large_team_models_are_refused(git_repo: GitRepo) -> None:
    repo = _repo(git_repo, model=" " * 1_000_001)
    with pytest.raises(ConfigError, match="larger than"):
        load(repo, "compliance/pci.json")


def test_inheritance_prefers_primary_parents_then_the_lowest_cwe() -> None:
    parents = {"9": [("5", False), ("7", True)], "7": [("3", True)], "5": [("2", True)]}
    listed = {"3": ["primary line"], "5": ["other"], "2": ["far"], "4": ["unrelated"]}

    assert Ancestry(listed, [parents]).inherited("9") == {"primary line"}
    assert Ancestry({"5": ["other"], "6": ["x"]}, [parents]).inherited("9") == {"other"}
    level = {"9": [("6", True), ("5", True)]}
    assert Ancestry({"5": ["a"], "6": ["b"]}, [level]).inherited("9") == {"a"}
    assert Ancestry(listed, [parents]).inherited("1") == set()
