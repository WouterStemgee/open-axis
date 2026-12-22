# Open Axis for Claude Desktop

A Claude Desktop extension (an [MCP bundle](https://github.com/modelcontextprotocol/mcpb)) that
gives Claude chats the Open Axis tools for every git repository in the folders you choose
([ADR 0020](../../docs/adr/0020-one-mcp-server-for-several-repositories.md)). It runs the engine
you installed and never downloads one.

1. Install the engine, version 0.11.0 or later:

   ```bash
   uv tool install git+https://github.com/WouterStemgee/open-axis@v0.15.0
   ```

2. Download `open-axis-<version>.mcpb` from the
   [latest release](https://github.com/WouterStemgee/open-axis/releases/latest) and open it, or
   drag it onto Claude Desktop's **Settings > Extensions** page.
3. Pick the folders that hold your projects. Open Axis serves the repositories up to four folders
   below them and nothing outside them.
4. Pick the engine: `~/.local/bin/open-axis` on macOS, where uv installs it, or
   `%USERPROFILE%\.local\bin\open-axis.exe` on Windows. The folder is hidden, so in the file
   picker press Cmd+Shift+G (macOS) and paste the path. `which open-axis` (macOS) or
   `where open-axis` (Windows) shows where it is if you installed it some other way.

Then ask Claude about a project, for example "use Open Axis to find the worst maintainability
problems in my api repository". Claude calls `list_repositories` first and passes the repository
to the other tools.

Chats get the tools but not the hooks: nothing checks a change at the end of a turn. For that, use
the [Claude Code plugin](../open-axis/README.md), which also works in Cowork.

To build the bundle yourself:

```bash
npx @anthropic-ai/mcpb pack plugins/open-axis-desktop open-axis.mcpb
```
