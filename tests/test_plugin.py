"""Consistency of the plugin and marketplace files (SPEC §12.7)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from open_axis.agents.hooks import EVENTS, RUNTIMES
from open_axis.agents.mcp_workspace import workspace_server
from open_axis.core.config import DEFAULTS, load_config
from open_axis.security.builtin_rules import STAND_IN_RULES

ROOT = Path(__file__).parent.parent
PLUGIN = ROOT / "plugins" / "open-axis"
DESKTOP = ROOT / "plugins" / "open-axis-desktop"
JSON_FILES = sorted(
    [
        *PLUGIN.rglob("*.json"),
        *DESKTOP.glob("*.json"),
        *(ROOT / ".claude-plugin").glob("*.json"),
        *(ROOT / ".agents").rglob("*.json"),
    ]
)
SKILLS = sorted(path for path in (PLUGIN / "skills").iterdir() if path.is_dir())
_COMMAND = re.compile(r"open-axis-run\"? hook (?P<event>[\w-]+) --runtime (?P<runtime>[\w-]+)")


def _package_version() -> str:
    version: str = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]
    return version


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.sub(r"\.dev\d+$", "", version).split("."))


@pytest.mark.parametrize(
    "path", JSON_FILES, ids=[str(path.relative_to(ROOT)) for path in JSON_FILES]
)
def test_json_files_parse(path: Path) -> None:
    json.loads(path.read_text(encoding="utf-8"))


def test_versions_agree() -> None:
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    marketplace = json.loads(
        (ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8")
    )
    codex = json.loads((PLUGIN / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
    desktop = json.loads((DESKTOP / "manifest.json").read_text(encoding="utf-8"))
    launcher = (PLUGIN / "bin" / "open-axis-run").read_text(encoding="utf-8")
    pinned = re.search(r'OPEN_AXIS_PLUGIN_VERSION="([^"]+)"', launcher)
    assert pinned is not None
    plugin = {
        manifest["version"],
        marketplace["plugins"][0]["version"],
        codex["version"],
        desktop["version"],
        pinned.group(1),
    }
    assert len(plugin) == 1, plugin
    package = _package_version()
    if ".dev" in package:  # between releases the plugin points at the latest release
        assert _numbers(plugin.pop()) < _numbers(package)
    else:  # a release moves the plugin to its own version (RELEASING.md)
        assert plugin == {package}


# `open-axis@v1.2.3` in an install command or a workflow, and `rev: v1.2.3` for pre-commit.
_PIN = re.compile(r"(?:open-axis@|\brev: )v(\d+\.\d+\.\d+)")


def test_the_documentation_pins_the_released_version() -> None:
    """Every version a reader would copy is the plugin's, so old recipes cannot stay behind
    (RELEASING.md)."""
    released = ".".join(map(str, _plugin_version()))
    documents = [*ROOT.glob("*.md"), *(ROOT / "docs").glob("*.md"), *PLUGIN.parent.rglob("*.md")]
    pins = {
        path.relative_to(ROOT).as_posix(): set(_PIN.findall(path.read_text(encoding="utf-8")))
        for path in documents
        if path.name != "CHANGELOG.md"
    }
    stale = {path: found for path, found in pins.items() if found - {released}}
    assert not stale, f"pinned versions other than {released}"
    assert {"README.md", "docs/agents.md", "docs/ci.md"} <= {path for path in pins if pins[path]}


def test_the_configuration_page_shows_valid_configuration(tmp_path: Path) -> None:
    page = (ROOT / "docs" / "configuration.md").read_text(encoding="utf-8")
    examples = re.findall(r"^```toml\n(.*?)^```$", page, re.MULTILINE | re.DOTALL)
    assert examples
    for example in examples:
        (tmp_path / "open-axis.toml").write_text(example, encoding="utf-8")
        load_config(tmp_path, {})


def test_hook_commands_use_known_events_and_runtimes() -> None:
    for hooks_file in sorted((PLUGIN / "hooks").glob("*.json")):
        config = json.loads(hooks_file.read_text(encoding="utf-8"))
        commands = [
            handler["command"]
            for groups in config["hooks"].values()
            for group in groups
            for handler in group["hooks"]
        ]
        assert commands
        for command in commands:
            match = _COMMAND.search(command)
            assert match is not None, command
            assert match.group("event") in EVENTS
            assert match.group("runtime") in RUNTIMES


@pytest.mark.parametrize("skill", SKILLS, ids=[path.name for path in SKILLS])
def test_skills_have_frontmatter(skill: Path) -> None:
    text = (skill / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\n")
    frontmatter = text.split("---\n")[1]
    assert re.search(rf"^name: {re.escape(skill.name)}$", frontmatter, re.MULTILINE)
    assert re.search(r"^description: ", frontmatter, re.MULTILINE)


@pytest.mark.parametrize("skill", SKILLS, ids=[path.name for path in SKILLS])
def test_every_skill_is_documented(skill: Path) -> None:
    assert f"`{skill.name}`" in (PLUGIN / "README.md").read_text(encoding="utf-8")
    assert f"\n| `{skill.name}` |" in (ROOT / "docs" / "SPEC.md").read_text(encoding="utf-8")


def _vibe_check() -> str:
    return (PLUGIN / "skills" / "vibe-check" / "SKILL.md").read_text(encoding="utf-8")


def test_the_vibe_check_rubric_adds_up_to_100() -> None:
    levels = re.findall(r"^\| [^|]+ \| 0 \| (\d+) \| (\d+) \| (\d+) \|$", _vibe_check(), re.M)
    assert len(levels) == 6
    assert all(int(some) < int(much) < int(full) for some, much, full in levels)
    assert sum(int(full) for *_, full in levels) == 100


def test_the_vibe_check_starts_from_rules_that_exist() -> None:
    assert {rule.rsplit("/", 1)[-1] for rule in STAND_IN_RULES} <= set(
        re.findall(r"`([a-z-]+)`", _vibe_check())
    )


def test_launcher_is_executable() -> None:
    """Checked in git, which is what users get: Windows file systems have no executable bit."""
    staged = subprocess.run(
        ["git", "ls-files", "--stage", "plugins/open-axis/bin/open-axis-run"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert staged.startswith("100755 ")


def test_mcp_servers_run_the_installed_engine_without_downloading() -> None:
    for name in (".mcp.json", "codex.mcp.json"):
        server = json.loads((PLUGIN / name).read_text(encoding="utf-8"))["mcpServers"]["open-axis"]
        assert server["command"] == "open-axis"
        assert server["args"][-1] == "mcp"


def test_the_desktop_extension_serves_the_chosen_folders_with_the_installed_engine() -> None:
    """Claude Desktop starts the engine the user installed, in workspace mode (ADR 0020)."""
    manifest = json.loads((DESKTOP / "manifest.json").read_text(encoding="utf-8"))
    server = manifest["server"]
    assert server["type"] == "binary"
    assert server["mcp_config"]["command"] == "${user_config.engine}"
    assert server["mcp_config"]["args"] == ["mcp", "--roots", "${user_config.roots}"]
    roots = manifest["user_config"]["roots"]
    assert (roots["type"], roots["multiple"], roots["required"]) == ("directory", True, True)
    engine = manifest["user_config"]["engine"]
    assert (engine["type"], engine["required"]) == ("file", True)
    # Claude Desktop does not expand variables in defaults: one would name a file "${HOME}/...".
    defaults = [str(option.get("default", "")) for option in manifest["user_config"].values()]
    assert not any("${" in default for default in defaults)
    assert (DESKTOP / manifest["icon"]).read_bytes().startswith(b"\x89PNG")


def test_the_desktop_extension_lists_every_workspace_tool(tmp_path: Path) -> None:
    manifest = json.loads((DESKTOP / "manifest.json").read_text(encoding="utf-8"))
    listed = [tool["name"] for tool in manifest["tools"]]
    assert sorted(listed) == sorted(workspace_server([tmp_path]).tools)


def test_the_plugin_readme_lists_every_tool(tmp_path: Path) -> None:
    readme = (PLUGIN / "README.md").read_text(encoding="utf-8")
    assert [name for name in workspace_server([tmp_path]).tools if f"`{name}`" not in readme] == []


def test_the_launcher_downloads_only_with_consent() -> None:
    launcher = (PLUGIN / "bin" / "open-axis-run").read_text(encoding="utf-8")
    online = [line for line in launcher.splitlines() if "uvx" in line and "--from" in line]
    assert any("--offline" in line for line in online)
    assert 'OPEN_AXIS_PLUGIN_DOWNLOAD:-0}" = "1"' in launcher


def test_codex_manifest_has_its_interface_and_icons() -> None:
    manifest = json.loads((PLUGIN / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
    interface = manifest["interface"]
    for key in ("displayName", "shortDescription", "longDescription", "developerName", "category"):
        assert interface[key]
    for key in ("composerIcon", "logo"):
        assert (PLUGIN / interface[key]).read_bytes().startswith(b"\x89PNG")


@pytest.mark.parametrize("skill", SKILLS, ids=[path.name for path in SKILLS])
def test_skills_run_the_installed_engine(skill: Path) -> None:
    """Codex does not put plugin `bin/` folders on the skill shell's PATH."""
    assert "open-axis-run" not in (skill / "SKILL.md").read_text(encoding="utf-8")


