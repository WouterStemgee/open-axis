"""A repository cannot hide a change from the check, start a program or stop the check through
git (SPEC §7, §9.3.1, §11.4, §16.3, ADR 0033). Every test goes through a command or a hook."""

from __future__ import annotations

import json
import os
import shutil
import signal
import stat
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from conftest import GitRepo, commit, git, write
from open_axis.agents.hooks import run_hook
from open_axis.agents.mcp import repository_server
from open_axis.cli.cli import EXIT_FAIL_ON, EXIT_OK, main
from open_axis.core import git as git_module
from open_axis.security import scanners

GITLEAKS = pytest.mark.skipif(shutil.which("gitleaks") is None, reason="gitleaks is not installed")
POSIX = pytest.mark.skipif(sys.platform == "win32", reason="needs shell scripts and links")
# Assembled at run time so the repository never holds anything shaped like a real token.
TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0" + "K1l2M3n4O5p6Q7r8"
UNSAFE = "import pickle\n\n\ndef load(blob):\n    return pickle." + "loads(blob)\n"
BRANCHES = "".join(f"    if a == {n}:\n        return {n}\n" for n in range(30))
COMPLEX = f"def f(a):\n{BRANCHES}    return a\n"
Capture = pytest.CaptureFixture[str]
PathWith = Callable[[Path], None]


def _check(repo: Path, capsys: Capture, *options: str) -> tuple[int, dict[str, Any]]:
    """The exit status and JSON report of `open-axis check`."""
    capsys.readouterr()
    status = main(["-C", str(repo), "check", "--format", "json", *options])
    output = capsys.readouterr()
    assert output.out, output.err
    report: dict[str, Any] = json.loads(output.out)
    return status, report


def _rules(report: dict[str, Any]) -> set[str]:
    return {finding["rule"] for finding in report["findings"]}


