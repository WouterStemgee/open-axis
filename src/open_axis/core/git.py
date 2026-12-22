"""Read-only git plumbing. Open Axis never fetches, checks out or writes repository state, and
runs no program a repository configures (`git_process`)."""

from __future__ import annotations

import atexit
import os
import re
import shutil
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from open_axis.core import git_process
from open_axis.core.git_process import run as _git

GitError = git_process.GitError
PartialCloneError = git_process.PartialCloneError
_BASE_CANDIDATES = ("origin/main", "origin/master", "main", "master")
BATCH_HEADER_FIELDS = 3  # "<object id> <type> <size>"
_HUNK = re.compile(rb"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", re.MULTILINE)
# Diffs must look the same whatever the git configuration and the repository's attributes say
# (`--text`: an attribute can call a source file binary). Git does not look for uncommitted
# changes inside a submodule: it would run programs that the submodule configures.
_DIFF_OPTIONS = (
    "--no-color",
    "--no-ext-diff",
    "--no-textconv",
    "--text",
    "--ignore-submodules=dirty",
    "--submodule=short",
    "-M50%",
)


class BaseRefError(ValueError):
    """The base branch named on the command line or in configuration does not exist."""


@dataclass(frozen=True)
class FileChange:
    """A file that differs between the base revision and the working side of a change."""

    status: str  # "added", "modified", "deleted" or "renamed"
    path: str
    base_path: str | None


@dataclass(frozen=True)
class Change:
    """The files of a change and their changed line ranges (SPEC §7)."""

    base_ref: str | None
    base: str | None
    files: tuple[FileChange, ...]
    lines: dict[str, set[int] | None]  # ``None`` means every line is changed
    staged: bool = False
    head: str | None = None  # a commit as the working side (pre-push), instead of the tree

    def touches(self, path: str, start: int, end: int) -> bool:
        if path not in self.lines:
            return False
        changed = self.lines[path]
        return changed is None or any(start <= line <= end for line in changed)


@dataclass(frozen=True)
class Diff:
    """How to diff the working side against the base: the index, a commit (`head`) or the
    working tree, and the environment for git."""

    staged: bool
    env: Mapping[str, str] = field(default_factory=dict)
    head: str | None = None

    def target(self, base: str) -> list[str]:
        """The revision arguments of `git diff` for this side."""
        if self.head is not None:
            return [base, self.head]
        return ["--cached", base] if self.staged else [base]


def _text(repo: Path, *args: str, env: Mapping[str, str] | None = None) -> str:
    return _git(repo, *args, env=env).decode("utf-8", "replace")


def _fields(repo: Path, *args: str, env: Mapping[str, str] | None = None) -> list[str]:
    """The NUL-separated fields of a command that prints paths. Bytes that are not UTF-8 stay
    recoverable, so git and the file system find the file again under its own name."""
    output = _git(repo, *args, env=env).decode("utf-8", "surrogateescape")
    return [field for field in output.split("\0") if field]


def repo_root(path: Path) -> Path | None:
    """Return the root of the git working tree containing ``path``, or ``None``."""
    try:
        return Path(_text(path, "rev-parse", "--show-toplevel").strip())
    except (GitError, OSError):
        return None