@pytest.mark.skipif(sys.platform == "win32", reason="the launcher is a POSIX shell script")
def test_launcher_fails_open_for_hooks_with_a_wrong_engine(tmp_path: Path) -> None:
    fake = tmp_path / "open-axis"
    fake.write_text("#!/bin/sh\necho 'open-axis 0.0.1'\nexit 2\n", encoding="utf-8")
    fake.chmod(0o755)
    environment = {"PATH": f"{tmp_path}:/usr/bin:/bin", "HOME": str(tmp_path)}
    completed = subprocess.run(
        [
            "/bin/sh",
            str(PLUGIN / "bin" / "open-axis-run"),
            "hook",
            "prompt",
            "--runtime",
            "claude-code",
        ],
        input=b"{}",
        capture_output=True,
        env=environment,
        check=False,
    )
    assert completed.returncode == 0
    assert json.loads(completed.stdout)["systemMessage"].startswith("open-axis: check skipped")


def test_the_architecture_explorer_agent_ships_with_the_nudge() -> None:
    agent = DEFAULTS["agent"]
    assert isinstance(agent, dict)
    assert agent["nudges"]["architecture_explorer"] is True
    text = (PLUGIN / "agents" / "architecture-explorer.md").read_text(encoding="utf-8")
    frontmatter = text.split("---\n")[1]
    assert re.search(r"^name: architecture-explorer$", frontmatter, re.MULTILINE)
    tools = re.search(r"^tools: (.+)$", frontmatter, re.MULTILINE)
    assert tools is not None
    assert "mcp__plugin_open-axis_open-axis__architecture_get_internal" in tools.group(1)


