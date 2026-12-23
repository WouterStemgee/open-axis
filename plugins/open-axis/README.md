# Open Axis plugin for Claude Code, Cowork and Codex

This plugin connects your coding agent to [Open Axis](../../README.md), which runs locally:

- **Hooks.** Every prompt gets a short quality nudge. When the agent finishes a turn, Open Axis
  checks what the change made worse and hands the findings back to the agent, at most once per
  prompt. Hooks never block a commit or push, and they fail open.
- **MCP server**, with these tools:
  - changes: `guardrails_quality_check`, `check_changes`;
  - findings: `maintainability_get_ratings`, `maintainability_get_findings`,
    `security_get_findings`, `reliability_get_findings`, `get_finding`, `update_finding`;
  - architecture: `architecture_get_internal`, `architecture_get_external_deps`,
    `architecture_get_worst_dirs`, `architecture_get_findings`,
    `architecture_get_layer_proposal`, `architecture_get_split_proposal`;
  - open source: `opensource_get_risks`, `opensource_get_vulnerabilities`;
  - `list_repositories`, when it serves several repositories.
- **Skills.** `setup`, `change-feedback`, `diagnose`, `autofix`, `triage-findings`,
  `explore-architecture`, `architecture-drift` and `vibe-check`.
- **Agents** (Claude Code).
  - `architecture-explorer` answers questions about code structure from the dependency graph.
  - `dependency-researcher` researches fixed versions, upgrade size and alternatives for one
    dependency from public sources, without seeing the repository.

  Codex has no plugin agents; its prompt nudge points at the `explore-architecture` skill
  instead.

The plugin needs the engine, installed once with [uv](https://docs.astral.sh/uv/):

```bash
uv tool install git+https://github.com/WouterStemgee/open-axis@v0.15.0
```

The plugin never downloads anything by itself: Open Axis uses the network only with consent.

- **The MCP server and the skills** run the installed `open-axis`.
- **The hooks** run the installed `open-axis` when it has the plugin's major version and is at
  least the plugin's version. Otherwise they use that version from uv's cache, if it is there.
  Without an engine, hooks show a one-line notice with the install command and never block the
  agent. Set `OPEN_AXIS_PLUGIN_DOWNLOAD=1` to let the hooks fetch the plugin's version through
  `uvx` instead.

## Claude Code

```text
/plugin marketplace add WouterStemgee/open-axis
/plugin install open-axis@open-axis
```

Then run `/open-axis:setup` in each repository.

## Codex

```bash
codex plugin marketplace add WouterStemgee/open-axis
codex plugin add open-axis@open-axis
```

Codex asks you to review and trust the plugin's hooks: open `/hooks` and approve them. On Windows,
the Codex hooks call `open-axis` directly.

## Cowork, Claude Desktop and the ChatGPT desktop app

In Cowork, add the marketplace from **Customize > Browse plugins > + > Add marketplace from
GitHub** (`WouterStemgee/open-axis`) and install `open-axis`. For Claude Desktop chats, install the
[desktop extension](../open-axis-desktop/README.md) instead. For the ChatGPT desktop app, see
[docs/agents.md](../../docs/agents.md#chat-apps-claude-desktop-cowork-and-the-chatgpt-desktop-app).
Started outside a git repository, the MCP server serves every repository below the folder it was
started in, and its tools then take a `repository` argument.

## Configuration

Behaviour is configured per repository in `open-axis.toml`
([configuration](../../docs/configuration.md)):

```toml
[agent]
mode = "continue-once"   # or "notify" (never continue a turn) or "off"
post_edit = false        # check each edited file right away
nudges = { guardrails = true, architecture_explorer = true, architecture_drift = false, profile = true }
```

Set `OPEN_AXIS_DISABLE=1` to turn every hook off for a shell or session.

## Requirements

- macOS or Linux, or Windows with Git Bash (the Claude Code hooks are POSIX shell commands).
- The engine, installed as above.
