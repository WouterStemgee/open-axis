# 0020. Serve several repositories from one MCP server

- **Status**: Accepted
- **Date**: 2026-12-18

## Context

The MCP server (SPEC §12.6) serves the repository it was started in. Coding agents start it inside
a project, so that works for Claude Code, Codex, Cursor and the like. Chat apps are different:
Claude Desktop starts a desktop extension once, for every conversation. The ChatGPT desktop app
reads the same local server list as Codex (`~/.codex/config.toml`) and starts the servers the same
way. Neither app starts a server inside a project, so Open Axis cannot be used in them on the
projects someone works on.

The web versions of both apps connect only to remote servers over HTTPS. Reaching a local server
from them needs a public tunnel to the user's machine, which conflicts with local-first
([ADR 0004](0004-local-first.md)).

## Decision

We will let one MCP server serve the git repositories below a set of folders the user chooses:

- `open-axis mcp --roots DIR [DIR ...]` starts the server in **workspace mode**. Started outside a
  git repository without `--roots`, the server uses the folder it was started in as its root,
  unless that folder is the user's home directory or a filesystem root.
- In workspace mode every tool takes an extra optional argument, `repository`: the absolute path
  of a repository, or its path relative to a root. It may be left out when the roots hold exactly
  one repository.
- A new tool, `list_repositories`, lists the repositories below the roots: up to four levels down,
  not following symbolic links, skipping hidden folders and dependency folders, and not looking
  inside a repository it found.
- A repository must lie inside a root after symbolic links are resolved, and its git top level must
  too, so a folder inside a root cannot open a repository that encloses the root.
- Every workspace result names the repository it describes.
- Started inside a git repository, the server behaves exactly as before. Nothing changes for the
  tools, their names or their results there.

We will ship a Claude Desktop extension (an MCPB bundle) that runs the installed engine in
workspace mode with the folders the user picks when installing it, and document the ChatGPT
desktop configuration. We will not add an HTTP transport.

## Consequences

- Open Axis works in Claude Desktop, in the ChatGPT desktop app and in Cowork, on any project below
  the chosen folders, without one server per project.
- `repository` and `list_repositories` are public API (SPEC §18), as are all tool names and
  arguments.
- The agent can analyse and triage any repository below the roots, not only the one the
  conversation is about. Users choose the roots, and the server never reaches outside them.
- A workspace server keeps one cache per repository, so memory grows with the number of
  repositories used in a session.
- Hooks are a feature of coding agents. Chat apps get the tools, and the skills where the app
  supports them, but no checks at the end of a turn.
- The MCP `roots` capability is not used yet: the stateless protocol versions have no server-to-
  client requests outside a tool call, and the apps we target let the user pick folders when they
  configure the server.

## Alternatives considered

- **One server per project.** Each chat app would need a configuration entry per project, and the
  conversation would have to pick the right server. It does not scale past a few projects.
- **An HTTP transport with a tunnel**, for the web apps. It sends code-derived results through a
  third party and exposes a local server on the internet, against ADR 0004.
- **A `set_repository` tool that changes state.** It makes results depend on earlier calls, which
  breaks the stateless protocol versions and confuses parallel tool calls.
- **Bundling the engine in the extension** (the MCPB `uv` server type). The host would download the
  engine's dependencies at install time, and the extension's version could drift from the installed
  engine the plugins use. The extension runs the installed engine instead, like the plugins.
