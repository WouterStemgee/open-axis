"""Interface calls between services: INTERFACE_CALL edges (SPEC §9.2.1), one fixture per stack."""

# ruff: noqa: E501 - the review cases are small source files written inline, one line each

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from spokeshave.core.model import load_model
from spokeshave.dependencies.graph import INTERFACE_CALL
from spokeshave.interfaces.paths import route_segments, url_segments
from spokeshave.maintainability.analysis import Corrections, analyse_sources
from spokeshave.sources.scope import ScopeRules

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


# -- review regressions ------------------------------------------------------------------------


def _linked(files: dict[str, str]) -> set[tuple[str, str, int]]:
    sources = {path: text.encode() for path, text in files.items()}
    graph = analyse_sources(sources, ScopeRules(), load_model()).graph()
    return {
        (edge.source, edge.target, line)
        for edge in graph.edges.values()
        if edge.kind == INTERFACE_CALL
        for line, _ in edge.lines
    }


CLIENT_PY = "import requests\n\n\ndef a():\n    return requests.get('{0}')\n\n\ndef b():\n    return requests.get('{1}')\n"
CLIENT_CS = (
    "using System.Net.Http;\n\npublic class Client\n{{\n    private readonly HttpClient _http = new();\n"
    '    public object A() => _http.GetStringAsync("{0}");\n'
    '    public object B() => _http.GetStringAsync("{1}");\n}}\n'
)
CASES = {
    "a router mounted with a prefix elsewhere is left out": (
        {
            "svc/orders.py": "from fastapi import APIRouter\n\nrouter = APIRouter()\n\n\n@router.get('/summary')\ndef s():\n    return {}\n",
            "svc/main.py": "from fastapi import FastAPI\nfrom svc import orders\n\napp = FastAPI()\napp.include_router(orders.router, prefix='/orders')\n",
            "web/client.py": CLIENT_PY.format("http://svc/summary", "http://svc/orders/summary"),
        },
        set(),
    ),
    "a method-level route template is left out": (
        {
            "Api/OrdersController.cs": '[Route("api/orders")]\npublic class OrdersController\n{\n    [HttpGet]\n    [Route("{id}")]\n    public string Get(int id) => "";\n}\n',
            "Web/Client.cs": CLIENT_CS.format("api/orders", "api/orders/1"),
        },
        set(),
    ),
    "a minimal API under a MapGroup keeps the group's prefix": (
        {
            "Api/Program.cs": 'var app = WebApplication.CreateBuilder(args).Build();\nvar orders = app.MapGroup("/api/orders");\norders.MapGet("/summary", () => "x");\napp.Run();\n',
            "Web/Client.cs": CLIENT_CS.format("/summary", "/api/orders/summary"),
        },
        {("Web/Client.cs", "Api/Program.cs", 7)},
    ),
    "a nested class does not reset the controller's prefix": (
        {
            "Api/OrdersController.cs": '[Route("api/orders")]\npublic class OrdersController\n{\n    public class Filter { }\n\n    [HttpGet("search")]\n    public string Search() => "";\n}\n',
            "Web/Client.cs": CLIENT_CS.format("http://catalog/search", "api/orders/search"),
        },
        {("Web/Client.cs", "Api/OrdersController.cs", 7)},
    ),
    "a router mounted by a router, and an unmounted router, are left out": (
        {
            "api/app.js": "const express = require('express');\nconst api = require('./api');\nconst app = express();\napp.use('/api', api);\n",
            "api/api.js": "const express = require('express');\nconst orders = require('./orders');\nconst router = express.Router();\nrouter.use('/orders', orders);\nmodule.exports = router;\n",
            "api/orders.js": "const express = require('express');\nconst router = express.Router();\nrouter.get('/:id', (q, r) => r.send('x'));\nmodule.exports = router;\n",
            "web/client.js": "fetch('/orders/1');\nfetch('/api/orders/1');\n",
        },
        set(),
    ),
    "concatenated URLs are left out": (
        {
            "a/app.py": "from flask import Flask\n\napp = Flask(__name__)\n\n\n@app.get('/orders')\ndef f():\n    return 'x'\n",
            "web/client.py": "import requests\n\n\ndef a(i):\n    return requests.get('http://a/orders/' + str(i))\n",
        },
        set(),
    ),
    "a constant base URL on another domain leaves the repository": (
        {
            "a/app.py": "from flask import Flask\n\napp = Flask(__name__)\n\n\n@app.post('/v1/charges')\ndef f():\n    return 'x'\n",
            "web/client.py": "import requests\n\nSTRIPE = 'https://api.stripe.com'\n\n\ndef a():\n    return requests.post(f'{STRIPE}/v1/charges')\n",
        },
        set(),
    ),
    "a cache or a map with path-like keys is no HTTP client": (
        {
            "Api/OrdersController.cs": '[Route("orders")]\npublic class OrdersController\n{\n    [HttpGet("{id}")]\n    public string Get(int id) => "";\n}\n',
            "Core/OrderCache.cs": 'public class OrderCache\n{\n    private readonly IDistributedCache _cache;\n    public object A(int id) => _cache.GetStringAsync($"orders/{id}");\n}\n',
        },
        set(),
    ),
    "a Spring class without a class mapping has no prefix": (
        {
            "o/Api.java": 'package o;\n\n@RestController\n@RequestMapping("/api/orders")\nclass Orders {\n    @GetMapping("/{id}")\n    String one() { return ""; }\n}\n\n@RestController\nclass Health {\n    @GetMapping("/health")\n    String ok() { return ""; }\n}\n',
            "w/C.java": 'package w;\n\nclass C {\n    RestTemplate rest;\n    Object a() { return rest.getForObject("http://o/health", String.class); }\n}\n',
        },
        {("w/C.java", "o/Api.java", 5)},
    ),
    "a Go group name reused in another function keeps its own prefix": (
        {
            "svc/routes.go": 'package svc\n\nfunc Public(r *gin.Engine) {\n\tg := r.Group("/public")\n\tg.GET("/items/:id", h)\n}\n\nfunc Admin(r *gin.Engine) {\n\tg := r.Group("/admin")\n\tg.GET("/stats", h)\n}\n',
            "web/client.go": 'package web\n\nfunc A() { http.Get("http://svc/admin/items/1") }\n\nfunc B() { http.Get("http://svc/public/items/1") }\n',
        },
        {("web/client.go", "svc/routes.go", 5)},
    ),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_review_cases(case: str) -> None:
    files, expected = CASES[case]
    assert _linked(files) == expected


def test_long_comment_blocks_stay_fast() -> None:
    import time  # noqa: PLC0415

    text = "/*" + " " * 40_000 + "*/\n" + "x" * 80_000 + "\nexport const f = () => fetch('/a/b');\n"
    started = time.perf_counter()
    _linked({"web/big.ts": text})
    assert time.perf_counter() - started < 5
