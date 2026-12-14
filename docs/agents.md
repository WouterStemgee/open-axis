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
uv tool install git+https://github.com/WouterStemgee/open-axis@v0.10.0
```

Check it works in a repository:

```bash
open-axis doctor
```

## Claude Code

Install the engine once (the plugin never downloads it by itself), then add the marketplace and
install the plugin:

```bash
uv tool install git+https://github.com/WouterStemgee/open-axis@v0.10.0
```

```text
/plugin marketplace add WouterStemgee/open-axis
/plugin install open-axis@open-axis
```

The plugin brings the hooks (prompt nudges and the end-of-turn change check), the MCP server and the
skills. Run `/open-axis:setup` once per repository.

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
    rev: v0.4.0
    hooks:
      - id: open-axis
```

## Turning things off

- Per repository: `[agent] enabled = false` in `open-axis.toml`, or `mode = "notify"` to never
  hand findings back during a turn.
- Per nudge: `[agent] nudges = { guardrails = false }`.
- The flat-directory warning: at the end of a turn, the stop hook also reports a file the session
  added to a directory with more than 10 loose files, and names the `open-axis architecture split`
  command that proposes subdirectories. Switch it off with `[agent] code_breakdown = false`. For a
  directory that is flat on purpose, such as database migrations, leave it out of the scope
  (`scope.exclude`) or declare it as a component (`architecture.components`) instead.
- For one shell or session: `OPEN_AXIS_DISABLE=1`.
