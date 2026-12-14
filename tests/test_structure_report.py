"""A system's structure in snapshots and reports: treemap and component graph (SPEC §9.6.3)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from conftest import GitRepo
from spokeshave.cli.cli import EXIT_OK, main
from spokeshave.core.findings import Finding, Location
from spokeshave.core.model import load_model
from spokeshave.maintainability.analysis import analyse_sources
from spokeshave.reports.report_figures import graph, squarify, treemap
from spokeshave.reports.reports import markdown, render_html, repository_report
from spokeshave.reports.snapshots import shape_problem
from spokeshave.reports.structure import structure
from spokeshave.sources.scope import ScopeRules


def test_a_treemap_fills_its_box_with_areas_in_proportion() -> None:
    items = [("a", 6.0), ("b", 6.0), ("c", 4.0), ("d", 3.0), ("e", 2.0), ("f", 2.0), ("g", 1.0)]
    placed = squarify(items, (0.0, 0.0, 600.0, 400.0))
    assert [name for name, _ in placed] == ["a", "b", "c", "d", "e", "f", "g"]
    total = sum(value for _, value in items)
    for (name, (x, y, w, h)), (_, value) in zip(placed, items, strict=True):
        assert w * h == pytest.approx(600 * 400 * value / total), name
        assert x >= 0
        assert y >= 0
        assert x + w <= 600 + 1e-6
        assert y + h <= 400 + 1e-6
    assert squarify([], (0.0, 0.0, 10.0, 10.0)) == []
    assert squarify([("only", 5.0)], (0.0, 0.0, 10.0, 4.0)) == [("only", (0.0, 0.0, 10.0, 4.0))]


def _finding(path: str, line: int) -> Finding:
    return Finding(
        "f" + path + str(line),
        "security/x",
        "security",
        None,
        "high",
        Location(path, line, line),
        "m",
    )


def test_structure_lists_components_files_and_lines() -> None:
    sources = {
        "api/routes.py": b"from db.store import load\n\n\ndef get():\n    return load()\n",
        "api/views.py": b"def page():\n    return 1\n",
        "db/store.py": b"def load():\n    return 1\n",
    }
    snapshot = analyse_sources(sources, ScopeRules(), load_model())
    found = structure(snapshot, [_finding("api/views.py", 1), _finding("api/views.py", 2)])
    api, db = found["components"]
    assert (api["name"], api["loc"], api["open_findings"]) == ("api", 5, 2)
    assert [item["path"] for item in api["files"]] == ["api/views.py", "api/routes.py"]
    assert (db["name"], db["open_findings"]) == ("db", 0)
    assert api["maintainability"] is not None
    assert found["lines"] == [{"source": "api", "target": "db", "weight": 1}]


STRUCTURE: dict[str, Any] = {
    "components": [
        {
            "name": "web<script>",
            "loc": 300,
            "maintainability": 2.1,
            "open_findings": 3,
            "files": [{"path": "web<script>/a.js", "loc": 200, "open_findings": 3}],
        },
        {"name": "core", "loc": 900, "maintainability": 4.2, "open_findings": 0, "files": []},
        {"name": "empty", "loc": 0, "maintainability": None, "open_findings": 0, "files": []},
    ],
    "lines": [{"source": "web<script>", "target": "core", "weight": 7}],
}


def _snapshot(**extra: Any) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "repository": "repo",
        "repository_id": "root",
        "revision": "a" * 40,
        "committed_at": "2026-06-01T08:00:00+00:00",
        "ratings": {"maintainability": 3.0},
        "objectives": {},
        "findings": {},
        **extra,
    }


def test_snapshots_check_the_shape_of_their_structure() -> None:
    assert shape_problem(_snapshot(structure=STRUCTURE)) is None
    assert shape_problem(_snapshot()) is None  # older snapshots have none
    broken = json.loads(json.dumps(STRUCTURE))
    broken["lines"][0]["weight"] = -1
    assert shape_problem(_snapshot(structure=broken)) is not None
    assert shape_problem(_snapshot(structure={"components": "x", "lines": []})) is not None


def test_reports_show_the_structure_and_escape_names() -> None:
    document = repository_report([_snapshot(structure=STRUCTURE)])
    page = render_html(document)
    text = markdown(document)
    assert "Code map" in page
    assert "Dependencies between components" in page
    assert "web&lt;script&gt;" in page
    assert "web<script>" not in page
    assert page.count("<svg") >= 2
    assert "web&lt;script&gt;" in text
    assert "web<script>" not in text
    assert "| core | 900 | 4.2 (4★)" in text


def test_reports_without_structure_have_no_figures() -> None:
    document = repository_report([_snapshot()])
    assert document.figures == []
    assert "Components" not in [table.title for table in document.tables]


def test_figures_are_deterministic_and_skip_empty_components() -> None:
    first = treemap(STRUCTURE["components"]) + graph(STRUCTURE["components"], STRUCTURE["lines"])
    second = treemap(STRUCTURE["components"]) + graph(STRUCTURE["components"], STRUCTURE["lines"])
    assert first == second
    assert "empty: 0 LOC" not in first  # no area for a component without code


def test_a_snapshot_command_records_the_structure(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    repo = git_repo(
        {
            "api/routes.py": "from db.store import load\n\n\ndef get():\n    return load()\n",
            "db/store.py": "def load():\n    return 1\n",
        }
    )
    target = tmp_path / "snap.json"
    assert main(["-C", str(repo), "snapshot", "--output", str(target)]) == EXIT_OK
    capsys.readouterr()
    data = json.loads(target.read_text())
    assert [item["name"] for item in data["structure"]["components"]] == ["api", "db"]
    assert data["structure"]["lines"] == [{"source": "api", "target": "db", "weight": 1}]
    assert main(["-C", str(repo), "report", "--format", "html", str(target)]) == EXIT_OK
    assert "Code map" in capsys.readouterr().out
