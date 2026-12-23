# Using Open Axis with coding agents

Open Axis reaches agents in three ways ([SPEC §12](SPEC.md#12-agent-integration)):

- **Hooks** run at fixed moments (a prompt, the end of a turn) and need no cooperation from the
  agent. Claude Code and Codex get them through the plugin.
- **The MCP server** (`open-axis mcp`) gives any MCP-capable agent tools such as
  `guardrails_quality_check` and `maintainability_get_findings`.
- **Skills** (`setup`, `change-feedback`, `diagnose`, `autofix`, `triage-findings`,
  `explore-architecture`, `architecture-drift`) are written instructions the agent follows for
  bigger tasks.

All of them run the same local engine. Nothing leaves your machine.

## Install the engine

Open Axis is not on PyPI yet. Install it from this repository with [uv](https://docs.astral.sh/uv/):

```bash
uv tool install git+https://github.com/WouterStemgee/open-axis@v0.15.0
```

Check it works in a repository:

```bash
open-axis doctor
```

## Claude Code

With the engine installed (the plugin never downloads it by itself), add the marketplace and
install the plugin:

```text
/plugin marketplace add WouterStemgee/open-axis
/plugin install open-axis@open-axis
```

The plugin brings the hooks (prompt nudges and the end-of-turn change check), the MCP server and the
skills. Run `/open-axis:setup` once per repository.

For fun, and for a real list of fakes, run `/open-axis:vibe-check` on an application with a user
interface. It scores how vibe coded the application feels, from 0 (hand-crafted) to 100 (pure prompt
soup), with a file and line for every point, and names the few defects worth fixing. The score is the
agent's judgement, not an Open Axis rating, and says nothing about who wrote the code.

To use only the MCP server, without the plugin:

```bash
claude mcp add open-axis -- open-axis mcp
```

## Codex

See the plugin section of the [README of the plugin](../plugins/open-axis/README.md). For the MCP
server alone, add this to `~/.codex/config.toml` (or `.codex/config.toml` in the repository):

```toml
[mcp_servers.open-axis]
command = "open-axis"
args = ["mcp"]
```

## Chat apps: Claude Desktop, Cowork and the ChatGPT desktop app

Chat apps start one MCP server for every conversation rather than one per project, so Open Axis
serves every git repository below folders you choose (workspace mode, engine 0.11.0 or later). The
agent calls `list_repositories` and passes `repository` to the other tools. Chats get the tools but
no hooks: ask for a check when you want one.

**Claude Desktop.** Install the extension `open-axis-<version>.mcpb` from the
[latest release](https://github.com/WouterStemgee/open-axis/releases/latest), pick your project
folders and the installed `open-axis` command; see [its README](../plugins/open-axis-desktop/README.md).

**Cowork.** Add the marketplace in the desktop app (**Customize > Browse plugins > + > Add
marketplace from GitHub**, `WouterStemgee/open-axis`) and install `open-axis`. Cowork runs the
plugin's MCP server when the task runs on your computer. If the folder Cowork starts it in is not a
git repository, the server serves the repositories below that folder.

**ChatGPT desktop app.** It reads its local MCP servers from `~/.codex/config.toml`, like Codex.
Print a configuration for your project folders and add it to that file (or open it from the app's
**Settings > Configuration**):

```bash
open-axis mcp --roots ~/Projects --print-config codex
```

```toml
[mcp_servers.open-axis]
command = "/Users/you/.local/bin/open-axis"
args = ["mcp", "--roots", "/Users/you/Projects"]
```

The command is an absolute path because desktop apps do not start servers with your shell's
`PATH`. `--print-config json` prints the same server as an `mcpServers` entry, for
`claude_desktop_config.json` or other clients.

The web versions of Claude and ChatGPT reach only remote servers. Open Axis has no remote server:
it would expose your machine and send results through a third party
([ADR 0020](adr/0020-one-mcp-server-for-several-repositories.md)).

## Other agents (MCP)

Every recipe starts the same command, `open-axis mcp`, in the repository the agent works in.

**Cursor** (`.cursor/mcp.json`):

```json
{ "mcpServers": { "open-axis": { "command": "open-axis", "args": ["mcp"] } } }
```

**VS Code with GitHub Copilot** (`.vscode/mcp.json`):

```json
{ "servers": { "open-axis": { "type": "stdio", "command": "open-axis", "args": ["mcp"] } } }
```

**Gemini CLI** (`.gemini/settings.json`):

```json
{ "mcpServers": { "open-axis": { "command": "open-axis", "args": ["mcp"] } } }
```

**OpenCode** (`opencode.json`):

```json
{ "mcp": { "open-axis": { "type": "local", "command": ["open-axis", "mcp"] } } }
```

**Cline** (`cline_mcp_settings.json`):

```json
{ "mcpServers": { "open-axis": { "command": "open-axis", "args": ["mcp"] } } }
```

Other MCP clients take the same command and arguments. Use `open-axis mcp --tools a,b` to expose
only some tools.

## Agents without hooks

Agents that cannot run hooks can still be asked to check their work. `open-axis init --agents-md`
adds standing instructions to `AGENTS.md`, and the git hooks report without blocking:
`open-axis hook pre-commit --runtime git` judges the staged change, and `open-axis hook pre-push
--runtime git` judges the commits being pushed (not uncommitted work). With the [pre-commit](https://pre-commit.com/)
framework:

```yaml
repos:
  - repo: https://github.com/WouterStemgee/open-axis
    rev: v0.15.0
    hooks:
      - id: open-axis
```

## Turning things off

- Per repository: `[agent] enabled = false` in `open-axis.toml`, or `mode = "notify"` to never
  hand findings back during a turn.
- Per nudge: `[agent] nudges = { guardrails = false }`.
- Per model: at the end of a turn the stop hook checks maintainability, security (secrets included)
  and added packages. `[agent] models = ["maintainability"]` narrows that; adding `architecture` or
  `reliability` widens it. New cycles and dependencies your rules forbid are always reported.
- [Stand-in code](security.md#stand-in-code), such as a call the agent only simulated, is always
  reported too. Switch it off with `[reliability] disabled_rules`.
- The flat-directory warning: at the end of a turn, the stop hook also reports a file the session
  added to a directory with more than 10 loose files, and names the `open-axis architecture split`
  command that proposes subdirectories. Switch it off with `[agent] code_breakdown = false`. For a
  directory that is flat on purpose, such as database migrations, leave it out of the scope
  (`scope.exclude`) or declare it as a component (`architecture.components`) instead.
- The mixed-roles warning: the stop hook also reports a directory the session made mix view
  files (components, styles) with model files (hooks, logic, adapters), or mix more of them, and
  says where the files go. Switch it off with `[agent] mixed_roles = false`, or teach Open Axis
  your layout in `[roles]`. The maintainability rules on roles (a module mixing React code, pure
  logic and I/O; a file named in another casing than its siblings) come with the maintainability
  check.
- For one shell or session: `OPEN_AXIS_DISABLE=1`.
