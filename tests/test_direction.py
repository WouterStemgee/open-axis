"""Dependency direction without configuration: instability, the Stable Dependencies Principle
and proposed layers (SPEC §9.2.10, ADR 0031)."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from typing import Any

import pytest

from conftest import GitRepo
from open_axis.agents.mcp import repository_server
from open_axis.architecture.architecture import Settings, analyse, internal_view, worst_view
from open_axis.architecture.architecture_rules import rules_from, violations
from open_axis.architecture.direction import layering
from open_axis.architecture.direction import stability as direction
from open_axis.architecture.direction.stability import Stability
from open_axis.architecture.standing import CYCLIC
from open_axis.assessment.system import analyse_repository
from open_axis.cli.cli import main
from open_axis.core.config import load_config
from open_axis.core.layout import Layout, tree
from open_axis.core.model import load_model
from open_axis.dependencies import SourceModule, build_graph
from open_axis.dependencies.graph import DependencyGraph

FIXTURE = Path(__file__).parent / "fixtures" / "direction" / "shared-ui"
EXPECTED: dict[str, Any] = json.loads((FIXTURE / "expected.json").read_text(encoding="utf-8"))


def _files() -> dict[str, str]:
    return {
        path.relative_to(FIXTURE).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(FIXTURE.rglob("*.ts*"))
    }


def _graph(files: dict[str, str]) -> DependencyGraph:
    language = {".py": "python", ".ts": "typescript", ".tsx": "typescript"}
    modules = [
        SourceModule(path, language[Path(path).suffix], text) for path, text in files.items()
    ]
    return build_graph(modules, {})


def _result(files: dict[str, str]):  # type: ignore[no-untyped-def]
    graph = _graph(files)
    loc = {path: len(text.splitlines()) for path, text in files.items()}
    settings = Settings(layout=Layout(), process_metrics=False)
    return graph, analyse(graph, loc, load_model(), settings)


# -- the fixture -------------------------------------------------------------------------------


def test_the_fixture_has_the_expected_stability_per_component() -> None:
    graph, result = _result(_files())

    found = {c["path"]: c["stability"] for c in internal_view(result, graph, None)["components"]}

    assert found == EXPECTED["stability"]


def test_a_shared_ui_importing_a_screen_component_is_the_direction_of_the_cycle_to_break(
    git_repo: GitRepo,
) -> None:
    repo = git_repo(_files())

    result = analyse_repository(
        repo, load_config(repo, environ={}), load_model(), findings_models=()
    )

    found = [f for f in result.findings if f.model == "architecture"]
    assert {f.rule for f in found} == {CYCLIC}  # once, not also as an unstable dependency
    [wrong] = [f for f in found if "the one to break" in f.message]
    assert (wrong.location.path, wrong.location.start_line) == ("ui/Table.tsx", 5)
    assert wrong.message == (
        "The dependency of component ui on components (1 reference) is "
        "part of a cycle, and the one to break: components is less stable (instability 0.67 "
        "against 0.17)."
    )


def test_a_shared_ui_importing_a_screen_component_breaks_the_sdp_without_configuration() -> None:
    files = _files()
    graph = _graph(files)
    chains = tree(Layout(), graph.modules).chains

    unstable = [direction.finding(item) for item in direction.unstable_dependencies(graph, chains)]

    assert [
        {
            "source": f.location.component,
            "target": f.related[0].component,
            "location": f.location.path,
            "gap": f.measure.value if f.measure else None,
        }
        for f in unstable
    ] == EXPECTED["unstable"]
    assert unstable[0].severity == "low"
    assert unstable[0].location.start_line == 5
    assert unstable[0].related[0].path == "components/TableScroll.tsx"
    assert "Stable Dependencies Principle" in unstable[0].message


def test_propose_layers_puts_the_screens_above_the_shared_ui_and_shows_the_edge(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = git_repo(_files())

    assert main(["-C", str(repo), "architecture", "propose-layers", "--format", "json"]) == 0
    view = json.loads(capsys.readouterr().out)

    assert [layer["components"] for layer in view["layers"]] == EXPECTED["layers"]
    assert [[b["source"], b["target"]] for b in view["breaking"]] == EXPECTED["breaking"]
    assert view["cycles"] == [["components", "ui"]]
    assert tomllib.loads(view["snippet"])["architecture"]["layers"] == [
        layer["pattern"] for layer in view["layers"]
    ]


def test_the_proposed_layers_report_exactly_the_breaking_edges_once_configured(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = git_repo(_files())
    assert main(["-C", str(repo), "architecture", "propose-layers", "--format", "json"]) == 0
    view = json.loads(capsys.readouterr().out)
    (repo / "open-axis.toml").write_text(view["snippet"], encoding="utf-8")

    assert main(["-C", str(repo), "architecture", "findings"]) == 0
    findings = json.loads(capsys.readouterr().out)

    undesirable = [
        d for d in findings["dependencies"] if d["rule"].endswith("undesirable-dependency")
    ]
    assert [[d["source"], d["target"]] for d in undesirable] == EXPECTED["breaking"]
    assert findings["unstable"] == []  # the same dependency, reported once


def test_propose_layers_prints_a_snippet_to_paste(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = git_repo(_files())

    assert main(["-C", str(repo), "architecture", "propose-layers"]) == 0
    text = capsys.readouterr().out

    assert "Proposed layers for ., top first:\n  1  pages\n  2  components\n  3  ui, lib\n" in text
    assert "layers = [\n  '^pages/',\n  '^components/',\n  '^(ui/|lib/)',\n]\n" in text
    assert (
        "1 existing module dependency breaks it:\n  ui/Table.tsx:5 -> components/TableScroll.tsx"
        in text
    )


# -- instability -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("stability", "instability"),
    [
        (Stability(0, 0), None),
        (Stability(3, 0), 0.0),
        (Stability(0, 2), 1.0),
        (Stability(1, 3), 0.75),
    ],
)
def test_instability_is_efferent_over_all_couplings(
    stability: Stability, instability: float | None
) -> None:
    assert stability.instability == instability


def _call(module: str, function: str) -> str:
    return f"from {module} import {function}\n\n\ndef use():\n    return {function}()\n"


def test_couplings_count_distinct_modules_outside_the_component_at_every_level() -> None:
    files = {
        "a/x/one.py": _call("a.y.two", "two") + _call("b.three", "three").replace("use", "use2"),
        "a/x/four.py": _call("a.y.two", "two"),
        "a/y/two.py": "def two():\n    return 2\n",
        "b/three.py": "def three():\n    return 3\n",
    }
    graph, result = _result(files)

    found = direction.stabilities(graph, result.chains)

    assert found["a/x"] == Stability(afferent=0, efferent=2)  # a/y/two.py and b/three.py
    assert found["a/y"] == Stability(afferent=2, efferent=0)  # one.py and four.py
    assert found["a"] == Stability(afferent=0, efferent=1)  # only b/three.py is outside a
    assert found["b"] == Stability(afferent=1, efferent=0)


def test_a_dependency_on_an_ancestors_own_module_has_no_sibling_pair() -> None:
    assert direction.siblings([".", "a", "a/x"], [".", "a"]) is None
    assert direction.siblings([".", "a", "a/x"], [".", "a", "a/y"]) == ("a/x", "a/y")


def test_components_with_too_few_couplings_are_not_judged() -> None:
    files = {
        "ui/table.py": _call("screens.scroll", "scroll"),
        "screens/scroll.py": _call("lib.util", "util"),
        "lib/util.py": "def util():\n    return 1\n",
    }
    graph, result = _result(files)
    # ui (I 1.0) on screens (I 0.5) is not upwards; and no component has 5 couplings.
    assert direction.unstable_dependencies(graph, result.chains) == []


def test_the_worst_view_reports_stability_without_rating_it() -> None:
    _, result = _result(_files())

    rows = worst_view(result, None, 0.0, 20)["components"]

    ui = next(row for row in rows if row["path"] == "ui")
    assert ui["stability"] == EXPECTED["stability"]["ui"]
    assert "instability" not in ui["properties"]


# -- proposed layers ---------------------------------------------------------------------------


def _proposal(files: dict[str, str], path: str | None = None, depth: int = 1) -> layering.Proposal:
    graph, result = _result(files)
    return layering.propose(result, graph, layering.Scope(path, depth))


def test_an_acyclic_graph_is_layered_without_breaking_edges() -> None:
    files = {
        "app/main.py": _call("domain.model", "model")
        + _call("db.store", "store").replace("use", "u2"),
        "db/store.py": _call("domain.model", "model"),
        "domain/model.py": "def model():\n    return 1\n",
        "docs/conf.py": "x = 1\n",
    }
    proposal = _proposal(files)

    assert proposal.layers == (("app",), ("db",), ("domain",))
    assert proposal.unlayered == ("docs",)
    assert proposal.breaking == ()


def test_names_order_components_the_graph_leaves_unordered() -> None:
    files = {
        "app/main.py": _call("domain.model", "model")
        + _call("ui.view", "view").replace("use", "u2"),
        "ui/view.py": "def view():\n    return 1\n",
        "domain/model.py": "def model():\n    return 1\n",
    }
    assert _proposal(files).layers == (("app",), ("ui", "domain"))


def test_a_cycle_is_broken_at_its_lighter_direction() -> None:
    heavy = (
        "".join(f"from b.lib import f{n}\n" for n in range(3))
        + "\n\ndef use():\n"
        + "".join(f"    f{n}()\n" for n in range(3))
    )
    files = {
        "a/top.py": heavy,
        "b/lib.py": "from a.top import use\n\n\n"
        + "".join(f"def f{n}():\n    return use\n\n\n" for n in range(3)),
    }
    proposal = _proposal(files)

    assert proposal.layers == (("a",), ("b",))
    assert proposal.cycles == (("a", "b"),)
    assert [(edge.source, edge.target) for edge, _ in proposal.breaking] == [
        ("b/lib.py", "a/top.py")
    ]


def test_depth_layers_the_components_below_the_top_level() -> None:
    files = {
        "apps/web/main.py": _call("packages.server.api", "api"),
        "packages/server/api.py": _call("packages.core.ledger", "ledger"),
        "packages/core/ledger.py": "def ledger():\n    return 1\n",
    }
    assert _proposal(files).layers == (("apps",), ("packages",))
    assert _proposal(files, depth=2).layers == (
        ("apps/web",),
        ("packages/server",),
        ("packages/core",),
    )
    assert _proposal(files, "packages").layers == (("packages/server",), ("packages/core",))


def test_layer_patterns_escape_paths_and_match_only_their_components() -> None:
    files = {
        "my-app/main.py": _call("my_lib.util", "util"),
        "my_lib/util.py": "def util():\n    return 1\n",
    }
    graph, result = _result(files)
    proposal = layering.propose(result, graph, layering.Scope())

    assert all(re.compile(pattern) for pattern in proposal.patterns)
    assert re.search(proposal.patterns[0], "my-app/main.py")
    assert not re.search(proposal.patterns[0], "my-apps/main.py")
    assert violations(graph, rules_from([], proposal.patterns)) == []


def test_the_mcp_tool_returns_the_proposal(git_repo: GitRepo) -> None:
    repo = git_repo(_files())
    response = repository_server(repo).handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "architecture_get_layer_proposal", "arguments": {"depth": 1}},
        }
    )
    assert response is not None
    content = response["result"]["structuredContent"]
    assert [layer["components"] for layer in content["layers"]] == EXPECTED["layers"]
    assert content["snippet"].startswith("[architecture]\nlayers = [\n")


def test_the_mcp_tool_rejects_a_depth_below_one(git_repo: GitRepo) -> None:
    repo = git_repo(_files())
    response = repository_server(repo).handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "architecture_get_layer_proposal", "arguments": {"depth": 0}},
        }
    )
    assert response is not None
    assert response["result"]["isError"] is True
