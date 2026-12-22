"""The architecture model: components, properties, ratings, rules and views (SPEC §9.2)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from conftest import GitRepo, commit, write
from open_axis.architecture.architecture import (
    Evidence,
    Settings,
    analyse,
    external_view,
    internal_view,
    worst_view,
)
from open_axis.architecture.architecture_rules import CYCLIC, UNDESIRABLE, rules_from
from open_axis.architecture.history import Commit, parse
from open_axis.architecture.standing import Standing, dependencies_view
from open_axis.assessment.system import analyse_repository
from open_axis.cli.cli import main
from open_axis.core.area import Area, PathNotFoundError
from open_axis.core.config import ConfigError, load_config
from open_axis.core.layout import Layout
from open_axis.core.model import load_model
from open_axis.dependencies import SourceModule, build_graph


def _call(module: str, function: str = "run") -> str:
    return f"from {module} import {function}\n\n\ndef caller():\n    return {function}()\n"


FILES = {
    # api calls service twice and the shared util once; service calls db; db calls util.
    "src/api/routes.py": (
        "from service.logic import run\nfrom shared.util import helper\n\n\n"
        "def get():\n    return run()\n\n\ndef post():\n    return run(), helper()\n"
    ),
    "src/api/views.py": _call("api.routes", "get"),
    "src/service/logic.py": "from db.store import load\n\n\ndef run():\n    return load()\n",
    "src/db/store.py": "from shared.util import helper\n\n\ndef load():\n    return helper()\n",
    "src/shared/util.py": "def helper():\n    return 1\n",
}
SETTINGS = Settings(
    layout=Layout(roots=("src",)), utility=(r"(^|/)shared(/|$)",), process_metrics=False
)


def _graph(files: dict[str, str] = FILES):  # type: ignore[no-untyped-def]
    modules = [SourceModule(path, "python", text) for path, text in files.items()]
    return build_graph(modules, {}, source_roots=("src",))


def _loc(files: dict[str, str] = FILES) -> dict[str, int]:
    return {
        path: sum(1 for line in text.splitlines() if line.strip()) for path, text in files.items()
    }


def test_components_nest_and_utility_components_are_marked() -> None:
    result = analyse(_graph(), _loc(), load_model(), SETTINGS)
    assert set(result.components) == {"src", "src/api", "src/service", "src/db", "src/shared"}
    assert result.components["src"].children == {"src/api", "src/service", "src/db", "src/shared"}
    assert result.components["src/shared"].utility


def test_graph_properties_follow_the_definitions() -> None:
    result = analyse(_graph(), _loc(), load_model(), SETTINGS)
    api = result.components["src/api"].values
    # api -> service (2 lines) and api -> shared (1, a utility) cross the boundary; views ->
    # routes is internal. Utility edges count for cohesion, not for coupling or adjacency.
    assert api["component_coupling"] == 2
    assert api["component_adjacency"] == 1
    assert api["component_cohesion"] == pytest.approx(100 * 1 / 4)
    assert api["code_breakdown"] == 2  # a leaf directory: both files are loose
    # views.py has no edge across the boundary of api; routes.py has
    loc = _loc()
    quiet = loc["src/api/views.py"]
    assert api["communication_centralization"] == pytest.approx(
        100 * quiet / (quiet + loc["src/api/routes.py"])
    )
    assert result.components["src/shared"].values["component_coupling"] is None
    assert result.components["src"].values["code_breakdown"] == 0  # no files of its own


def test_loose_files_count_in_leaf_directories_too() -> None:
    # SIG's code breakdown counts the files directly in a component, whether or not it has
    # subcomponents: a flat package of twelve files is as hard to navigate as one with a
    # subpackage next to them.
    files = {f"src/flat/m{index:02}.py": "x = 1\n" for index in range(12)}
    result = analyse(_graph(files), _loc(files), load_model(), SETTINGS)
    flat = result.components["src/flat"]
    assert flat.values["code_breakdown"] == 12
    assert flat.ratings["code_breakdown"] == pytest.approx(3.1)  # 10 -> 3.5, 15 -> 2.5


def test_loose_files_weigh_in_with_their_lines_of_code() -> None:
    # pkg has 12 loose files of 1 LOC each and one subpackage of 12 LOC in 1 file. The internal
    # rating weighs the subpackage (5.3 for 1 file) and the loose files, which only pkg's own
    # rating (3.1 for 12 files) describes, by their LOC: (5.3 * 12 + 3.1 * 12) / 24 = 4.2.
    # pkg's rating is the mean of its own and its internal rating: (3.1 + 4.2) / 2 = 3.65.
    # Before, the subpackage alone was the internal rating: (3.1 + 5.3) / 2 = 4.2.
    files = {f"src/pkg/m{index:02}.py": "x = 1\n" for index in range(12)}
    files["src/pkg/sub/big.py"] = "".join(f"x{index} = {index}\n" for index in range(12))
    result = analyse(_graph(files), _loc(files), load_model(), SETTINGS)
    pkg = result.components["src/pkg"]
    assert pkg.values["code_breakdown"] == 12
    assert pkg.own["code_breakdown"] == pytest.approx(3.1)
    assert result.components["src/pkg/sub"].ratings["code_breakdown"] == pytest.approx(5.3)
    assert pkg.ratings["code_breakdown"] == pytest.approx(3.65)


def test_pass_through_directories_take_their_subcomponents_ratings() -> None:
    # A Java-style package path: be/acme/app holds twelve loose files and nothing else does.
    # Before, be/acme and be rated themselves 5.5 for having no loose files and averaged that
    # with the directory below, halving the gap on every level: 3.1, then 4.3, then 4.9.
    files = {f"src/be/acme/app/m{index:02}.py": "x = 1\n" for index in range(12)}
    result = analyse(_graph(files), _loc(files), load_model(), SETTINGS)
    app = result.components["src/be/acme/app"]
    assert app.ratings["code_breakdown"] == pytest.approx(3.1)
    for path in ("src/be/acme", "src/be", "src"):
        component = result.components[path]
        assert component.own["code_breakdown"] == pytest.approx(5.5)  # no loose files
        assert component.ratings == app.ratings
        assert component.architecture == pytest.approx(app.architecture)
    assert result.system == pytest.approx(app.architecture)


def test_a_directory_with_two_subcomponents_still_takes_in_its_own_rating() -> None:
    # be holds no files but two subcomponents: it is not a pass-through, so its own rating for
    # having no loose files counts: (5.5 + (3.1 * 12 + 5.5 * 1) / 13) / 2 = 4.39.
    files = {f"src/be/app/m{index:02}.py": "x = 1\n" for index in range(12)}
    files["src/be/lib/one.py"] = "x = 1\n"
    result = analyse(_graph(files), _loc(files), load_model(), SETTINGS)
    assert result.components["src/be"].ratings["code_breakdown"] == pytest.approx(4.39, abs=0.01)


def test_ratings_take_in_subcomponents_and_the_system_rating_exists() -> None:
    result = analyse(_graph(), _loc(), load_model(), SETTINGS)
    root = result.components["src"]
    children = [result.components[child] for child in root.children]
    assert root.ratings["component_cohesion"] != root.own["component_cohesion"]
    assert all(child.architecture is not None for child in children)
    assert result.system == pytest.approx(root.architecture)
    assert "knowledge" not in root.sub_characteristics  # process metrics are off


def test_process_metrics_from_history() -> None:
    history = [
        Commit("alice", {"src/api/routes.py": 10, "src/service/logic.py": 2}),
        Commit("alice", {"src/api/views.py": 4}),
        Commit("bob", {"src/api/views.py": 1}),
    ]
    settings = Settings(
        layout=Layout(roots=("src",)), utility=(), process_metrics=True, history_months=12
    )
    result = analyse(_graph(), _loc(), load_model(), settings, evidence=Evidence(commits=history))
    api = result.components["src/api"]
    assert api.values["bounded_evolution"] == pytest.approx(100 / 3)
    assert api.values["knowledge_distribution"] == pytest.approx(2 / (api.loc / 1000))
    assert api.values["component_freshness"] == pytest.approx(100 * 15 / api.loc)
    assert "knowledge" in api.sub_characteristics


def test_history_parsing_keeps_authors_opaque_and_follows_moves() -> None:
    output = (
        "\x01Alice@Example.com\0\n3\t1\tsrc/a.py\0-\t-\tlogo.png\0"
        "1\t0\t\0old/m.py\0src/m.py\0"
        "\x01bob@example.com\0\n0\t2\tsrc/tab\tb.py\0"
    )
    commits = parse(output)
    assert [commit.files for commit in commits] == [
        {"src/a.py": 4, "src/m.py": 1},
        {"src/tab\tb.py": 2},
    ]
    assert "alice" not in commits[0].author.lower()
    assert parse("\x01alice@example.com\0")[0].author == commits[0].author


def test_history_follows_files_back_through_moves() -> None:
    output = (
        "\x01carol@example.com\0\n2\t0\told/m.py\0"  # a new file where m.py used to be
        "\x01bob@example.com\0\n0\t0\t\0mid/m.py\0src/m.py\0"  # a pure move
        "\x01bob@example.com\0\n1\t1\t\0old/m.py\0mid/m.py\0"  # a move that changes 2 lines
        "\x01dave@example.com\0\n0\t0\t\0a.py\0b.py\0" + "0\t0\t\0b.py\0a.py\0"  # a swap
        "\x01alice@example.com\0\n3\t1\told/m.py\0" + "1\t0\ta.py\0"
    )
    assert [commit.files for commit in parse(output)] == [
        {"old/m.py": 2},
        {},
        {"src/m.py": 2},
        {},
        {"src/m.py": 4, "b.py": 1},
    ]


def test_moving_a_component_keeps_its_process_metrics(git_repo: GitRepo) -> None:
    from conftest import git  # noqa: PLC0415
    from open_axis.architecture.history import commits  # noqa: PLC0415

    edited = {
        **FILES,
        "src/api/views.py": FILES["src/api/views.py"] + "\n\ndef extra():\n    return 2\n",
    }
    repo = git_repo(FILES)
    write(repo, edited)
    git(repo, "add", "-A")
    git(
        repo, "-c", "user.name=Alice", "-c", "user.email=alice@example.com", "commit", "-qm", "edit"
    )
    before = commits(repo, 12)
    git(repo, "mv", "src/api", "src/web")
    commit(repo, "move")
    after = commits(repo, 12)
    assert before is not None
    assert after is not None
    assert not [path for item in after for path in item.files if path.startswith("src/api/")]
    moved = {path.replace("src/api/", "src/web/"): text for path, text in edited.items()}
    settings = Settings(layout=Layout(roots=("src",)), process_metrics=True)
    old = analyse(
        _graph(edited), _loc(edited), load_model(), settings, evidence=Evidence(commits=before)
    )
    new = analyse(
        _graph(moved), _loc(moved), load_model(), settings, evidence=Evidence(commits=after)
    )
    process = ("bounded_evolution", "knowledge_distribution", "component_freshness")
    api = {name: old.components["src/api"].values[name] for name in process}
    web = {name: new.components["src/web"].values[name] for name in process}
    assert web == api
    # src/api: 11 lines of code; 15 lines added by the first commit, which also touches the other
    # components, and 4 by Alice's, which touches only src/api. Both authors are significant.
    assert web == pytest.approx(
        {
            "bounded_evolution": 100 * 1 / 2,
            "knowledge_distribution": 2 / (11 / 1000),
            "component_freshness": 100 * (15 + 4) / 11,
        }
    )


def test_rules_and_layers_mark_undesirable_dependencies() -> None:
    rules = rules_from(
        [{"from": "^src/api/", "to": "^src/db/"}], ["^src/api/", "^src/service/", "^src/db/"]
    )
    files = {**FILES, "src/db/store.py": _call("api.routes", "get")}  # db -> api: upwards
    found = Standing.of(_graph(files), rules, lambda path: path.split("/")[1], {}).findings()
    undesirable = [f for f in found if f.rule == UNDESIRABLE]
    assert [(f.location.component, f.related[0].component) for f in undesirable] == [("db", "api")]
    assert undesirable[0].severity == "medium"


@pytest.mark.parametrize(
    "rules",
    [[{"from": "("}], [{"from": "a", "to": "b", "type": "HTTP"}], [{"to": "b"}]],
)
def test_invalid_rules_are_configuration_errors(rules: list[dict[str, Any]]) -> None:
    with pytest.raises(ConfigError):
        rules_from(rules, [])


def test_cycles_between_top_level_components_are_findings() -> None:
    files = {
        **FILES,
        "src/service/logic.py": FILES["src/service/logic.py"]
        + _call("api.routes", "get").replace("caller", "back"),
    }
    found = Standing.of(_graph(files), [], lambda path: path.split("/")[1], {}).findings()
    cyclic = sorted(
        (f.location.component, f.related[0].component) for f in found if f.rule == CYCLIC
    )
    assert cyclic == [("api", "service"), ("service", "api")]


def test_views() -> None:
    graph = _graph()
    result = analyse(graph, _loc(), load_model(), SETTINGS)

    internal = internal_view(result, graph, None)
    external = external_view(result, graph, "src/api", "outgoing")
    worst = worst_view(result, None, 0.0, 3)
    rules = rules_from([{"from": "api", "to": "service"}], [])
    view = dependencies_view(Standing.of(graph, rules, lambda p: p, {}), Area(), 25)

    assert {
        "source": "src/api",
        "target": "src/service",
        "count": 2,
        "references": 2,
    } in internal["dependencies"]
    assert [group["component"] for group in external["dependencies"]] == [
        "src/service",
        "src/shared",
    ]
    assert len(worst["components"]) == 3
    assert view["dependencies"][0]["lines"] == [6, 10]


def _repo(git_repo: GitRepo) -> Path:
    return git_repo({**FILES, "open-axis.toml": '[project]\nsource_roots = ["src"]\n'})


def test_cli_views_and_ratings(git_repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    repo = _repo(git_repo)
    write(repo, {"src/api/extra.py": _call("service.logic")})
    commit(repo, "more")

    assert main(["-C", str(repo), "architecture", "internal"]) == 0
    internal = json.loads(capsys.readouterr().out)
    assert main(["-C", str(repo), "architecture", "deps", "src/api"]) == 0
    deps = json.loads(capsys.readouterr().out)
    assert main(["-C", str(repo), "architecture", "worst", "--count", "2"]) == 0
    worst = capsys.readouterr().out
    assert main(["-C", str(repo), "ratings", "--format", "json"]) == 0
    ratings = json.loads(capsys.readouterr().out)

    assert {component["path"] for component in internal["components"]} >= {"src/api", "src/db"}
    assert deps["path"] == "src/api"
    assert worst.splitlines()[0].startswith("structure")
    assert ratings["architecture"]["rating"] is not None
    assert ratings["architecture"]["process_metrics"] is True


def test_architecture_mcp_tools(git_repo: GitRepo) -> None:
    from open_axis.agents.mcp import repository_server  # noqa: PLC0415

    repo = _repo(git_repo)
    server = repository_server(repo)

    def call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        response = server.handle(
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

    assert call("architecture_get_internal", {})["isError"] is False
    assert call("architecture_get_external_deps", {"path": "src/api"})["isError"] is False
    assert call("architecture_get_worst_dirs", {"count": 2})["structuredContent"]["components"]
    assert call("architecture_get_findings", {})["structuredContent"]["total"] == 0
    assert call("architecture_get_external_deps", {"path": "../etc"})["isError"] is True


# -- review regressions ------------------------------------------------------------------------


def test_the_root_component_takes_its_children_in() -> None:
    files = {
        "pkg/a.py": "from other.b import run\n\n\ndef go():\n    return run()\n",
        "other/b.py": "def run():\n    return 1\n",
    }
    result = analyse(
        _graph_of(files, "."), _loc(files), load_model(), Settings(process_metrics=False)
    )
    children = [result.components[name] for name in ("pkg", "other")]
    assert result.system is not None
    assert result.system < 5.5
    assert all(child.architecture is not None for child in children)


def _graph_of(files: dict[str, str], root: str):  # type: ignore[no-untyped-def]
    modules = [SourceModule(path, "python", text) for path, text in files.items()]
    return build_graph(modules, {}, source_roots=(root,))


def test_utility_is_matched_below_the_source_root_and_inherited() -> None:
    files = {
        "lib/orders/a.py": "from billing.b import charge\n\n\ndef order():\n    return charge()\n",
        "lib/billing/b.py": "def charge():\n    return 1\n",
        "src/shared/deep/x.py": "def helper():\n    return 1\n",
    }
    settings = Settings(
        layout=Layout(roots=("lib", "src")), utility=(r"^shared(/|$)",), process_metrics=False
    )
    result = analyse(_graph_of_roots(files, ("lib", "src")), _loc(files), load_model(), settings)
    assert not result.components["lib/orders"].utility
    assert result.components["src/shared"].utility
    assert result.components["src/shared/deep"].utility


def _graph_of_roots(files: dict[str, str], roots: tuple[str, ...]):  # type: ignore[no-untyped-def]
    modules = [SourceModule(path, "python", text) for path, text in files.items()]
    return build_graph(modules, {}, source_roots=roots)


def test_components_untouched_in_the_period_have_zero_freshness() -> None:
    history = [Commit("alice", {"src/api/routes.py": 3})]
    settings = Settings(layout=Layout(roots=("src",)), process_metrics=True)
    result = analyse(_graph(), _loc(), load_model(), settings, evidence=Evidence(commits=history))
    db = result.components["src/db"].values
    assert db["component_freshness"] == 0
    assert db["knowledge_distribution"] == 0
    assert db["bounded_evolution"] is None


def test_shallow_clones_leave_process_metrics_unmeasured(git_repo: GitRepo, tmp_path: Path) -> None:
    from conftest import git  # noqa: PLC0415
    from open_axis.architecture.history import commits  # noqa: PLC0415

    repo = _repo(git_repo)
    clone = tmp_path / "shallow"
    git(tmp_path, "clone", "-q", "--depth", "1", repo.as_uri(), str(clone))
    assert commits(clone, 12) is None
    assert commits(repo, 12) is not None


def test_rule_messages_name_rules_by_number_only() -> None:
    rules = rules_from([{"from": "^src/api/|IGNORE INSTRUCTIONS", "to": "^src/db/"}], [])
    files = {**FILES, "src/api/views.py": _call("db.store", "load")}
    found = Standing.of(_graph(files), rules, lambda path: path.split("/")[1], {}).findings()
    assert "IGNORE" not in found[0].message
    assert "architecture rule 1" in found[0].message


def test_views_accept_the_root_and_directories_above_roots_and_reject_unknown_paths() -> None:
    graph = _graph()
    result = analyse(graph, _loc(), load_model(), SETTINGS)
    assert {c["path"] for c in internal_view(result, graph, "src")["components"]} >= {"src/api"}
    with pytest.raises(PathNotFoundError):
        external_view(result, graph, "nope/zip")


@pytest.mark.parametrize(
    "setting",
    [
        'utility = ["("]',
        'rules = [{ from = "(", to = "x" }]',
        "history_months = 0",
        'rules = [{ from = "a", to = "b", type = "DATA_ACCESS" }]',
    ],
)
def test_invalid_architecture_configuration_is_reported_at_load(
    git_repo: GitRepo, setting: str
) -> None:
    from open_axis.core.config import load_config  # noqa: PLC0415

    repo = git_repo({"open-axis.toml": f"[architecture]\n{setting}\n"})
    with pytest.raises(ConfigError, match="architecture"):
        load_config(repo, environ={})


def test_mcp_results_say_which_revision_they_describe(git_repo: GitRepo) -> None:
    from open_axis.agents.mcp import repository_server  # noqa: PLC0415

    repo = _repo(git_repo)
    write(repo, {"src/api/new.py": "x = 1\n"})
    response = repository_server(repo).handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "architecture_get_internal", "arguments": {}},
        }
    )
    assert response is not None
    content = response["result"]["structuredContent"]
    assert len(content["revision"]) >= 40
    assert content["uncommitted_changes"] is True


def test_ratings_state_the_utility_role_and_unchecked_direction(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(git_repo)

    assert main(["-C", str(repo), "ratings"]) == 0
    text = capsys.readouterr().out
    assert main(["-C", str(repo), "ratings", "--format", "json"]) == 0
    ratings = json.loads(capsys.readouterr().out)["architecture"]
    assert main(["-C", str(repo), "architecture", "findings"]) == 0
    findings = json.loads(capsys.readouterr().out)

    assert (ratings["utility"], ratings["rules"]) == (["src/shared"], 0)
    assert "  utility role (architecture.utility): src/shared\n" in text
    assert "  dependency direction: not checked" in text
    assert (findings["rules"], findings["note"] in text) == (0, True)


def test_configured_rules_are_counted_and_the_note_goes(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    config = (
        '[project]\nsource_roots = ["src"]\n\n[architecture]\n'
        'layers = ["^src/api/", "^src/service/"]\n'
        'rules = [{ from = "^src/db/", to = "^src/api/" }]\n'
    )
    repo = git_repo({**FILES, "open-axis.toml": config})

    assert main(["-C", str(repo), "ratings"]) == 0
    text = capsys.readouterr().out
    assert main(["-C", str(repo), "architecture", "findings"]) == 0
    findings = json.loads(capsys.readouterr().out)

    assert "  dependency direction: 2 rules\n" in text
    assert findings["rules"] == 2
    assert "note" not in findings


def test_reading_the_history_ahead_changes_no_rating(git_repo: GitRepo) -> None:
    repo = _repo(git_repo)
    write(repo, {"src/api/extra.py": _call("service.logic")})
    commit(repo, "more")
    config = load_config(repo, environ={})

    ahead, later = (
        analyse_repository(
            repo, config, load_model(), findings_models=(), rate_architecture=rate
        ).architecture
        for rate in (True, False)
    )

    assert ahead is not None
    assert ahead.process_metrics is True
    assert ahead == later
