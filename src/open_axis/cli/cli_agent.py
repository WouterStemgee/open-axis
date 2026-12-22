"""Commands for agents and triage: ``mcp``, ``triage`` and ``hook`` (SPEC §12, §13)."""

from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from open_axis.agents.hooks import EVENTS, RUNTIMES, run_hook
from open_axis.agents.mcp import Server, repository_server, serve
from open_axis.agents.mcp_workspace import workspace_server
from open_axis.assessment.queries import record_fixed, triaged
from open_axis.assessment.system import analyse_repository
from open_axis.core import git
from open_axis.core.config import load_config
from open_axis.core.findings import resolve_id
from open_axis.core.model import load_model
from open_axis.triage.triage import LABELS, Decision, TriageError, now, record, validate

if TYPE_CHECKING:
    Subparsers = argparse._SubParsersAction[argparse.ArgumentParser]


class CommandError(Exception):
    """A usage error raised by an agent command."""


CLIENT_CONFIGS = ("codex", "json")


def register(commands: Subparsers) -> dict[str, Callable[[argparse.Namespace], int]]:
    """Add the agent commands to the parser and return their handlers."""
    _add_mcp(commands)
    triage = commands.add_parser("triage", help="record a triage decision for a finding")
    triage.add_argument(
        "finding_id", help="the id `open-axis findings` shows, or the first digits of it"
    )
    triage.add_argument(
        "--status",
        required=True,
        choices=("RAW", "REFINED", "WILL_FIX", "ACCEPTED", "FALSE_POSITIVE"),
    )
    triage.add_argument("--impact", choices=LABELS)
    triage.add_argument("--exploitability", choices=LABELS)
    triage.add_argument("--remark")
    triage.add_argument("--evidence")
    hook = commands.add_parser("hook", help="run an agent or git hook (reads the payload on stdin)")
    hook.add_argument("event", choices=EVENTS)
    hook.add_argument("--runtime", choices=RUNTIMES, default="generic")
    return {"mcp": _cmd_mcp, "triage": _cmd_triage, "hook": _cmd_hook}


def _add_mcp(commands: Subparsers) -> None:
    mcp = commands.add_parser("mcp", help="start the MCP server on stdio")
    mcp.add_argument("--tools", help="comma-separated tool names to expose (default: all)")
    mcp.add_argument(
        "--roots",
        nargs="+",
        type=Path,
        metavar="DIR",
        help="serve every git repository below these folders (for chat apps)",
    )
    mcp.add_argument(
        "--print-config",
        choices=CLIENT_CONFIGS,
        help="print the client configuration that starts this server, and exit",
    )


def repository(args: argparse.Namespace) -> Path:
    """The root of the git repository that `-C` (by default the current folder) is in."""
    repo = git.repo_root(Path(args.repo).resolve())
    if repo is None:
        raise CommandError(f"not a git repository: {args.repo}")
    return repo


def _cmd_mcp(args: argparse.Namespace) -> int:
    if args.print_config:
        print(_client_config(args))
        return 0
    # JSON-RPC over stdio is UTF-8 whatever the console code page is (Windows pipes default to
    # the locale encoding).
    stdin = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace", newline="\n")
    serve(_mcp_server(args), stdin, sys.stdout)
    return 0


def _allowed_tools(args: argparse.Namespace) -> set[str] | None:
    if not args.tools:
        return None
    return {name.strip() for name in args.tools.split(",") if name.strip()}


def _mcp_server(args: argparse.Namespace) -> Server:
    """One repository, or every repository below the roots (SPEC §12.6, ADR 0020). Started
    outside a repository, the server serves the folder it was started in, unless that is the
    home directory or a filesystem root."""
    allowed = _allowed_tools(args)
    if args.roots:
        _warn_about_missing(args.roots)
        return workspace_server(args.roots, allowed)
    start = Path(args.repo).resolve()
    repo = git.repo_root(start)
    if repo is not None:
        return repository_server(repo, allowed)
    if _may_serve(start):
        return workspace_server([start], allowed)
    return repository_server(None, allowed)


def _warn_about_missing(roots: list[Path]) -> None:
    for root in roots:
        if not root.expanduser().is_dir():
            print(f"open-axis: not a folder: {root}", file=sys.stderr)


def _may_serve(folder: Path) -> bool:
    """A folder outside any repository may be served, except the home folder or a drive."""
    return folder.is_dir() and folder != Path.home().resolve() and folder.parent != folder


def _client_config(args: argparse.Namespace) -> str:
    """`codex`: a `~/.codex/config.toml` table (Codex and the ChatGPT desktop app). `json`: an
    `mcpServers` entry (Claude Desktop and most other clients). Paths are absolute, because
    desktop apps do not start servers with the shell's PATH."""
    if not args.roots:
        raise CommandError("--print-config needs --roots: the folders that hold your projects")
    command = shutil.which("open-axis") or "open-axis"
    arguments = _server_arguments(args)
    if args.print_config == "codex":
        quoted = ", ".join(json.dumps(argument) for argument in arguments)
        return f"[mcp_servers.open-axis]\ncommand = {json.dumps(command)}\nargs = [{quoted}]"
    server = {"command": command, "args": arguments}
    return json.dumps({"mcpServers": {"open-axis": server}}, indent=2)


def _server_arguments(args: argparse.Namespace) -> list[str]:
    roots = [str(root.expanduser().resolve()) for root in args.roots]
    tools = ["--tools", args.tools] if args.tools else []
    return ["mcp", "--roots", *roots, *tools]


def _cmd_hook(args: argparse.Namespace) -> int:
    """Hooks always exit 0 and print only what the runtime expects (SPEC §12.1)."""
    stdin_text = _read_stdin()
    cwd = Path(args.repo).resolve()
    sys.stdout.write(run_hook(args.event, args.runtime, stdin_text, os.environ, cwd=cwd))
    return 0


def _read_stdin() -> str:
    """The hook payload, decoded as UTF-8 whatever the console code page is."""
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return ""
        return sys.stdin.buffer.read().decode("utf-8", "replace")
    except (OSError, ValueError, AttributeError):
        return ""  # no readable stdin (for example a closed pipe): treat as an empty payload


def _actor(repo: Path) -> str:
    """The git author identity the ledger records as a decision's author."""
    try:
        return git.author_identity(repo)
    except git.GitError as error:
        raise CommandError(
            "git has no author identity; set user.name and user.email, which the ledger "
            "records as the decision's author"
        ) from error


def _cmd_triage(args: argparse.Namespace) -> int:
    repo = repository(args)
    config = load_config(repo)
    model = load_model(str(config.get("model", "name")), config.get("model", "thresholds") or None)
    result = analyse_repository(repo, config, model)
    record_fixed(repo, result)
    findings = {finding.fingerprint: finding for finding in triaged(repo, result)}
    found = resolve_id(args.finding_id, findings)
    if found is None:
        raise CommandError(f"no current finding with id {args.finding_id}")
    finding = findings[found]
    decision = Decision(
        fingerprint=finding.fingerprint,
        rule=finding.rule,
        status=args.status,
        actor="",
        timestamp=now(),
        remark=args.remark,
        evidence=args.evidence,
        impact=args.impact,
        exploitability=args.exploitability,
    )
    try:
        validate(decision, finding.model)  # a wrong decision is reported before a missing identity
        record(repo, replace(decision, actor=_actor(repo)), finding.model)
    except TriageError as error:
        raise CommandError(str(error)) from error
    where = f"{finding.location.path}:{finding.location.start_line}"
    print(f"recorded {args.status} for {finding.rule} at {where}")
    return 0
