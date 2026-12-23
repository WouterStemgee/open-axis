"""Stand-in code: rules on code that takes the place of work it does not do (SPEC §9.4), and how a
check reports them when nobody names models (SPEC §11.1)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from conftest import GitRepo, commit, write
from open_axis.agents.hooks import run_hook
from open_axis.agents.mcp import repository_server
from open_axis.cli.cli import EXIT_FAIL_ON, EXIT_OK, main
from open_axis.security.builtin_rules import (
    RULES_BY_ID,
    STAND_IN_RULES,
    SourceFile,
    demonstrates,
    scan,
)

FIXTURES = Path(__file__).parent / "fixtures" / "stand_ins"
SIMULATED, PLACEHOLDER = STAND_IN_RULES
REAL = "export async function submit() {\n  await send();\n}\n"
FAKE = "export async function submit() {\n  // Simulate API call\n  await wait(2000);\n}\n"
PAGE = "src/shop/booking.ts"


def _rules(language: str, line: str, *, has_code: bool = False) -> list[str]:
    source = SourceFile("a", language, [line], frozenset({1} if has_code else ()))
    return [finding.rule for finding in scan([source], "reliability")]


# -- what the rules read ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("language", "comment"),
    [
        ("typescript", "    // Simulate API call"),
        ("typescript", "  // For now, we'll simulate a payment method ID"),
        ("javascript", "  /* simulating a slow network request */"),
        ("javascript", "   * Simulate the delay of the server"),
        ("python", "    # TODO: simulate sending the email"),
        ("python", "    # Pretend to upload"),
        ("python", "    # pretend database lookup"),
        ("java", "  // Fake API call"),
        ("go", "\t// mock the network latency"),
    ],
)
def test_a_comment_that_admits_a_simulated_call(language: str, comment: str) -> None:
    assert _rules(language, comment) == [SIMULATED]


@pytest.mark.parametrize(
    "comment",
    [
        "// In a real app, this would be a modal",
        "// Simple line connection (in real app, calculate actual positions)",
        "# In a real implementation, you would use a search API",
        "// simplified: in a real-world application this goes through a queue",
        "// In an actual system, retry here",
    ],
)
def test_a_comment_that_says_what_a_real_application_would_do(comment: str) -> None:
    assert _rules("python", comment) == [PLACEHOLDER]


# Comments of established projects and of code that simulates for a living, none a stand-in.
@pytest.mark.parametrize(
    "comment",
    [
        "// Simulate newline behavior for consistent output formatting",
        "// If url is an object, simulate pre-1.5 signature",
        "// index history, never a forecast. A block bootstrap draws each simulated",
        "/** The simulated portfolio as it runs: units per security, cash. */",
        "// Use this to simulate network behavior.",
        "// Fake content-box until we know it's needed",
        "// Fake xhr",
        "/** A DNS call for the fake state machine. */",
        "// Simulate typing delay",
        "// Mock the pipeline provider to return an empty pipeline",
        "// We already have more than one task, that's enough for now.",
        "// in the real world, clocks drift",
        "// In production, this is set by the platform",
        "// Not implemented, intentionally: brotli",
        "// Send the request to the API",
    ],
)
def test_other_comments_are_left_alone(comment: str) -> None:
    assert _rules("typescript", comment) == []


@pytest.mark.parametrize(
    ("language", "line", "expected"),
    [
        ("typescript", "await wait(1000); // simulate network delay", [SIMULATED]),
        ("typescript", 'const url = "https://x.test"; // simulate the request', [SIMULATED]),
        ("typescript", 'const text = "// Simulate API call";', []),
        ("typescript", "const hint = 'In a real app, use a key.';", []),
        ("typescript", "alert('In a real app, this would fetch prices.');", [PLACEHOLDER]),
        ("python", 'print("# simulate the request")', []),
        ("python", "half = total // simulate(request)", []),
        ("typescript", "simulate(request);", []),
    ],
)
def test_on_a_line_of_code_only_its_comment_or_an_alert_counts(
    language: str, line: str, expected: list[str]
) -> None:
    assert _rules(language, line, has_code=True) == expected


def test_the_comment_on_a_line_starts_at_its_marker() -> None:
    def comment(language: str, line: str) -> str:
        return SourceFile("a", language, [line], frozenset({1})).comment_on(1)

    assert comment("php", 'f("#1"); # why') == "# why"
    assert comment("php", 'f("//"); // why') == "// why"
    assert comment("typescript", "this.#count += 1;") == ""
    assert comment("ruby", "a = b") == ""


def test_hostile_comments_do_not_slow_the_rules_down() -> None:
    lines = ["// simulate " + "the " * 20_000, "// mock " + "a" * 80_000, "/*" * 40_000]
    source = SourceFile("a.ts", "typescript", lines, frozenset())
    started = time.perf_counter()

    scan([source], "reliability")

    assert time.perf_counter() - started < 2


# -- fixtures -----------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["BookingPage.tsx", "search.py"])
def test_the_fixtures_have_exactly_these_findings(
    name: str, git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = git_repo({f"src/{name}": (FIXTURES / name).read_text(encoding="utf-8")})
    expected = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))

    found = [
        {"line": item["location"]["start_line"], "rule": item["rule"], "severity": item["severity"]}
        for item in _findings(repo, capsys)
    ]

    assert sorted(found, key=lambda item: item["line"]) == expected


def _findings(repo: Path, capsys: pytest.CaptureFixture[str]) -> list[dict[str, Any]]:
    assert main(["-C", str(repo), "findings", "--model", "reliability", "--format", "json"]) == 0
    found: list[dict[str, Any]] = json.loads(capsys.readouterr().out)
    return [item for item in found if item["rule"] in STAND_IN_RULES]


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("src/examples/pay.ts", True),
        ("_examples/rest/main.go", True),
        ("registry/blocks/demo/page.tsx", True),
        ("Samples/Pay.cs", True),
        ("src/mocks/handlers.ts", True),
        ("src/Button.stories.tsx", True),
        ("src/demographics/pay.ts", False),
        ("src/pay.demo.ts", False),
        ("src/sampler.py", False),
    ],
)
def test_what_counts_as_demonstration_code(path: str, expected: bool) -> None:
    assert demonstrates(path) is expected


def test_test_and_demonstration_code_may_simulate(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    paths = ("src/pay.test.ts", "tests/pay.ts", "src/demo/pay.ts", "src/pay.ts")
    repo = git_repo(dict.fromkeys(paths, FAKE))

    assert [item["location"]["path"] for item in _findings(repo, capsys)] == ["src/pay.ts"]


def test_the_shipped_reliability_model_has_a_category_for_them() -> None:
    from open_axis.security.security_models import shipped  # noqa: PLC0415

    model = shipped("reliability-top10")
    for rule in STAND_IN_RULES:
        [cwe] = RULES_BY_ID[rule].cwe
        assert model.categories_of(cwe) == ("logic-and-data-flow",)


# -- the change check ---------------------------------------------------------------------------


@pytest.fixture
def repo(git_repo: GitRepo) -> Path:
    path = git_repo({PAGE: REAL})
    _hook(path, "session-start")
    return path


def _hook(repo: Path, event: str) -> dict[str, Any]:
    output = run_hook(event, "claude-code", json.dumps({"session_id": "s", "cwd": str(repo)}), {})
    parsed: dict[str, Any] = json.loads(output) if output.strip() else {}
    return parsed


def _check(repo: Path, capsys: pytest.CaptureFixture[str], *options: str) -> dict[str, Any]:
    assert main(["-C", str(repo), "check", "--format", "json", *options]) == EXIT_OK
    data: dict[str, Any] = json.loads(capsys.readouterr().out)
    return data


def _reported(result: dict[str, Any]) -> list[tuple[str, str]]:
    return [(item["rule"], item["change"]) for item in result["findings"]]


def test_the_stop_hook_tells_the_agent_what_it_only_simulated(repo: Path) -> None:
    write(repo, {PAGE: FAKE})

    reason = _hook(repo, "stop")["reason"]

    assert f"{PAGE}:2" in reason
    assert "only simulated" in reason
    assert "never show success" in reason


def test_a_check_reports_stand_ins_without_a_reliability_verdict(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, {PAGE: FAKE + "try { submit(); } catch {}\n"})
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "check_changes", "arguments": {}},
    }

    cli = _check(repo, capsys)
    response = repository_server(repo).handle(request)
    assert response is not None

    for result in (cli, response["result"]["structuredContent"]):
        assert _reported(result) == [(SIMULATED, "introduced")]  # not the swallowed exception
        assert "reliability" not in [verdict["model"] for verdict in result["verdicts"]]


def test_the_reliability_model_reports_a_stand_in_once(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, {PAGE: FAKE})

    result = _check(repo, capsys, "--models", "reliability")

    assert _reported(result) == [(SIMULATED, "introduced")]
    assert [verdict["model"] for verdict in result["verdicts"]] == ["reliability"]


def test_only_new_stand_ins_are_reported_and_removed_ones_are_fixed(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = git_repo({PAGE: FAKE})
    write(repo, {PAGE: FAKE + "export const more = 1;\n"})
    kept = _check(repo, capsys)
    write(repo, {PAGE: REAL})
    replaced = _check(repo, capsys)

    assert kept["findings"] == []
    assert [item["rule"] for item in replaced["resolved"]] == [SIMULATED]


def test_a_disabled_rule_or_an_excluded_path_is_not_reported(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for setting in (f'disabled_rules = ["{SIMULATED}"]', 'exclude = ["src/shop/"]'):
        write(repo, {"open-axis.toml": f"[reliability]\n{setting}\n", PAGE: REAL})
        commit(repo, "configure")
        write(repo, {PAGE: FAKE})
        assert _check(repo, capsys)["findings"] == []


def test_a_stand_in_fails_a_check_only_through_its_severity(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, {PAGE: FAKE})

    assert main(["-C", str(repo), "check", "--fail-on", "objectives,high"]) == EXIT_OK
    assert main(["-C", str(repo), "check", "--fail-on", "medium"]) == EXIT_FAIL_ON
    capsys.readouterr()
