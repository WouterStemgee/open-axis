"""Split proposals for a component's loose files (SPEC §9.2.8)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from conftest import GitRepo
from open_axis.architecture.architecture import Settings, analyse
from open_axis.architecture.architecture_split import Inputs, propose, words
from open_axis.architecture.split_roles import (
    MODEL,
    UI,
    VIEW,
    Roles,
    folder_name,
    role_groups,
    role_of,
    spelled,
)
from open_axis.architecture.split_view import Given, Sources, split_view
from open_axis.cli.cli import main
from open_axis.core.area import PathNotFoundError
from open_axis.core.layout import Defined, Layout
from open_axis.core.model import load_model
from open_axis.dependencies import SourceModule, build_graph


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
    "src/app/cli_orders.py": _module("cli_orders", "orders", "config"),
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
    """A family: files named alike, each using the first."""
    return {
        f"src/app/{prefix}_{index}.py": _module(
            f"{prefix}_{index}", *([f"{prefix}_0"] if index else []), topic=topic
        )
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
    from open_axis.agents.mcp import repository_server  # noqa: PLC0415

    repo = git_repo(FILES)
    (repo / "open-axis.toml").write_text('[project]\nsource_roots = ["src"]\n')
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


def test_a_shared_role_suffix_outweighs_a_smaller_first_word_family() -> None:
    # ResponseError shares its first word with one file and its last word with three: it joins
    # the larger family, like the other errors.
    files = {
        f"src/app/{name}.py": _module(name, *uses, topic="failure")
        for name, uses in (
            ("ResponseError", ()),
            ("ResponseCache", ()),
            ("TimeoutError", ("ResponseError",)),
            ("ParseError", ("ResponseError",)),
            ("Cli", ()),
        )
    }
    files |= {f"src/app/x{index}.py": _module(f"x{index}") for index in range(8)}
    groups = _groups(_view(files))
    assert groups["error"] == ["ParseError", "ResponseError", "TimeoutError"]


def test_numbers_are_no_family_names() -> None:
    files = {f"src/app/{name}_1.py": _module(f"{name}1") for name in ("alpha", "beta", "gamma")}
    files |= {f"src/app/x{index}.py": _module(f"x{index}") for index in range(8)}
    assert "1" not in _groups(_view(files))


def test_a_grouping_is_checked_for_cycles_between_groups(tmp_path: Path) -> None:
    graph, result = _result()
    sources = Sources(graph, FILES, load_model())
    # orders and users reference each other's files here: a cycle between the two groups.
    grouping = {
        "sales": ["orders", "invoice.py", "src/app/shipping.py", "users"],
        "store": ["order_store", "user_store"],
        "nowhere": ["missing"],
    }
    view = split_view(result, sources, "src/app", Given(grouping))
    assert _groups(view) == {
        "sales": ["invoice", "orders", "shipping", "users"],
        "store": ["order_store", "user_store"],
    }
    assert view["unknown"] == ["missing"]
    assert view["loose_files_after"] == 13 - 6
    lines = {(line["source"], line["target"]) for line in view["dependencies"]["lines"]}
    assert lines == {("sales", "store")}
    assert view["dependencies"]["violations"] == []
    with pytest.raises(ValueError, match="in two groups"):
        split_view(result, sources, "src/app", Given({"a": ["orders"], "b": ["orders.py"]}))


def test_the_proposal_reports_cycles_between_families() -> None:
    files = dict(FILES)
    # users now calls into the order files and the order files into users: the order and user
    # families depend on each other from the start. The proposal says so first.
    files["src/app/users.py"] = _module("users", "user_store", "orders", topic="user account")
    files["src/app/orders.py"] = _module("orders", "order_store", "invoice", "users", topic="order")
    view = _view(files)
    kinds = {item["kind"] for item in view["dependencies"]["violations"]}
    assert "cyclic" in kinds
    assert view["dependencies"]["entanglement"] > 0
    assert view["cycle_free"] is False


# Two families that depend one way, alpha on beta, and a file that is most like alpha but that
# beta uses: in alpha it would close a cycle, in beta too.
CYCLE = {
    "src/app/alpha_one.py": _module("alpha_one", "alpha_two", "beta_one", topic="alpha alpha"),
    "src/app/alpha_two.py": _module("alpha_two", topic="alpha alpha"),
    "src/app/beta_one.py": _module("beta_one", "beta_two", topic="beta beta"),
    "src/app/beta_two.py": _module("beta_two", "middle", topic="beta beta"),
    "src/app/middle.py": _module("middle", "alpha_two", topic="alpha alpha alpha"),
} | {f"src/app/x{index}.py": _module(f"x{index}") for index in range(8)}


def test_no_merge_adds_a_cycle_between_groups() -> None:
    view = _view(CYCLE)
    assert _groups(view) == {"alpha": ["alpha_one", "alpha_two"], "beta": ["beta_one", "beta_two"]}
    assert "src/app/middle.py" in view["staying"]
    assert view["cycle_free"] is True
    assert view["dependencies"]["violations"] == []


def test_a_name_alone_makes_no_group() -> None:
    # Three views end in Block but none uses another: no block family. Each joins the part it
    # belongs to by its references instead.
    files = {
        f"src/app/{name}.py": _module(name, *uses, topic="tax figures")
        for name, uses in (
            ("DividendBlock", ("figures",)),
            ("GainsBlock", ("figures",)),
            ("TobBlock", ("figures",)),
            ("figures", ()),
        )
    }
    # Enough other files that figures, used by three, is not shared.
    files |= {f"src/app/x{index}.py": _module(f"x{index}") for index in range(16)}
    groups = _groups(_view(files))
    assert "block" not in groups
    assert groups == {"figures": ["DividendBlock", "GainsBlock", "TobBlock", "figures"]}


def test_a_file_without_references_to_its_neighbours_stays() -> None:
    files = dict(FILES)
    # Talks about orders, but nothing in the package uses it and it uses nothing there.
    files["src/app/devices.py"] = _module("devices", topic="order order cart invoice")
    view = _view(files)
    assert "src/app/devices.py" in view["staying"]


def test_a_seed_starts_the_proposal(git_repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    graph, result = _result()
    sources = Sources(graph, FILES, load_model())
    # The user wants a store group, keeps invoice at the top, and names a file that is not there.
    seed = {"store": ["order_store", "user_store"], "top": ["invoice"], "gone": ["missing"]}
    view = split_view(result, sources, "src/app", Given(seed, seed=True))
    groups = _groups(view)
    # The seed keeps its name and grows with the files most like it.
    assert {"order_store", "user_store"} <= set(groups["store"])
    assert "src/app/invoice.py" in view["staying"]
    assert view["unknown"] == ["missing"]
    assert all("invoice" not in files for files in groups.values())
    # A seed of one file is a group of its own.
    view = split_view(result, sources, "src/app", Given({"clock": ["clock"]}, seed=True))
    assert _groups(view)["clock"] == ["clock"]

    repo = git_repo(FILES)
    (repo / "open-axis.toml").write_text('[project]\nsource_roots = ["src"]\n')
    (repo / "seed.toml").write_text('top = ["invoice"]\nstore = ["order_store", "user_store"]\n')
    arguments = ["-C", str(repo), "architecture", "split", "src/app", "--format", "json"]
    assert main([*arguments, "--seed", str(repo / "seed.toml")]) == 0
    assert "order_store" in _groups(json.loads(capsys.readouterr().out))["store"]
    both = ["--seed", str(repo / "seed.toml"), "--check", str(repo / "seed.toml")]
    assert main([*arguments, *both]) == 2


def test_mcp_takes_a_seed(git_repo: GitRepo) -> None:
    from open_axis.agents.mcp import repository_server  # noqa: PLC0415

    repo = git_repo(FILES)
    (repo / "open-axis.toml").write_text('[project]\nsource_roots = ["src"]\n')
    server = repository_server(repo)

    def call(arguments: dict[str, Any]) -> dict[str, Any]:
        response = server.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "architecture_get_split_proposal", "arguments": arguments},
            }
        )
        assert response is not None
        return response

    seeded = call({"path": "src/app", "seed": {"store": ["order_store", "user_store"]}})
    assert "user_store" in _groups(seeded["result"]["structuredContent"])["store"]
    both = call({"seed": {"a": ["orders"]}, "grouping": {"a": ["orders"]}})
    assert both["result"]["isError"] is True


def test_the_text_warns_about_cycles_first(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = git_repo(FILES)
    (repo / "open-axis.toml").write_text('[project]\nsource_roots = ["src"]\n')
    grouping = repo / "grouping.toml"
    # orders uses invoice, and invoice and shipping use order_store and orders: split this way,
    # a and b depend on each other.
    grouping.write_text('a = ["orders", "order_store"]\nb = ["invoice", "shipping"]\n')
    assert (
        main(["-C", str(repo), "architecture", "split", "src/app", "--check", str(grouping)]) == 0
    )
    lines = capsys.readouterr().out.splitlines()
    assert lines[1] == "warning: these groups would depend on each other in a cycle: a -> b"


# -- roles: logic apart from views ---------------------------------------------------------------

WEB = Path(__file__).parent / "fixtures" / "split" / "web"


@pytest.mark.parametrize(
    ("file", "role"),
    [
        ("Overview.tsx", VIEW),
        ("tob-declaration.tsx", VIEW),
        ("Card.vue", VIEW),
        ("model.ts", MODEL),
        ("useTaxData.ts", MODEL),
        ("useTaxData.tsx", MODEL),
        ("styles.ts", UI),
        ("Button.styles.ts", UI),
        ("theme.js", UI),
        ("orders.py", None),
    ],
)
def test_roles_by_file_name(file: str, role: str | None) -> None:
    assert role_of(file) == role


def test_role_groups_hold_only_what_closes_no_cycle() -> None:
    files = ["A.tsx", "B.tsx", "Shared.tsx", "Kin.tsx", "KinParts.tsx", "logic.ts", "data.ts"]
    files += ["impure.ts", "styles.ts"]
    references = [
        ("A.tsx", "logic.ts"),
        ("impure.ts", "A.tsx"),  # logic that uses a view stays with the views
        ("B.tsx", "Shared.tsx"),
        ("Shared.tsx", "styles.ts"),
        ("KinParts.tsx", "styles.ts"),
    ]
    # Shared and KinParts are used by much of the directory; KinParts belongs with Kin by name.
    shared = {"Shared.tsx", "KinParts.tsx", "logic.ts"}
    assert role_groups(Roles(files, references, shared)) == {
        MODEL: ["data.ts", "logic.ts"],
        UI: ["Shared.tsx", "styles.ts"],
    }
    # Not a user interface: a Python file among them, or too few views.
    assert role_groups(Roles([*files, "tool.py"], references, shared)) == {}
    assert role_groups(Roles(["A.tsx", "logic.ts", "data.ts"], references, shared)) == {}


def test_role_folders_take_the_names_the_repository_uses() -> None:
    assert folder_name(MODEL, {}) == "model"
    assert folder_name(MODEL, {"models": 2, "model": 1}) == "models"
    assert folder_name(UI, {"views": 1}) == "views"
    assert spelled("report", {"reports": 3}) == "reports"
    assert spelled("report", {"report": 1, "reports": 3}) == "report"
    assert spelled("report", {}) == "report"


def test_a_user_interface_splits_into_logic_shared_ui_and_parts() -> None:
    """The fixture copies a tax screen's directory: an overview and reports, the logic and hooks
    they share, styles and a tip every view uses. A sibling directory names its folders `models`
    and `views`."""
    files = {
        path.relative_to(WEB).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(WEB.rglob("*.ts*"))
    }
    modules = [SourceModule(path, "typescript", text) for path, text in files.items()]
    graph = build_graph(modules, {}, source_roots=("src",))
    loc = {path: max(1, text.count("\n")) for path, text in files.items()}
    result = analyse(graph, loc, load_model(), SETTINGS)
    view = split_view(result, Sources(graph, files, load_model()), "src/taxes")
    assert _groups(view) == {
        # The views of the overview render each other; OverviewParts names the part.
        "overview": [
            "Deadlines",
            "DividendBlock",
            "GainsBlock",
            "Overview",
            "OverviewParts",
            "TobBlock",
            "tob-declaration",
        ],
        "report": ["CapitalGainsReport", "DividendTaxReport", "ReportParts", "TobReport"],
        # Logic and hooks, shared or not, in the folder name the repository already uses.
        "models": ["declaration", "export-lines", "model"],
        # Styles and the views much of the directory uses.
        "views": ["Exemptions", "Tip", "styles"],
    }
    # The three Blocks and the three Reports share a last word but no references: no families.
    # Export and YearControl reference only the logic and the styles: they stay.
    assert [Path(file).name for file in view["staying"]] == ["Export.tsx", "YearControl.tsx"]
    assert view["cycle_free"] is True
    assert (view["loose_files"], view["loose_files_after"]) == (19, 2)
    assert view["code_breakdown"] == pytest.approx(1.97, abs=0.01)
    assert view["code_breakdown_after"] == pytest.approx(5.1)


def test_cli_checks_a_grouping(git_repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    repo = git_repo(FILES)
    (repo / "open-axis.toml").write_text('[project]\nsource_roots = ["src"]\n')
    grouping = repo / "grouping.toml"
    grouping.write_text('top = ["config"]\nsales = ["orders", "invoice"]\nnope = ["ghost"]\n')
    assert (
        main(["-C", str(repo), "architecture", "split", "src/app", "--check", str(grouping)]) == 0
    )
    text = capsys.readouterr().out
    assert "sales/  2 files" in text
    assert "not loose files here: ghost" in text
    grouping.write_text('sales = "orders"\n')
    assert main(["-C", str(repo), "architecture", "split", "--check", str(grouping)]) == 2
