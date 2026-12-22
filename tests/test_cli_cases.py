"""What the command line shows and refuses: IDs, order, counts, wrong values, files and pipes."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import GitRepo, git, write
from open_axis.agents.mcp import repository_server
from open_axis.architecture import breakdown
from open_axis.cli import cli
from open_axis.cli.cli import EXIT_BROKEN_PIPE, EXIT_INTERNAL, EXIT_OK, EXIT_USAGE, main
from open_axis.cli.cli_findings import PROPERTIES
from open_axis.core.findings import FindingIdError, resolve_id
from open_axis.roles import casing, mixed, modules
from test_change import BLOCK

# Assembled, so a scan of this repository does not report the test itself.
SHELL = "import os\n\n\ndef pay(name):\n    os.{}('pay ' + name)\n".format("system")
WIDE = "def wide(a, b, c, d, e, f):\n    return a\n"


def _run(repo: Path, *arguments: str) -> int:
    """The exit status, also when the argument parser stops the command."""
    try:
        return main(["-C", str(repo), *arguments])
    except SystemExit as stopped:
        return int(stopped.code or 0)


# -- a clone in a change check ------------------------------------------------------------------


def test_a_clone_is_reported_at_the_copy_the_change_added(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = git_repo(
        {
            "app/a.py": f"def first():\n{BLOCK}    return 1\n",
            "app/b.py": f"def second():\n{BLOCK}    return 2\n",
        }
    )
    write(repo, {"app/z.py": f"def third():\n{BLOCK}    return 3\n"})

    assert _run(repo, "check") == EXIT_OK
    text = capsys.readouterr().out
    assert "1. app/z.py:2\n" in text
    assert "Also at app/a.py:2, app/b.py:2." in text

    assert _run(repo, "check", "--format", "json") == EXIT_OK
    [finding] = json.loads(capsys.readouterr().out)["findings"]
    assert (finding["location"]["path"], finding["location"]["component"]) == ("app/z.py", "app")
    assert [item["path"] for item in finding["related_locations"]] == ["app/a.py", "app/b.py"]
    # The same finding as in the whole system, so a triage decision still finds it.
    assert _run(repo, "findings", "--property", "duplication", "--format", "json") == EXIT_OK
    assert json.loads(capsys.readouterr().out)[0]["fingerprint"] == finding["fingerprint"]


def test_a_new_copy_wins_from_a_copy_the_change_only_edited(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    lines = BLOCK.splitlines(keepends=True)
    edited = "".join([lines[0].replace("0", "7"), *lines[1:]])
    assert edited != BLOCK
    repo = git_repo({"a.py": f"def first():\n{BLOCK}    return 1\n"})
    write(
        repo,
        {
            "a.py": f"def first():\n{edited}    return 1\n",
            "b.py": f"def second():\n{edited}    return 2\n",
        },
    )

    assert _run(repo, "check") == EXIT_OK
    assert "1. b.py:2\n" in capsys.readouterr().out


# -- findings -----------------------------------------------------------------------------------


def test_the_id_findings_shows_is_the_id_triage_and_history_take(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = git_repo({"app.py": WIDE})
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.com")
    assert _run(repo, "findings") == EXIT_OK
    shown = capsys.readouterr().out.split()[0]

    assert _run(repo, "triage", shown, "--status", "WILL_FIX") == EXIT_OK
    capsys.readouterr()
    assert _run(repo, "findings", "--history", shown[:6]) == EXIT_OK
    [decision] = json.loads(capsys.readouterr().out)
    assert decision["status"] == "WILL_FIX"
    assert decision["fingerprint"].startswith(f"sha256:{shown}")
    found = repository_server(repo).tools["get_finding"].handler({"finding_id": shown})
    assert found["id"] == decision["fingerprint"]


@pytest.mark.parametrize("identifier", ["", "ab", "sha256:"])
def test_an_id_too_short_to_name_a_finding_is_refused(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str], identifier: str
) -> None:
    repo = git_repo({"app.py": WIDE})  # one finding, which an empty prefix would match

    assert _run(repo, "triage", identifier, "--status", "WILL_FIX") == EXIT_USAGE
    assert "too short" in capsys.readouterr().err
    assert _run(repo, "findings", "--history", identifier) == EXIT_USAGE
    assert not (repo / ".open-axis" / "triage.jsonl").exists()


def test_an_id_that_several_findings_share_is_refused() -> None:
    known = ("sha256:abcd1", "sha256:abcd2")

    assert resolve_id("ABCD1", known) == "sha256:abcd1"
    assert resolve_id("sha256:abcd2", known) == "sha256:abcd2"
    assert resolve_id("ffff", known) is None
    with pytest.raises(FindingIdError, match="2 findings"):
        resolve_id("abcd", known)


def test_text_findings_put_what_to_do_next_first(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = git_repo({"app.py": WIDE, "pay.py": SHELL})

    assert _run(repo, "findings") == EXIT_OK
    assert "pay.py" in capsys.readouterr().out.splitlines()[0]
    assert _run(repo, "findings", "--rank", "weight") == EXIT_OK
    assert "app.py" in capsys.readouterr().out.splitlines()[0]
    assert _run(repo, "findings", "--format", "json") == EXIT_OK  # by weight, as before
    assert json.loads(capsys.readouterr().out)[0]["location"]["path"] == "app.py"


def test_findings_say_how_many_there_are(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = git_repo({"app.py": WIDE + "\n\n" + WIDE.replace("wide", "wider")})

    assert _run(repo, "findings") == EXIT_OK
    assert capsys.readouterr().out.endswith("\n2 findings.\n")
    assert _run(repo, "findings", "--limit", "1") == EXIT_OK
    assert capsys.readouterr().out.endswith("\n1 of 2 findings shown; --limit N shows more.\n")
    assert _run(repo, "findings", "--limit", "1", "--format", "json") == EXIT_OK
    output = capsys.readouterr()
    assert len(json.loads(output.out)) == 1
    assert "1 of 2 findings shown" in output.err
    assert _run(repo, "findings", "--model", "reliability") == EXIT_OK
    assert capsys.readouterr().out == "No findings.\n"


def test_every_property_a_rule_reports_can_be_asked_for() -> None:
    reported = {breakdown.PROPERTY, casing.PROPERTY, mixed.PROPERTY, modules.PROPERTY}
    assert reported <= set(PROPERTIES)


# -- wrong values -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("arguments", "choice"),
    [
        (("check", "--models", ""), "maintainability, architecture, security"),
        (("check", "--models", "foo"), "maintainability, architecture, security"),
        (("check", "--sarif-models", "foo"), "maintainability, architecture, security"),
        (("check", "--fail-on", "foo"), "objectives, architecture, low"),
        (("check", "--max-findings", "0"), "at least 1"),
        (("check", "--max-findings", "-1"), "at least 1"),
        (("findings", "--limit", "0"), "at least 1"),
        (("findings", "--property", "foo"), "unit_size"),
        (("findings", "--property", ""), "unit_size"),
        (("findings", "--status", "bogus"), "RAW, REFINED"),
        (("findings", "--status", ""), "RAW, REFINED"),
        (("ratings", "--component", ""), "known: (root)"),
    ],
)
def test_a_value_that_selects_nothing_is_a_usage_error(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str], arguments: tuple[str, ...], choice: str
) -> None:
    repo = git_repo({"app.py": WIDE})

    assert _run(repo, *arguments) == EXIT_USAGE
    output = capsys.readouterr()
    assert output.out == ""
    assert choice in output.err


def test_an_unknown_revision_is_named_without_git_s_text(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = git_repo({"app.py": WIDE})

    assert _run(repo, "delta", "HEAD", "nope") == EXIT_USAGE
    assert capsys.readouterr().err == "open-axis: unknown revision: nope\n"


# -- files, reports and pipes -------------------------------------------------------------------


def test_check_writes_a_json_file_per_model(git_repo: GitRepo, tmp_path: Path) -> None:
    repo = git_repo({"app.py": "x = 1\n"})
    write(repo, {"app.py": WIDE, "pay.py": SHELL})
    out = tmp_path / "out"

    models = ("maintainability", "security")
    assert _run(repo, "check", "--models", ",".join(models), "--out", str(out)) == EXIT_OK

    assert sorted(path.stem for path in out.glob("*.json")) == list(models)
    for model in models:
        data = json.loads((out / f"{model}.json").read_text(encoding="utf-8"))
        assert [verdict["model"] for verdict in data["verdicts"]] == [model]
        assert {finding["model"] for finding in data["findings"]} == {model}
        assert bool(data["ratings"]) is (model == "maintainability")


def test_the_report_shows_low_risk_code_and_partial_ratings(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    small = "def small(a):\n    return a\n"  # 2 of the 4 lines; WIDE has the other 2
    repo = git_repo({"app.py": f"{small}\n\n{WIDE}", "requirements.txt": "requests==2.32.0\n"})

    assert _run(repo, "report", "--format", "markdown") == EXIT_OK
    report = capsys.readouterr().out
    assert "| unit size | 5.5 (5★) | 100 / 0 / 0 / 0 |" in report
    assert "| 50 / 0 / 50 / 0 |" in report  # unit interfacing: 6 parameters are high risk
    [health] = [line for line in report.splitlines() if line.startswith("| Open-source health")]
    assert "(partial: vulnerability" in health
    assert "★" not in health

    assert _run(repo, "ratings") == EXIT_OK
    text = capsys.readouterr().out
    assert "(partial: vulnerability" in text
    assert "  vulnerability  " not in text  # named once, not again on a line of its own


def test_doctor_says_what_a_missing_scanner_would_add(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = git_repo({"app.py": WIDE})
    monkeypatch.setattr("open_axis.security.scanners.shutil.which", lambda _name: None)

    assert _run(repo, "doctor") == EXIT_OK
    lines = capsys.readouterr().out.splitlines()
    assert "    bandit         not installed (security checks for Python)" in lines


def test_verbose_shows_the_traceback_of_an_internal_error(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_arguments: object, **_options: object) -> None:
        raise KeyError("lost")

    monkeypatch.setattr(cli, "analyse_repository", broken)
    repo = git_repo({"app.py": WIDE})

    assert _run(repo, "ratings") == EXIT_INTERNAL
    assert "Traceback" not in capsys.readouterr().err
    assert _run(repo, "--verbose", "ratings") == EXIT_INTERNAL
    assert "Traceback" in capsys.readouterr().err


@pytest.mark.skipif(sys.platform == "win32", reason="Windows reports a closed pipe differently")
@pytest.mark.parametrize("units", [1, 2000])  # noticed when flushing, and while writing
def test_a_reader_that_stops_early_is_not_an_error(git_repo: GitRepo, units: int) -> None:
    repo = git_repo({"app.py": "\n\n".join(WIDE.replace("wide", f"w{i}") for i in range(units))})
    command = [sys.executable, "-m", "open_axis", "-C", str(repo), "findings", "--limit", "9999"]

    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        assert process.stdout is not None
        assert process.stderr is not None
        process.stdout.close()
        errors = process.stderr.read()

    assert errors == b""
    assert process.returncode == EXIT_BROKEN_PIPE


def test_the_dot_graph_has_a_quoted_name(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = git_repo({"app.py": WIDE})

    assert _run(repo, "architecture", "graph", "--format", "dot") == EXIT_OK
    assert capsys.readouterr().out.startswith('digraph "open-axis" {\n')
