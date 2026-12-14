"""Split proposals for a component's loose files (SPEC §9.2.8)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from conftest import GitRepo
from spokeshave.architecture import PathNotFoundError, Settings, analyse
from spokeshave.architecture_split import Inputs, Sources, propose, split_view, words
from spokeshave.cli import main
from spokeshave.dependencies import SourceModule, build_graph
from spokeshave.layout import Defined, Layout
from spokeshave.model import load_model


def _imports(*names: str) -> str:
    return "".join(f"from app.{name} import thing_{name}\n" for name in names)


def _module(name: str, *uses: str, topic: str = "") -> str:
    calls = "".join(f"    thing_{used}()\n" for used in uses)
    return (
        f'"""{topic}"""\n\n{_imports(*uses)}\n\ndef thing_{name}():\n'
        f"    return 1\n\n\ndef run_{name}():\n{calls or '    pass'}\n"
    )


# An application package with 13 loose files: a command-line front end in three files, an order
# domain, a user domain, shared configuration that everything reads, and the package marker.
FILES = {
    "src/app/__init__.py": "",
    "src/app/config.py": _module("config", topic="settings settings"),
    "src/app/cli.py": _module("cli", "cli_orders", "cli_users", "config"),
    "src/app/cli_orders.py": _module("cli_orders", "orders", "invoice", "config"),
    "src/app/cli_users.py": _module("cli_users", "users", "config"),
    "src/app/orders.py": _module("orders", "order_store", "invoice", "config", topic="order cart"),
    "src/app/order_store.py": _module("order_store", "config", topic="order table cart"),
    "src/app/invoice.py": _module("invoice", "order_store", "config", topic="order invoice cart"),
    "src/app/shipping.py": _module("shipping", "orders", "invoice", topic="order parcel cart"),
    "src/app/users.py": _module("users", "user_store", "config", topic="user account login"),
    "src/app/user_store.py": _module("user_store", "config", topic="user account table"),
    "src/app/passwords.py": _module("passwords", "users", "user_store", topic="user login hash"),
    "src/app/clock.py": _module("clock", topic="time"),
}
SETTINGS = Settings(layout=Layout(roots=("src",)), process_metrics=False)


def _result(files: dict[str, str] = FILES) -> tuple[Any, Any]:
    modules = [SourceModule(path, "python", text) for path, text in files.items()]
    graph = build_graph(modules, {}, source_roots=("src",))
    loc = {path: max(1, text.count("\n")) for path, text in files.items()}
    return graph, analyse(graph, loc, load_model(), SETTINGS)


def _view(files: dict[str, str] = FILES, path: str | None = "src/app") -> dict[str, Any]:
    graph, result = _result(files)
    return split_view(result, Sources(graph, files, load_model()), path)


def _groups(view: dict[str, Any]) -> dict[str, list[str]]:
    return {group["name"]: [Path(file).stem for file in group["files"]] for group in view["groups"]}


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("open_source_data", ["open", "source", "data"]),
        ("JsonDeserializationContext", ["json", "deserialization", "context"]),
        ("HTTPServer", ["http", "server"]),
        ("create-instance", ["create", "instance"]),
        ("_termui_impl", ["termui", "impl"]),
    ],
)
def test_names_split_into_words(name: str, expected: list[str]) -> None:
    assert words(name) == expected


def test_families_by_name_and_files_by_references_and_words() -> None:
    view = _view()
    # cli* and user* are families by name. The order files share no first word but reference
    # each other and talk about orders; passwords joins the users it uses.
    assert _groups(view) == {
        "orders": ["invoice", "order_store", "orders", "shipping"],
        "cli": ["cli", "cli_orders", "cli_users"],
        "users": ["passwords", "user_store", "users"],
    }
    # The marker stays, config is shared (used by more than 15% of the units), and clock has
    # nothing in common with anything.
    assert [Path(file).stem for file in view["staying"]] == ["__init__", "clock", "config"]
    assert (view["loose_files"], view["loose_files_after"]) == (13, 3)
    assert view["code_breakdown"] == pytest.approx(2.9)  # 13 files: between 10 (3.5) and 15 (2.5)
    assert view["code_breakdown_after"] == pytest.approx(4.9)  # 3 files: between 0 and 5


def test_a_front_end_does_not_pull_in_what_it_uses() -> None:
    # The command line uses the order and user files; without discounting it, its references
    # would tie both domains to it. cli is used by nothing but its own family, so it is a front
    # end and its references are left out.
    groups = _groups(_view())
    assert set(groups["cli"]) == {"cli", "cli_orders", "cli_users"}


def _many(prefix: str, count: int, topic: str = "report") -> dict[str, str]:
    return {
        f"src/app/{prefix}_{index}.py": _module(f"{prefix}{index}", topic=topic)
        for index in range(count)
    }


def test_two_families_never_merge_and_groups_respect_the_limit() -> None:
    files = _many("report", 3) | _many("reports", 2) | _many("page", 3, "report page")
    files |= _many("note", 12)
    groups = _groups(_view(files))
    assert sorted(groups) == ["note", "page", "report"]  # report and reports are one family
    assert len(groups["report"]) == 5
    assert len(groups["note"]) == 12  # a family may exceed the limit; nothing joins it then


def test_names_of_groups_without_a_family() -> None:
    files = {
        "src/app/a.py": _module("a", "base", topic="ledger"),
        "src/app/b.py": _module("b", "base", topic="ledger"),
        "src/app/base.py": _module("base", topic="ledger"),
    }
    files |= {f"src/app/x{index}.py": _module(f"x{index}") for index in range(12)}
    # The group is named after the file the others build on.
    assert "base" in _groups(_view(files))


def test_proposals_are_deterministic() -> None:
    assert json.dumps(_view(), sort_keys=True) == json.dumps(_view(), sort_keys=True)


def test_the_proposal_reads_only_the_component_it_splits() -> None:
    graph, result = _result()
    proposal = propose(Inputs(result.components["src/app"], graph, result.chains, FILES))
    moved = {file for group in proposal.groups for file in group.files}
    assert moved | set(proposal.staying) == set(proposal.loose)
    assert not moved & set(proposal.staying)


def test_the_default_target_and_errors() -> None:
    assert _view(path=None)["component"] == "src/app"
    with pytest.raises(PathNotFoundError):
        _view(path="src/nothing")
    modules = [SourceModule(path, "python", text) for path, text in FILES.items()]
    graph = build_graph(modules, {}, source_roots=(".",))
    layout = Layout(components=(Defined("domain", ("src/app/**",)),))
    loc = dict.fromkeys(FILES, 1)
    result = analyse(graph, loc, load_model(), Settings(layout=layout, process_metrics=False))
    with pytest.raises(PathNotFoundError, match="not a directory component"):
        split_view(result, Sources(graph, FILES, load_model()), "domain")


def test_cli_and_mcp(git_repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    from spokeshave.mcp import repository_server  # noqa: PLC0415

    repo = git_repo(FILES)
    (repo / "spokeshave.toml").write_text('[project]\nsource_roots = ["src"]\n')
    assert main(["-C", str(repo), "architecture", "split", "src/app", "--format", "json"]) == 0
    view = json.loads(capsys.readouterr().out)
    assert set(_groups(view)) == {"orders", "cli", "users"}
    assert main(["-C", str(repo), "architecture", "split"]) == 0
    text = capsys.readouterr().out
    assert text.startswith("src/app: 13 loose files")
    assert "cli/  3 files" in text

    response = repository_server(repo).handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "architecture_get_split_proposal", "arguments": {}},
        }
    )
    assert response is not None
    assert response["result"]["structuredContent"]["component"] == "src/app"
