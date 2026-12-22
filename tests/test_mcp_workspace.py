"""One MCP server for several repositories (SPEC §12.6, ADR 0020)."""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

from conftest import commit, git, write
from open_axis.agents.mcp import Server, repository_server
from open_axis.agents.mcp_workspace import workspace_server
from open_axis.cli.cli import EXIT_OK, EXIT_USAGE, main
from open_axis.cli.cli_agent import _mcp_server


def _repository(path: Path, files: dict[str, str] | None = None) -> Path:
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    write(path, files or {"app.py": "def ok():\n    return 1\n"})
    commit(path, "base")
    return path


def _call(server: Server, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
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


def _names(server: Server) -> list[str]:
    listed = _call(server, "list_repositories", {})["structuredContent"]["repositories"]
    return [item["name"] for item in listed]


def test_lists_the_repositories_below_the_roots(tmp_path: Path) -> None:
    _repository(tmp_path / "web")
    _repository(tmp_path / "clients" / "acme" / "api")
    _repository(tmp_path / ".hidden" / "secret")
    _repository(tmp_path / "web-ui" / "node_modules" / "dependency")
    _repository(tmp_path / "a" / "b" / "c" / "d" / "too-deep")
    write(tmp_path / "web", {"nested/.git/HEAD": "ref: refs/heads/main\n"})
    (tmp_path / "notes").mkdir()

    result = _call(workspace_server([tmp_path]), "list_repositories", {})

    assert result["isError"] is False
    payload = result["structuredContent"]
    assert payload["roots"] == [str(tmp_path.resolve())]
    assert [item["name"] for item in payload["repositories"]] == ["clients/acme/api", "web"]
    assert payload["repositories"][1]["repository"] == str((tmp_path / "web").resolve())
    assert payload["truncated"] is False


def test_a_root_that_is_a_repository_is_listed_by_its_name(tmp_path: Path) -> None:
    repo = _repository(tmp_path / "solo")
    assert _names(workspace_server([repo, tmp_path / "missing"])) == ["solo"]


def test_tools_take_a_repository_by_relative_or_absolute_path(tmp_path: Path) -> None:
    web = _repository(tmp_path / "web")
    _repository(tmp_path / "api")
    server = workspace_server([tmp_path])

    by_name = _call(server, "maintainability_get_ratings", {"repository": "web"})
    by_path = _call(server, "maintainability_get_ratings", {"repository": str(web)})

    assert by_name["isError"] is False
    assert by_name["structuredContent"]["repository"] == str(web.resolve())
    assert by_name["structuredContent"]["revision"] == git(web, "rev-parse", "HEAD").strip()
    assert by_path["structuredContent"] == by_name["structuredContent"]


def test_tool_arguments_still_reach_the_tool(tmp_path: Path) -> None:
    _repository(tmp_path / "web")
    result = _call(
        workspace_server([tmp_path]),
        "guardrails_quality_check",
        {"repository": "web", "filename": "app.py", "code_snippet": "def ok():\n    return 2\n"},
    )
    assert result["isError"] is False
    assert result["structuredContent"]["passed"] is True


def test_a_single_repository_needs_no_argument(tmp_path: Path) -> None:
    web = _repository(tmp_path / "web")
    result = _call(workspace_server([tmp_path]), "maintainability_get_ratings", {})
    assert result["structuredContent"]["repository"] == str(web.resolve())


def test_several_repositories_need_the_argument(tmp_path: Path) -> None:
    _repository(tmp_path / "web")
    _repository(tmp_path / "api")
    result = _call(workspace_server([tmp_path]), "maintainability_get_ratings", {})
    assert result["isError"] is True
    assert "list_repositories" in result["structuredContent"]["error"]


@pytest.mark.parametrize("value", ["../outside", "missing", "notes", "", 3])
def test_refuses_what_is_not_a_repository_below_a_root(tmp_path: Path, value: object) -> None:
    root = tmp_path / "root"
    _repository(root / "web")
    _repository(tmp_path / "outside")
    (root / "notes").mkdir()
    result = _call(workspace_server([root]), "maintainability_get_ratings", {"repository": value})
    assert result["isError"] is True


def test_refuses_an_absolute_path_outside_the_roots(tmp_path: Path) -> None:
    outside = _repository(tmp_path / "outside")
    (tmp_path / "root").mkdir()
    server = workspace_server([tmp_path / "root"])
    result = _call(server, "maintainability_get_ratings", {"repository": str(outside)})
    assert result["isError"] is True


def test_refuses_a_repository_that_encloses_the_root(tmp_path: Path) -> None:
    """A folder inside a root must not open the repository the root itself lies in."""
    repo = _repository(tmp_path / "repo", {"app.py": "x = 1\n", "sub/b.py": "y = 2\n"})
    server = workspace_server([repo / "sub"])
    result = _call(server, "maintainability_get_ratings", {"repository": str(repo / "sub")})
    assert result["isError"] is True


@pytest.mark.skipif(sys.platform == "win32", reason="symbolic links need privileges on Windows")
def test_refuses_a_link_out_of_the_roots(tmp_path: Path) -> None:
    outside = _repository(tmp_path / "outside")
    root = tmp_path / "root"
    root.mkdir()
    (root / "link").symlink_to(outside, target_is_directory=True)
    server = workspace_server([root])

    result = _call(server, "maintainability_get_ratings", {"repository": "link"})

    assert result["isError"] is True
    assert _names(server) == []


def test_every_repository_tool_takes_the_argument(tmp_path: Path) -> None:
    repo = _repository(tmp_path / "web")
    single = repository_server(repo)
    workspace = workspace_server([tmp_path])
    assert set(workspace.tools) == {*single.tools, "list_repositories"}
    for name, tool in workspace.tools.items():
        if name != "list_repositories":
            assert "repository" in tool.input_schema["properties"]
            required = tool.input_schema.get("required")
            assert required == single.tools[name].input_schema.get("required")
            assert tool.description == single.tools[name].description


def test_tools_can_be_restricted(tmp_path: Path) -> None:
    server = workspace_server([tmp_path], {"list_repositories", "check_changes"})
    assert set(server.tools) == {"list_repositories", "check_changes"}


def test_the_instructions_name_the_roots(tmp_path: Path) -> None:
    server = workspace_server([tmp_path])
    assert str(tmp_path.resolve()) in server.instructions
    assert "list_repositories" in server.instructions


def _args(**values: Any) -> argparse.Namespace:
    defaults = {"repo": Path.cwd(), "tools": None, "roots": None, "print_config": None}
    return argparse.Namespace(**{**defaults, **values})


def test_started_in_a_repository_it_serves_that_repository(tmp_path: Path) -> None:
    repo = _repository(tmp_path / "web", {"app.py": "x = 1\n", "sub/b.py": "y = 2\n"})
    assert "list_repositories" not in _mcp_server(_args(repo=repo / "sub")).tools


def test_started_outside_a_repository_it_serves_the_folder(tmp_path: Path) -> None:
    _repository(tmp_path / "web")
    assert _names(_mcp_server(_args(repo=tmp_path))) == ["web"]


def test_started_in_the_home_directory_it_serves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _repository(tmp_path / "web")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert _mcp_server(_args(repo=tmp_path)).tools == {}


def test_roots_win_over_the_folder_it_started_in(tmp_path: Path) -> None:
    repo = _repository(tmp_path / "web")
    _repository(tmp_path / "projects" / "api")
    server = _mcp_server(_args(repo=repo, roots=[tmp_path / "projects"]))
    assert _names(server) == ["api"]


def test_prints_a_codex_configuration(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["mcp", "--roots", str(tmp_path), "--print-config", "codex"]) == EXIT_OK
    server = tomllib.loads(capsys.readouterr().out)["mcp_servers"]["open-axis"]
    assert Path(server["command"]).name.startswith("open-axis")
    assert server["args"] == ["mcp", "--roots", str(tmp_path.resolve())]


def test_prints_a_json_configuration(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    argv = ["mcp", "--roots", str(tmp_path), "--tools", "list_repositories", "--print-config"]
    assert main([*argv, "json"]) == EXIT_OK
    server = json.loads(capsys.readouterr().out)["mcpServers"]["open-axis"]
    assert server["args"][-2:] == ["--tools", "list_repositories"]


def test_printing_a_configuration_needs_roots() -> None:
    assert main(["mcp", "--print-config", "codex"]) == EXIT_USAGE
