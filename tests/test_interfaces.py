"""Interface calls between services: INTERFACE_CALL edges (SPEC §9.2.1), one fixture per stack."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from spokeshave.analysis import Corrections, analyse_sources
from spokeshave.dependencies.graph import INTERFACE_CALL
from spokeshave.interfaces.paths import route_segments, url_segments
from spokeshave.model import load_model
from spokeshave.scope import ScopeRules

FIXTURES = Path(__file__).parent / "fixtures" / "interfaces"


def _edges(name: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    folder = FIXTURES / name
    expected: dict[str, Any] = json.loads((folder / "expected.json").read_text())
    sources = {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file() and path.name != "expected.json"
    }
    graph = analyse_sources(sources, ScopeRules(), load_model()).graph()
    edges = [
        {"source": edge.source, "target": edge.target, "lines": sorted(map(list, edge.lines))}
        for _, edge in sorted(graph.edges.items())
        if edge.kind == INTERFACE_CALL
    ]
    return edges, expected


@pytest.mark.parametrize("name", sorted(path.name for path in FIXTURES.iterdir()))
def test_stack_fixture(name: str) -> None:
    edges, expected = _edges(name)
    assert edges == expected["edges"]


@pytest.mark.parametrize(
    ("url", "segments"),
    [
        ("http://orders:8080/api/orders/{id}?x=1", ("api", "orders", "*")),
        ("{BASE}/items/{item_id}", ("items", "*")),
        ("${API}/users", ("users",)),
        ("%s/orders/%d", ("orders", "*")),
        ("$base/orders/${id}", ("orders", "*")),
        ("http://orders.default.svc.cluster.local/orders", ("orders",)),
        ("http://localhost:3000/Orders#top", ("orders",)),
        ("https://api.example.com/orders", None),
        ("http://{host}/orders", ("orders",)),
        ("/", None),
    ],
)
def test_url_segments(url: str, segments: tuple[str, ...] | None) -> None:
    assert url_segments(url) == segments


@pytest.mark.parametrize(
    ("route", "segments"),
    [
        ("/users/<int:user_id>", ("users", "*")),
        ("orders/:id", ("orders", "*")),
        ("api/[controller]/{id:int}", ("api", "*", "*")),
        ("/static/*filepath", None),
        ("/files/{path...}", None),
        ("/", None),
    ],
)
def test_route_segments(route: str, segments: tuple[str, ...] | None) -> None:
    assert route_segments(route) == segments


def test_interface_calls_count_like_code_calls_and_can_be_removed() -> None:
    folder = FIXTURES / "python"
    sources = {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*.py"))
    }
    graph = analyse_sources(sources, ScopeRules(), load_model()).graph()
    assert graph.fan_in()["users/api.py"] == 2  # two calling lines (SPEC §9.1.4)

    removal = Corrections(remove=({"source": "web/client.py", "target": "users/api.py"},))
    corrected = analyse_sources(sources, ScopeRules(), load_model(), corrections=removal).graph()
    assert ("web/client.py", "users/api.py", INTERFACE_CALL) not in corrected.edges
    assert ("web/client.py", "catalog/app.py", INTERFACE_CALL) in corrected.edges


def test_a_server_without_callers_and_a_client_without_servers_give_nothing() -> None:
    sources = {
        "svc/app.py": (
            b"from fastapi import FastAPI\n\napp = FastAPI()\n\n\n"
            b'@app.get("/x/y")\ndef f():\n    return 1\n'
        ),
        "cli/run.py": b'import requests\n\n\ndef go():\n    return requests.get("http://other/x/z")\n',
    }
    graph = analyse_sources(sources, ScopeRules(), load_model()).graph()
    assert not [edge for edge in graph.edges.values() if edge.kind == INTERFACE_CALL]


def test_routes_and_calls_in_comments_and_strings_count_for_nothing() -> None:
    sources = {
        "svc/app.py": (
            b'"""Example:\n\n    @app.get("/orders/{id}")\n"""\n'
            b'# @app.post("/orders")\nHELP = \'@app.get("/users/{id}")\'\n'
        ),
        "web/client.ts": (
            b'// fetch("/orders/1")\nexport const doc = \'fetch("/users/1")\';\n'
            b'export const f = () => fetch("/orders/1");\n'
        ),
    }
    graph = analyse_sources(sources, ScopeRules(), load_model()).graph()
    assert not [edge for edge in graph.edges.values() if edge.kind == INTERFACE_CALL]