def rev_exists(repo: Path, rev: str) -> bool:
    """Return whether ``rev`` names a commit."""
    try:
        _git(repo, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
    except GitError:
        return False
    return True


def committed_at(repo: Path, rev: str = "HEAD") -> str | None:
    """The committer date of a revision in ISO 8601, or ``None`` without commits."""
    if not rev_exists(repo, rev):
        return None
    return _text(repo, "log", "-1", "--format=%cI", rev).strip() or None


def first_added(repo: Path, paths: tuple[str, ...], rev: str = "HEAD") -> int | None:
    """The committer time (Unix seconds) of the oldest commit in a revision's history that added
    one of `paths` (a file, or any file below a directory), or ``None`` when none did."""
    if not rev_exists(repo, rev):
        return None
    times = _text(repo, "log", "--diff-filter=A", "--format=%ct", rev, "--", *paths).split()
    return min((int(seconds) for seconds in times), default=None)


def root_commit(repo: Path, rev: str = "HEAD") -> str | None:
    """The first root commit of a revision's history (the oldest commit without parents, by
    hash order when there are several): it identifies the repository across clones."""
    if not rev_exists(repo, rev):
        return None
    roots = _text(repo, "rev-list", "--max-parents=0", rev).split()
    return min(roots) if roots else None


def line_times(repo: Path, path: str, lines: list[int]) -> dict[int, int]:
    """The committer time (Unix seconds) of the commit that last changed each line of a working
    tree file; uncommitted lines get the current time. Lines git cannot blame are left out."""
    wanted = sorted({line for line in lines if line > 0})
    if not wanted:
        return {}
    ranges = [argument for line in wanted for argument in ("-L", f"{line},{line}")]
    try:
        output = _text(repo, "blame", "--no-textconv", "--porcelain", *ranges, "--", path)
    except (GitError, OSError):
        return {}
    times: dict[int, int] = {}
    commits: dict[str, int] = {}
    current: tuple[str, int] | None = None
    for line in output.splitlines():
        header = _BLAME_HEADER.match(line)
        if header:
            current = (header.group(1), int(header.group(2)))
            if current[0] in commits:
                times[current[1]] = commits[current[0]]
        elif line.startswith("committer-time ") and current is not None:
            commits[current[0]] = int(line.split()[1])
            times[current[1]] = commits[current[0]]
    return times


_BLAME_HEADER = re.compile(r"^([0-9a-f]{40}) \d+ (\d+)")


def is_ignored(repo: Path, path: str) -> bool:
    """Whether git ignores an untracked path (tracked files are never ignored). `check-ignore`
    takes plain paths and refuses to run with literal pathspecs."""
    try:
        _git(repo, "check-ignore", "-q", "--", path, env={"GIT_LITERAL_PATHSPECS": "0"})
    except (GitError, OSError):
        return False
    return True


def forget() -> None:
    """Read again what is kept about repositories: a long-running server calls this before each
    request, since their configuration and worktrees may have changed."""
    git_process.forget()
    worktrees.cache_clear()


@cache
def worktrees(repo: Path) -> tuple[Path, ...]:
    """The root of every working tree of the repository: this one, the main one and the linked
    ones."""
    listed = _git(repo, "worktree", "list", "--porcelain").splitlines()
    prefix = b"worktree "
    others = [os.fsdecode(line[len(prefix) :]) for line in listed if line.startswith(prefix)]
    return (repo, *(Path(path) for path in others))


def head(repo: Path) -> str | None:
    """Return the commit id of ``HEAD``, or ``None`` in a repository without commits."""
    if not rev_exists(repo, "HEAD"):
        return None
    return _text(repo, "rev-parse", "HEAD^{commit}").strip()


def default_remote_branch(repo: Path) -> str | None:
    """Return the remote default branch from ``refs/remotes/origin/HEAD``, if set."""
    try:
        ref = _text(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD").strip()
    except GitError:
        return None
    return ref or None


def resolve(repo: Path, rev: str) -> str:
    """The commit a revision names; raises ``GitError`` when it names none."""
    return _text(repo, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}").strip()


def resolve_base_ref(repo: Path, configured: str | None) -> str | None:
    """Resolve the base branch (SPEC §7.1). An explicit base that does not exist is an error."""
    if configured:
        if not rev_exists(repo, configured):
            remote = f"origin/{configured}"
            option = f"--base {remote}" if rev_exists(repo, remote) else "another --base"
            raise BaseRefError(
                f"base branch not found: {configured}. Fetch it, pass {option}, or set "
                "project.base in open-axis.toml."
            )
        return configured
    remote_default = default_remote_branch(repo)
    candidates = ([remote_default] if remote_default else []) + list(_BASE_CANDIDATES)
    return next((ref for ref in candidates if rev_exists(repo, ref)), None)


def has_uncommitted_changes(repo: Path) -> bool:
    """Whether the working tree or the index differ from `HEAD`, untracked files included;
    Open Axis's own `.open-axis/` folder (snapshots, reports) does not count."""
    options = ("--untracked-files=normal", "--ignore-submodules=dirty")
    lines = _text(repo, "status", "--porcelain", *options).splitlines()
    return any(line.strip() and not _own_output(line) for line in lines)


def _own_output(line: str) -> bool:
    """Open Axis's own output: untracked files under `.open-axis/`, and its snapshots. The
    committed triage ledger and manual findings do count: they change what a snapshot says."""
    path = line[3:]
    return (line.startswith("??") and path.startswith(".open-axis/")) or path.startswith(
        ".open-axis/snapshots/"
    )


def is_shallow(repo: Path) -> bool:
    """Whether the repository is a shallow clone."""
    return _text(repo, "rev-parse", "--is-shallow-repository").strip() == "true"


def log(repo: Path, *args: str) -> str:
    """The output of `git log` with the given arguments."""
    return _text(repo, "log", *args)


def empty_tree(repo: Path) -> str:
    """The id of the empty tree in this repository's hash algorithm."""
    return _git(repo, "hash-object", "-t", "tree", "--stdin", stdin=b"").decode().strip()


def merge_base(repo: Path, ref: str, tip: str = "HEAD") -> str | None:
    """Return the merge base of ``tip`` (default ``HEAD``) and ``ref``, or ``None``."""
    if head(repo) is None:
        return None
    try:
        return _text(repo, "merge-base", tip, ref).strip() or None
    except GitError:
        return None


def list_files(repo: Path, *, staged: bool = False) -> list[str]:
    """Return tracked and untracked, non-ignored files (only the index when ``staged``)."""
    tracked = _fields(repo, "ls-files", "--cached", "-z")
    return sorted({*tracked, *([] if staged else _untracked(repo))})


def _untracked(repo: Path) -> list[str]:
    """Untracked files that git does not ignore. A folder (its name ends in a slash) is a nested
    repository: its files belong to that repository."""
    listed = _fields(repo, "ls-files", "--others", "--exclude-standard", "-z")
    return [path for path in listed if not path.endswith("/")]


def list_tree(repo: Path, rev: str) -> dict[str, int]:
    """Return the files (blobs) in a commit's tree with their sizes; submodules are left out."""
    sizes = {}
    for entry in _fields(repo, "ls-tree", "-r", "-l", "-z", rev):
        info, _, path = entry.partition("\t")
        fields = info.split()
        if path and fields[1] == "blob":
            sizes[path] = int(fields[3])
    return dict(sorted(sizes.items()))


def show_file(repo: Path, rev: str, path: str) -> bytes | None:
    """Return the content of ``path`` at ``rev`` (``""`` for the index), or ``None``."""
    try:
        return _git(repo, "cat-file", "blob", f"{rev}:{path}")
    except GitError:
        return None


def index_content(repo: Path, path: str) -> bytes | None:
    """Return the staged content of ``path``."""
    return show_file(repo, "", path)


def read_blobs(repo: Path, rev: str, paths: list[str]) -> dict[str, bytes]:
    """Read many files of one revision with a single ``git cat-file --batch`` process."""
    simple = [path for path in paths if "\n" not in path]
    blobs = _parse_batch(_batch(repo, rev, simple), simple) if simple else {}
    for path in paths:
        if "\n" in path and (content := show_file(repo, rev, path)) is not None:
            blobs[path] = content
    return blobs


def _batch(repo: Path, rev: str, paths: list[str]) -> bytes:
    request = "".join(f"{rev}:{path}\n" for path in paths).encode("utf-8", "surrogateescape")
    return _git(repo, "cat-file", "--batch", stdin=request)


def _parse_batch(output: bytes, paths: list[str]) -> dict[str, bytes]:
    blobs: dict[str, bytes] = {}
    offset = 0
    for path in paths:
        header_end = output.index(b"\n", offset)
        header = output[offset:header_end].split()
        offset = header_end + 1
        if len(header) != BATCH_HEADER_FIELDS:
            continue  # "<name> missing" or "<name> ambiguous": no payload follows
        size = int(header[2])
        if header[1] == b"blob":
            blobs[path] = output[offset : offset + size]
        offset += size + 1
    return blobs


@contextmanager
def diff_session(repo: Path, *, staged: bool) -> Iterator[Diff]:
    """Prepare diffs of the working side against a base.

    For the working tree git gets a temporary copy of the index: `git diff` refreshes the index
    it reads, and the repository's own is never touched. Untracked files are added to the copy as
    intent-to-add entries, so git detects renames to them and reports them as added.
    """
    if staged:
        yield Diff(staged=True)
        return
    directory = Path(tempfile.mkdtemp(prefix="open-axis-index-"))
    _TEMPORARY.add(directory)
    try:
        yield Diff(staged=False, env=_intent_index(repo, directory))
    finally:
        shutil.rmtree(directory, ignore_errors=True)
        _TEMPORARY.discard(directory)


# Temporary index copies still in use when the process exits, for example by a check that ran
# out of its time budget in a hook (SPEC §12.1), are removed at exit.
_TEMPORARY: set[Path] = set()


@atexit.register
def _remove_temporary() -> None:
    for directory in list(_TEMPORARY):
        shutil.rmtree(directory, ignore_errors=True)


def _intent_index(repo: Path, directory: Path) -> dict[str, str]:
    index = directory / "index"
    git_path = _text(repo, "rev-parse", "--path-format=absolute", "--git-path", "index").strip()
    if Path(git_path).is_file():
        # With its timestamp: git reads a file again when it is as new as the index, because an
        # edit in the second of a commit can leave its size and time as they were.
        shutil.copy2(git_path, index)
    env = {"GIT_INDEX_FILE": str(index)}
    untracked = _untracked(repo)
    if not untracked:
        return env
    paths = "\0".join(untracked).encode("utf-8", "surrogateescape")
    options = ("--pathspec-from-file=-", "--pathspec-file-nul")
    _git(repo, "add", "--intent-to-add", *options, env=env, stdin=paths)
    return env


def changed_files(repo: Path, base: str, diff: Diff) -> list[FileChange]:
    """List files that differ between ``base`` and the working tree (or the index)."""
    args = ["diff", "--name-status", "-z", *_DIFF_OPTIONS, *diff.target(base)]
    changes = _parse_name_status(_fields(repo, *args, env=diff.env))
    return sorted(changes, key=lambda change: change.path)


def _parse_name_status(fields: list[str]) -> list[FileChange]:
    changes: list[FileChange] = []
    index = 0
    while index < len(fields):
        code = fields[index][0]
        if code in ("R", "C"):
            base_path = fields[index + 1] if code == "R" else None
            changes.append(
                FileChange("renamed" if base_path else "added", fields[index + 2], base_path)
            )
            index += 3
            continue
        status = {"A": "added", "D": "deleted"}.get(code, "modified")
        base_path = None if status == "added" else fields[index + 1]
        changes.append(FileChange(status, fields[index + 1], base_path))
        index += 2
    return changes


def changed_lines(repo: Path, base: str, change: FileChange, diff: Diff) -> set[int] | None:
    """The added or modified lines of a changed file, and the neighbours of deleted lines.
    ``None``, every line, when the content changed and git does not say where."""
    args = ["diff", "-U0", "--inter-hunk-context=0", *_DIFF_OPTIONS, *diff.target(base)]
    paths = [change.base_path, change.path] if change.base_path else [change.path]
    output = _git(repo, *args, "--", *paths, env=diff.env)
    lines = _hunk_lines(output)
    return lines if lines or _same_content(output) else None


def _same_content(patch: bytes) -> bool:
    """Whether a patch without hunks is only a rename or a change of file mode: git names the two
    versions on an `index` line when the content differs."""
    return patch.startswith(b"diff --git ") and b"\nindex " not in patch


def _hunk_lines(patch: bytes) -> set[int]:
    lines: set[int] = set()
    for match in _HUNK.finditer(patch):
        start = int(match.group(1))
        count = int(match.group(2)) if match.group(2) is not None else 1
        # A pure deletion ("+start,0") removed lines after line ``start``: mark both neighbours.
        lines.update(range(start, start + count) if count else (start, start + 1))
    return lines


def author_identity(repo: Path) -> str:
    """The configured git author as ``Name <email>``."""
    ident = _text(repo, "var", "GIT_AUTHOR_IDENT").strip()
    name_and_email, _, _ = ident.rpartition(">")
    return f"{name_and_email}>" if name_and_email else ident