def test_the_dependency_researcher_cannot_see_the_repository() -> None:
    """It receives only a package and its risks, so internal code never reaches a web search."""
    text = (PLUGIN / "agents" / "dependency-researcher.md").read_text(encoding="utf-8")
    frontmatter = text.split("---\n")[1]
    tools = re.search(r"^tools: (.+)$", frontmatter, re.MULTILINE)
    assert tools is not None
    assert {tool.strip() for tool in tools.group(1).split(",")} == {"WebFetch", "WebSearch"}


def _plugin_version() -> tuple[int, int, int]:
    launcher = (PLUGIN / "bin" / "open-axis-run").read_text(encoding="utf-8")
    found = re.search(r'OPEN_AXIS_PLUGIN_VERSION="(\d+)\.(\d+)\.(\d+)"', launcher)
    assert found is not None
    major, minor, patch = (int(part) for part in found.groups())
    return major, minor, patch


_MAJOR, _MINOR, _PATCH = _plugin_version()


@pytest.mark.skipif(sys.platform == "win32", reason="the launcher is a POSIX shell script")
@pytest.mark.parametrize(
    ("installed", "used"),
    [
        (f"{_MAJOR}.{_MINOR}.{_PATCH}", True),
        (f"{_MAJOR}.{_MINOR}.{_PATCH + 5}", True),
        (f"{_MAJOR}.{_MINOR + 6}.0", True),
        (f"{_MAJOR}.{max(_MINOR - 1, 0)}.{_PATCH + 9 if _MINOR == 0 else 9}", _MINOR == 0),
        (f"{_MAJOR + 1}.0.0", False),
    ],
)
def test_launcher_accepts_compatible_installed_engines(
    tmp_path: Path, installed: str, used: bool
) -> None:
    fake = tmp_path / "open-axis"
    fake.write_text(
        f"#!/bin/sh\nif [ \"$1\" = --version ]; then echo 'open-axis {installed}'; exit 0; fi\n"
        'echo \'{"engine":"installed"}\'\n',
        encoding="utf-8",
    )
    fake.chmod(0o755)
    environment = {"PATH": f"{tmp_path}:/usr/bin:/bin", "HOME": str(tmp_path)}
    completed = subprocess.run(
        ["/bin/sh", str(PLUGIN / "bin" / "open-axis-run"), "hook", "stop", "--runtime", "codex"],
        input=b"{}",
        capture_output=True,
        env=environment,
        check=False,
    )
    output = json.loads(completed.stdout)
    assert completed.returncode == 0
    assert (output == {"engine": "installed"}) is used
