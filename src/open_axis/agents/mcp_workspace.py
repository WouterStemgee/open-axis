"""One MCP server for the git repositories below folders the user chose (SPEC §12.6, ADR 0020).

Chat apps such as Claude Desktop and the ChatGPT desktop app start one server for every
conversation, not one per project. In workspace mode each tool takes a `repository` argument, and
`list_repositories` names the repositories the server may analyse.
"""

from __future__ import annotations

import itertools
import os
from collections.abc import Callable, Iterator, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from open_axis.agents.mcp import Server, Tool, ToolError
from open_axis.agents.mcp_tools import tools_for
from open_axis.core import git

MAX_DEPTH = 4  # levels below a root searched for repositories
MAX_REPOSITORIES = 500
_SKIPPED = frozenset({"node_modules", "vendor", "venv", "site-packages", "__pycache__"})
_REPOSITORY = {
    "type": "string",
    "description": (
        "The repository to analyse: its absolute path, or its path relative to a root, as "
        "list_repositories gives it. May be left out when there is only one."
    ),
}


class Workspace:
    """The roots a server may read, and the tools of each repository below them."""

    def __init__(self, roots: Sequence[Path], client: Callable[[], str]) -> None:
        self.roots = tuple(sorted({root.expanduser().resolve() for root in roots}))
        self.client = client
        self._tools: dict[Path, dict[str, Tool]] = {}

    def repositories(self) -> list[Path]:
        """The repositories below the roots, sorted, at most ``MAX_REPOSITORIES`` + 1."""
        found = itertools.chain.from_iterable(_below(root, MAX_DEPTH) for root in self.roots)
        return sorted(dict.fromkeys(itertools.islice(found, MAX_REPOSITORIES + 1)))

    def name(self, repo: Path) -> str:
        """A repository's path relative to the innermost root holding it."""
        root = max((root for root in self.roots if repo.is_relative_to(root)), key=_depth)
        relative = repo.relative_to(root).as_posix()
        return repo.name if relative == "." else relative

    def resolve(self, value: Any) -> Path:
        """The repository an argument names; never one outside the roots."""
        if value is None:
            return self._only_repository()
        for candidate in self._candidates(value):
            repo = self._confined(candidate)
            if repo is not None:
                return repo
        raise ToolError(f"no git repository {value} below the roots; call list_repositories")

    def tools(self, repo: Path) -> dict[str, Tool]:
        if repo not in self._tools:
            self._tools[repo] = {tool.name: tool for tool in tools_for(repo, self.client)}
        return self._tools[repo]

    def _only_repository(self) -> Path:
        repositories = self.repositories()
        if len(repositories) != 1:
            raise ToolError("repository is required: call list_repositories to see the choices")
        return repositories[0]

    def _candidates(self, value: Any) -> list[Path]:
        """Where a `repository` argument may point: itself, or below each root."""
        if not isinstance(value, str) or not value.strip():
            raise ToolError("repository must be a path")
        given = Path(value).expanduser()
        return [given] if given.is_absolute() else [root / given for root in self.roots]

    def _confined(self, candidate: Path) -> Path | None:
        """The top level of the repository at `candidate`, if both lie inside a root."""
        folder = _existing_folder(candidate)
        if folder is None or not self._inside(folder):
            return None
        return self._top_level_inside(folder)

    def _top_level_inside(self, folder: Path) -> Path | None:
        top = git.repo_root(folder)
        if top is None:
            return None
        top = top.resolve()
        return top if self._inside(top) else None

    def _inside(self, path: Path) -> bool:
        return any(path.is_relative_to(root) for root in self.roots)


def _depth(path: Path) -> int:
    return len(path.parts)


def _existing_folder(candidate: Path) -> Path | None:
    try:
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError):  # missing, or a symbolic link loop
        return None
    return resolved if resolved.is_dir() else None


def _below(folder: Path, depth: int) -> Iterator[Path]:
    """Repositories at or below `folder`, without looking inside one or following links."""
    if (folder / ".git").exists():
        yield folder
    elif depth > 0:
        for child in _subfolders(folder):
            yield from _below(child, depth - 1)


def _subfolders(folder: Path) -> list[Path]:
    """The folders worth searching in `folder`, by name."""
    try:
        with os.scandir(folder) as entries:
            found = [Path(entry.path) for entry in entries if _searchable(entry)]
    except OSError:
        return []
    return sorted(found)


def _searchable(entry: os.DirEntry[str]) -> bool:
    if entry.name.startswith(".") or entry.name in _SKIPPED:
        return False
    try:
        return entry.is_dir(follow_symlinks=False)
    except OSError:
        return False


def workspace_server(roots: Sequence[Path], allowed: set[str] | None = None) -> Server:
    """The Open Axis tools for every repository below `roots`, optionally restricted."""
    server = Server([])
    workspace = Workspace(roots, client=lambda: server.client)
    server.instructions = _instructions(workspace)
    tools = [_list_tool(workspace), *(_routed(workspace, tool) for tool in tools_for(Path()))]
    server.tools = {tool.name: tool for tool in tools if allowed is None or tool.name in allowed}
    return server


def _instructions(workspace: Workspace) -> str:
    roots = ", ".join(str(root) for root in workspace.roots)
    return (
        "Open Axis measures code quality locally. This server serves the git repositories "
        f"below {roots}. Call list_repositories, then pass `repository` to every other tool. "
        "Tools describe a repository's working tree. A missing dependency edge means not "
        "measured, not independent."
    )


def _routed(workspace: Workspace, template: Tool) -> Tool:
    """A repository-bound tool that first picks its repository from the arguments."""

    def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        repo = workspace.resolve(arguments.get("repository"))
        rest = {key: value for key, value in arguments.items() if key != "repository"}
        result = workspace.tools(repo)[template.name].handler(rest)
        return {**result, "repository": str(repo)}

    schema = template.input_schema
    schema = {**schema, "properties": {"repository": _REPOSITORY, **schema["properties"]}}
    return replace(template, input_schema=schema, handler=handler)


def _list_tool(workspace: Workspace) -> Tool:
    def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        del arguments
        found = workspace.repositories()
        listed = [
            {"name": workspace.name(repo), "repository": str(repo)}
            for repo in found[:MAX_REPOSITORIES]
        ]
        roots = [str(root) for root in workspace.roots]
        truncated = len(found) > MAX_REPOSITORIES
        return {"roots": roots, "repositories": listed, "truncated": truncated}

    description = (
        "The git repositories this server may analyse: those below its roots, up to "
        f"{MAX_DEPTH} folders down. Pass one as `repository` to the other tools."
    )
    schema = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
    return Tool("list_repositories", "List repositories", description, schema, handler)