def _script(path: Path, *lines: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(("#!/bin/sh", *lines)) + "\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


@pytest.fixture
def marker(tmp_path: Path) -> Path:
    """The file that `program` leaves behind when it runs."""
    return tmp_path / "ran"


@pytest.fixture
def path_with(monkeypatch: pytest.MonkeyPatch) -> PathWith:
    """Put a folder first on `PATH`."""

    def prepend(folder: Path) -> None:
        monkeypatch.setenv("PATH", os.pathsep.join([str(folder), os.environ["PATH"]]))

    return prepend


@pytest.fixture
def program(tmp_path: Path) -> Path:
    """A program that leaves `marker` behind and passes its input on."""
    marker = tmp_path / "ran"
    return _script(
        tmp_path / "programs" / "mark",
        f'echo "$0 $*" >> "{marker}"',
        'if [ -f "$1" ]; then cat "$1"; else cat; fi',
    )


# 1. Attributes hide nothing.


@pytest.mark.parametrize("attribute", ["-diff", "binary"])
def test_an_attribute_cannot_hide_changed_lines(
    git_repo: GitRepo, capsys: Capture, attribute: str
) -> None:
    repo = git_repo({"app.py": "x = 1\n"})
    git(repo, "checkout", "-q", "-b", "feature")
    write(repo, {"app.py": "x = 1\n\n\n" + UNSAFE + "\n\n" + COMPLEX})
    commit(repo)
    options = ("--models", "maintainability,security", "--fail-on", "low")
    before = _check(repo, capsys, *options)
    write(repo, {".gitattributes": f"app.py {attribute}\n"})
    commit(repo)

    after = _check(repo, capsys, *options)

    assert before[0] == after[0] == EXIT_FAIL_ON
    assert "maintainability/unit-complexity" in _rules(before[1])
    assert _rules(before[1]) == _rules(after[1])


def test_content_that_git_does_not_compare_counts_as_changed(
    git_repo: GitRepo, capsys: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without `--text`, as for a file of over 512 MB, git only says that the files differ."""
    options = tuple(option for option in git_module._DIFF_OPTIONS if option != "--text")
    monkeypatch.setattr(git_module, "_DIFF_OPTIONS", options)
    repo = git_repo({"app.py": "x = 1\n", ".gitattributes": "app.py -diff\n"})
    write(repo, {"app.py": "x = 1\n\n\n" + UNSAFE})

    status, report = _check(repo, capsys, "--models", "security", "--fail-on", "low")

    assert status == EXIT_FAIL_ON
    assert report["findings"]


@POSIX
def test_a_rename_or_a_new_file_mode_changes_no_line(git_repo: GitRepo, capsys: Capture) -> None:
    repo = git_repo({"src/a.py": COMPLEX, "src/b.py": COMPLEX.replace("f(a)", "g(b, a)")})
    git(repo, "mv", "src/a.py", "src/moved.py")
    (repo / "src/b.py").chmod(0o755)

    status, report = _check(repo, capsys, "--fail-on", "low")

    assert status == EXIT_OK
    assert report["findings"] == report["unchanged"] == []


@GITLEAKS
@pytest.mark.parametrize("attribute", ["app.py -diff", "app.py bad!name"])
def test_a_secret_in_an_earlier_commit_is_found_whatever_the_attributes(
    git_repo: GitRepo, capsys: Capture, attribute: str
) -> None:
    """Only the scan of the commits sees it: the last commit no longer has the secret. A line
    that git warns about must not end that scan either."""
    repo = git_repo({"app.py": "x = 1\n", ".gitattributes": attribute + "\n"})
    git(repo, "checkout", "-q", "-b", "feature")
    write(repo, {"app.py": f'x = 1\nkey = "{TOKEN}"\n'})
    commit(repo)
    write(repo, {"app.py": "x = 1\ny = 2\n"})
    commit(repo)

    status, report = _check(repo, capsys, "--models", "security", "--fail-on", "critical")

    assert status == EXIT_FAIL_ON
    assert _rules(report) == {"security/secret"}
    assert report["notes"] == []


@GITLEAKS
def test_the_commits_of_a_shallow_clone_are_scanned(
    git_repo: GitRepo, tmp_path: Path, capsys: Capture
) -> None:
    origin = git_repo({"app.py": "x = 1\n"})
    for number in range(3):
        write(origin, {"app.py": f"x = {number + 2}\n"})
        commit(origin)
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", "--depth", "2", origin.as_uri(), str(clone)], check=True)
    git(clone, "checkout", "-q", "-b", "feature")
    write(clone, {"key.py": f'key = "{TOKEN}"\n'})
    commit(clone)
    write(clone, {"key.py": "key = None\n"})
    commit(clone)

    _, report = _check(clone, capsys, "--models", "security")

    assert _rules(report) == {"security/secret"}
    assert report["notes"] == []


# 2. Nothing the repository configures runs.


def _use_filter(repo: Path, program: Path) -> None:
    write(repo, {".gitattributes": "*.py filter=x\n"})
    commit(repo)
    git(repo, "config", "filter.x.clean", program.as_posix())
    git(repo, "config", "filter.x.smudge", program.as_posix())
    git(repo, "config", "filter.x.required", "true")


def _use_hooks_folder(repo: Path, program: Path) -> None:
    for name in ("post-index-change", "post-checkout", "reference-transaction"):
        (repo / "hooks").mkdir(exist_ok=True)
        shutil.copy(program, repo / "hooks" / name)
    git(repo, "config", "core.hooksPath", "hooks")


def _use_configured_hook(repo: Path, program: Path) -> None:
    git(repo, "config", "hook.x.event", "post-index-change")
    git(repo, "config", "hook.x.command", program.as_posix())


def _use_monitor(repo: Path, program: Path) -> None:
    git(repo, "config", "core.fsmonitor", program.as_posix())


def _use_submodule_filter(repo: Path, program: Path) -> None:
    inner = repo / "inner"
    inner.mkdir()
    git(inner, "init", "-q")
    write(inner, {"a.txt": "a\n"})
    commit(inner)
    git(repo, "add", "inner")
    commit(repo)
    _use_filter(inner, program)
    write(inner, {".gitattributes": "* filter=x\n", "a.txt": "b\n"})


PROGRAMS: dict[str, Callable[[Path, Path], None]] = {
    "filter": _use_filter,
    "hooks folder": _use_hooks_folder,
    "configured hook": _use_configured_hook,
    "monitor": _use_monitor,
    "submodule filter": _use_submodule_filter,
}
COMMANDS: dict[str, Callable[[Path], object]] = {
    "check": lambda repo: main(["-C", str(repo), "check"]),
    "stop hook": lambda repo: _stop(repo, "session"),
    "snapshot": lambda repo: main(["-C", str(repo), "snapshot"]),
    "snapshot of a revision": lambda repo: main(
        ["-C", str(repo), "snapshot", "--revision", "HEAD"]
    ),
}


def _stop(repo: Path, session: str) -> str:
    return run_hook("stop", "claude-code", json.dumps({"session_id": session}), {}, cwd=repo)


@POSIX
@pytest.mark.parametrize(
    ("setting", "command"), [(setting, command) for setting in PROGRAMS for command in COMMANDS]
)
def test_no_configured_program_runs(
    git_repo: GitRepo, program: Path, setting: str, command: str
) -> None:
    marker = program.parent.parent / "ran"
    repo = git_repo({"app.py": "x = 1\n"})
    PROGRAMS[setting](repo, program)
    write(repo, {"app.py": "x = 2\n", "new.py": "y = 1\n"})
    git(repo, "status")  # plain git runs it: here, or when it writes the index
    git(repo, "reset", "-q")
    if setting == "configured hook" and not marker.exists():
        pytest.skip("this git does not know the setting")
    assert marker.exists()
    marker.unlink()
    write(repo, {"app.py": "x = 3\n"})

    COMMANDS[command](repo)

    assert not marker.exists(), marker.read_text(encoding="utf-8")


@POSIX
def test_no_signature_or_text_conversion_program_runs(
    git_repo: GitRepo, program: Path, marker: Path
) -> None:
    repo = git_repo({"app.py": UNSAFE, ".gitattributes": "*.py diff=x\n"})
    git(repo, "config", "diff.x.textconv", program.as_posix())
    git(repo, "config", "gpg.program", program.as_posix())
    git(repo, "config", "log.showSignature", "true")
    tree = git(repo, "rev-parse", "HEAD^{tree}").strip()
    signature = (
        "gpgsig -----BEGIN PGP " + "SIGNATURE-----\n \n x\n -----END PGP " + "SIGNATURE-----"
    )
    who = "Test <test@example.com> 1700000000 +0000"
    signed = subprocess.run(
        ["git", "-C", str(repo), "hash-object", "-t", "commit", "-w", "--stdin"],
        input=f"tree {tree}\nauthor {who}\ncommitter {who}\n{signature}\n\nm\n",
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    git(repo, "reset", "-q", signed)
    for arguments in (("log", "-1"), ("blame", "app.py")):  # plain git runs each of them
        git(repo, *arguments)
        assert marker.exists()
        marker.unlink()

    assert main(["-C", str(repo), "analyze"]) == EXIT_OK

    assert not marker.exists(), marker.read_text(encoding="utf-8")


@POSIX
@GITLEAKS
def test_gitleaks_starts_no_text_conversion_program(
    git_repo: GitRepo, program: Path, marker: Path, capsys: Capture
) -> None:
    repo = git_repo({"app.py": "x = 1\n", ".gitattributes": "*.py diff=x\n"})
    git(repo, "config", "diff.x.textconv", program.as_posix())
    git(repo, "checkout", "-q", "-b", "feature")
    write(repo, {"app.py": "x = 2\n"})
    commit(repo)
    git(repo, "log", "-p", "main..HEAD")
    assert marker.exists()
    marker.unlink()

    _, report = _check(repo, capsys, "--models", "security")

    assert report["notes"] == []
    assert not marker.exists(), marker.read_text(encoding="utf-8")


@POSIX
def test_a_server_sees_a_program_configured_between_two_calls(
    git_repo: GitRepo, program: Path, marker: Path
) -> None:
    repo = git_repo({"app.py": "x = 1\n"})
    server = repository_server(repo)
    call = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "check_changes", "arguments": {}},
    }
    server.handle(call)
    _use_filter(repo, program)
    write(repo, {"app.py": "x = 2\n"})

    response = server.handle(call)

    assert response is not None
    assert not response["result"]["isError"]
    assert not marker.exists(), marker.read_text(encoding="utf-8")


def test_a_check_does_not_write_the_index(git_repo: GitRepo, capsys: Capture) -> None:
    repo = git_repo({"app.py": "x = 1\n"})
    os.utime(repo / "app.py", (1_000_000_000, 1_000_000_000))  # git would store the new time
    index = repo / ".git" / "index"
    before = index.read_bytes()

    _check(repo, capsys)
    main(["-C", str(repo), "snapshot"])

    assert index.read_bytes() == before
    git(repo, "diff")
    assert index.read_bytes() != before


# 3. A snapshot of a revision is written from git objects.


def _snapshot(repo: Path, *options: str) -> dict[str, Any]:
    assert main(["-C", str(repo), "snapshot", *options]) == EXIT_OK
    head = git(repo, "rev-parse", "HEAD").strip()
    data: dict[str, Any] = json.loads(
        (repo / ".open-axis" / "snapshots" / f"{head}.json").read_text(encoding="utf-8")
    )
    return data


def test_a_snapshot_of_a_revision_equals_one_of_its_checkout(git_repo: GitRepo) -> None:
    files = {"src/app.py": COMPLEX + "\n\n" + UNSAFE, "src/näme.py": "x = 1\n", "README.md": "hi\n"}
    repo = git_repo({**files, ".gitattributes": "*.md export-ignore\n"})

    checkout = _snapshot(repo)
    revision = _snapshot(repo, "--revision", "HEAD")

    assert checkout.pop("uncommitted_changes") is False
    assert revision.pop("uncommitted_changes") is False
    assert revision == checkout
    assert git(repo, "worktree", "list").count("\n") == 1


@POSIX
def test_a_snapshot_of_a_revision_works_when_a_required_filter_fails(git_repo: GitRepo) -> None:
    """Git LFS is such a filter: without the network its download fails, and so did the check
    out."""
    repo = git_repo({"src/app.py": COMPLEX, ".gitattributes": "*.py filter=x\n"})
    git(repo, "config", "filter.x.smudge", "false")
    git(repo, "config", "filter.x.required", "true")

    assert _snapshot(repo, "--revision", "HEAD")["ratings"]["maintainability"] is not None


@POSIX
def test_a_revision_is_never_written_through_its_links(git_repo: GitRepo, tmp_path: Path) -> None:
    """On a disk that ignores case, `Out` and `out/b` are a link and a file below it."""
    outside = tmp_path / "outside"
    outside.mkdir()
    repo = git_repo({"app.py": "x = 1\n"})
    link = _object(repo, str(outside))
    entries = [("120000", "Out"), ("120000", "out/b"), ("100644", "out/c.py"), ("120000", "z")]
    for mode, path in entries:
        git(repo, "update-index", "--add", "--cacheinfo", f"{mode},{link},{path}")
    git(repo, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "-m", "links")

    assert main(["-C", str(repo), "snapshot", "--revision", "HEAD"]) == EXIT_OK

    assert list(outside.iterdir()) == []


def _object(repo: Path, content: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "hash-object", "-w", "--stdin"],
        input=content,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


@POSIX
def test_a_stopped_snapshot_leaves_no_worktree(git_repo: GitRepo, tmp_path: Path) -> None:
    repo = git_repo({"app.py": "x = 1\n"})
    folder = tmp_path / "temporary"
    folder.mkdir()
    script = (
        "import os, signal, sys, time\n"
        "from open_axis.cli import cli, cli_reports\n"
        "def stopped(*_):\n"
        "    os.kill(os.getpid(), signal.SIGTERM)\n"
        "    time.sleep(30)\n"
        "cli_reports.analyse_repository = stopped\n"
        "sys.exit(cli.main(sys.argv[1:]))\n"
    )

    result = subprocess.run(
        [sys.executable, "-c", script, "-C", str(repo), "snapshot", "--revision", "HEAD"],
        env={**os.environ, "TMPDIR": str(folder)},
        check=False,
    )

    assert result.returncode in (128 + signal.SIGTERM, -signal.SIGTERM)
    assert git(repo, "worktree", "list").count("\n") == 1
    assert list(folder.iterdir()) == []


def test_a_snapshot_started_from_a_git_hook_leaves_the_index_alone(
    git_repo: GitRepo, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = git_repo({"app.py": "x = 1\n"})
    write(repo, {"staged.py": "y = 1\n"})
    git(repo, "add", "staged.py")
    monkeypatch.setenv("GIT_DIR", str(repo / ".git"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(repo / ".git" / "index"))

    status = main(["-C", str(repo), "snapshot", "--revision", "HEAD"])

    assert status == EXIT_OK
    assert "staged.py" in git(repo, "diff", "--cached", "--name-only")


# 4. No scanner that the repository ships, or chooses with a link.


@POSIX
def test_a_snapshot_of_a_revision_runs_no_scanner_of_the_repository(
    git_repo: GitRepo, program: Path, marker: Path, path_with: PathWith
) -> None:
    repo = git_repo({"app.py": "x = 1\n", "bin/gitleaks": program.read_text(encoding="utf-8")})
    (repo / "bin" / "gitleaks").chmod(0o755)
    path_with(repo / "bin")

    assert main(["-C", str(repo), "snapshot", "--revision", "HEAD"]) == EXIT_OK

    assert not marker.exists()


@POSIX
def test_a_linked_worktree_runs_no_scanner_of_the_main_one(
    git_repo: GitRepo, program: Path, marker: Path, path_with: PathWith
) -> None:
    repo = git_repo({"app.py": "x = 1\n", "bin/gitleaks": program.read_text(encoding="utf-8")})
    (repo / "bin" / "gitleaks").chmod(0o755)
    linked = marker.parent / "linked"
    git(repo, "worktree", "add", "-q", str(linked), "-b", "other")
    path_with(repo / "bin")

    assert main(["-C", str(linked), "analyze"]) == EXIT_OK

    assert not marker.exists()


@POSIX
@pytest.mark.parametrize("through", ["file", "folder", "a link outside"])
def test_a_link_in_the_repository_does_not_choose_the_scanner(
    git_repo: GitRepo, tmp_path: Path, path_with: PathWith, through: str
) -> None:
    """`gitleaks dir <folder>` with a shell for gitleaks runs the tracked file named `dir`."""
    marker = tmp_path / "ran"
    repo = git_repo({"dir": f'echo ran > "{marker}"\n'})
    shell = _script(tmp_path / "shells" / "gitleaks", 'exec /bin/sh "$@"')
    if through == "folder":
        (repo / "bin").symlink_to(shell.parent)
    else:
        (repo / "bin").mkdir()
        (repo / "bin" / "gitleaks").symlink_to(shell)
    folder = repo / "bin"
    if through == "a link outside":
        folder = tmp_path / "home"
        folder.mkdir()
        (folder / "gitleaks").symlink_to(repo / "bin" / "gitleaks")
    commit(repo)
    path_with(folder)

    assert main(["-C", str(repo), "analyze"]) == EXIT_OK

    assert not marker.exists()


@POSIX
def test_a_scanner_in_an_ignored_folder_runs(
    git_repo: GitRepo, program: Path, marker: Path, path_with: PathWith
) -> None:
    """A local virtual environment is the user's own, and may hold links."""
    repo = git_repo({"app.py": "x = 1\n", ".gitignore": ".venv/\n"})
    (repo / ".venv" / "bin").mkdir(parents=True)
    (repo / ".venv" / "bin" / "gitleaks").symlink_to(program)
    path_with(repo / ".venv" / "bin")

    assert main(["-C", str(repo), "analyze"]) == EXIT_OK

    assert marker.exists()


# 10. A secret scanner that fails is not a repository without secrets.


@POSIX
@pytest.mark.parametrize(
    "lines",
    [
        ("exit 126",),
        ('echo \'{"version": "2.1.0", "runs": []}\'', "exit 1"),
        # What gitleaks does when the git it reads from fails.
        ("echo 'ERR stderr is not empty' >&2", 'echo \'{"version": "2.1.0", "runs": []}\''),
    ],
)
def test_a_failing_gitleaks_fails_the_gate(
    git_repo: GitRepo, path_with: PathWith, capsys: Capture, lines: tuple[str, ...]
) -> None:
    repo = git_repo({"app.py": "x = 1\n"})
    write(repo, {"app.py": "x = 2\n"})
    path_with(_script(repo.parent / "tools" / "gitleaks", *lines).parent)
    options = ("--models", "security")

    status, report = _check(repo, capsys, *options)

    assert status == EXIT_OK  # advisory without `--fail-on`
    assert report["verdict"] == "failed"
    assert [verdict["status"] for verdict in report["verdicts"]] == ["unknown"]
    assert len(report["notes"]) == 1
    assert "gitleaks failed" in report["notes"][0]
    for condition in ("objectives", "critical", "low"):
        assert _check(repo, capsys, *options, "--fail-on", condition)[0] == EXIT_FAIL_ON
    assert _check(repo, capsys, *options, "--fail-on", "architecture")[0] == EXIT_OK


@POSIX
def test_the_stop_hook_says_when_gitleaks_failed(git_repo: GitRepo, path_with: PathWith) -> None:
    repo = git_repo({"app.py": "x = 1\n"})
    write(repo, {"app.py": "x = 2\n"})
    path_with(_script(repo.parent / "tools" / "gitleaks", "exit 126").parent)

    first, second = _stop(repo, "same"), _stop(repo, "same")

    assert json.loads(first) == {
        "systemMessage": "open-axis: secrets were not checked: gitleaks failed"
    }
    assert second == ""  # once per state of the change


@POSIX
def test_files_named_alike_are_never_written_over_each_other(
    git_repo: GitRepo, path_with: PathWith, monkeypatch: pytest.MonkeyPatch, capsys: Capture
) -> None:
    """A repository on a disk that tells `Key` from `key`, scanned in a temporary folder on one
    that does not; here a scanner's folder that maps both names to one place."""
    repo = git_repo({"app.py": "x = 1\n"})
    write(repo, {"one.txt": "one\n", "two.txt": "two\n"})
    path_with(_script(repo.parent / "tools" / "gitleaks", "exit 0").parent)
    place = scanners._place

    def alike(target: scanners.Target, path: str, destination: Path, *, copy: bool) -> None:
        place(target, path, destination.with_name("same.txt"), copy=copy)

    monkeypatch.setattr(scanners, "_place", alike)

    _, report = _check(repo, capsys, "--models", "security")

    assert (repo / "one.txt").read_text(encoding="utf-8") == "one\n"
    assert [verdict["status"] for verdict in report["verdicts"]] == ["unknown"]


# 12. Untidy working trees.


def test_a_nested_repository_is_not_part_of_the_change(git_repo: GitRepo, capsys: Capture) -> None:
    repo = git_repo({"app.py": "x = 1\n"})
    for name in ("empty", "committed"):
        nested = repo / name
        nested.mkdir()
        git(nested, "init", "-q")
        write(nested, {"x.py": COMPLEX})
    commit(repo / "committed")
    write(repo, {"new.py": COMPLEX})

    _, report = _check(repo, capsys)

    assert {finding["location"]["path"] for finding in report["findings"]} == {"new.py"}


def test_thousands_of_untracked_files_do_not_stop_the_check(git_repo: GitRepo) -> None:
    settings = "[agent]\nbudget_seconds = 300\n"  # a slow machine needs more than the default
    repo = git_repo({"app.py": "x = 1\n", "open-axis.toml": settings})
    folder = repo / ("d" * 60) / ("e" * 60)
    folder.mkdir(parents=True)
    for number in range(9_000):  # over a megabyte of paths, more than one command line holds
        (folder / f"{number:05d}.txt").touch()
    write(repo, {"new.py": COMPLEX})

    assert "unit complexity" in _stop(repo, "many")


def _stage_latin_1_name(repo: Path) -> None:
    """Through the index only: not every disk accepts the name."""
    blob = _object(repo, COMPLEX + "\n\n" + UNSAFE)
    entry = b"100644 " + blob.encode() + b"\tlatin\xe9.py\0"
    command = ["git", "-C", str(repo), "update-index", "-z", "--index-info"]
    subprocess.run(command, input=entry, check=True)


@POSIX
@pytest.mark.parametrize("form", ["text", "json", "markdown", "sarif", "github"])
def test_a_staged_file_whose_name_is_not_utf_8_is_checked(
    git_repo: GitRepo, tmp_path: Path, capsys: Capture, form: str
) -> None:
    repo = git_repo({"app.py": "x = 1\n"})
    _stage_latin_1_name(repo)
    options = ("--staged", "--fail-on", "low", "--format", form, "--out", str(tmp_path / "out"))

    status = main(["-C", str(repo), "check", *options])

    assert status == EXIT_FAIL_ON
    assert "latin" in capsys.readouterr().out
    assert "latin" in (tmp_path / "out" / "feedback.md").read_text(encoding="utf-8")


@POSIX
def test_a_pushed_file_whose_name_is_not_utf_8_is_checked(git_repo: GitRepo) -> None:
    repo = git_repo({"app.py": "x = 1\n"})
    base = git(repo, "rev-parse", "HEAD").strip()
    _stage_latin_1_name(repo)
    git(repo, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "-m", "n")
    head = git(repo, "rev-parse", "HEAD").strip()

    pushed = f"refs/heads/main {head} refs/heads/main {base}\n"
    output = run_hook("pre-push", "git", pushed, {}, cwd=repo)

    assert "unit complexity" in output
