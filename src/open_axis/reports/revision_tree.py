"""The files of a revision in a temporary worktree, written from git objects (SPEC §16.3,
ADR 0033)."""

from __future__ import annotations

import os
import signal
import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from types import FrameType
from typing import IO, NoReturn

from open_axis.core import git
from open_axis.core.git_process import LOCATION, GitError, reading, run

_LINK = b"120000"
_FILE_MODES = (b"100644", b"100755", _LINK)


@contextmanager
def temporary_worktree(repo: Path, rev: str) -> Iterator[Path]:
    """The files of a revision in a temporary folder, removed afterwards, also when the process
    is told to stop. It is a worktree of the repository, so blame and the log work in it, but git
    does not check it out: a checkout runs content filters, which may use the network."""
    if not git.rev_exists(repo, rev):
        raise GitError(f"not a revision: {rev}")
    with (
        _exit_on_termination(),
        _without_location(),
        tempfile.TemporaryDirectory(prefix="open-axis-revision-") as folder,
    ):
        tree = Path(folder) / "tree"
        try:
            run(repo, "worktree", "add", "--quiet", "--no-checkout", "--detach", str(tree), rev)
            _write_files(tree)
            yield tree
        finally:
            # Twice: also a worktree git was still making. When it never made one, this fails.
            with suppress(GitError):
                run(repo, "worktree", "remove", "--force", "--force", str(tree))


@contextmanager
def _exit_on_termination() -> Iterator[None]:
    """Turn a request to stop into an exit that cleans up; Python's default is to die at once."""
    replaced = _stop_signals()
    for number in replaced:
        signal.signal(number, _exit)
    try:
        yield
    finally:
        for number in replaced:
            signal.signal(number, signal.SIG_DFL)


def _stop_signals() -> list[signal.Signals]:
    """The signals that ask a process to stop and that nobody handles or ignores; only the main
    thread may handle them."""
    if threading.current_thread() is not threading.main_thread():
        return []
    asking = [item for item in signal.Signals if item.name in ("SIGTERM", "SIGHUP")]
    return [item for item in asking if signal.getsignal(item) == signal.SIG_DFL]


def _exit(number: int, _frame: FrameType | None) -> NoReturn:
    raise SystemExit(128 + number)


@contextmanager
def _without_location() -> Iterator[None]:
    saved = {name: os.environ.pop(name) for name in LOCATION if name in os.environ}
    try:
        yield
    finally:
        os.environ.update(saved)


@dataclass(frozen=True)
class _Entry:
    mode: bytes
    blob: bytes
    path: str


def _write_files(tree: Path) -> None:
    """Fill the index from the revision, which makes git refuse paths outside the tree, and write
    each file as git stores it. Links come last and nothing is written over an existing file, so
    no write follows a link, not even where a disk ignores the case of names."""
    run(tree, "read-tree", "HEAD")
    files = sorted(_files(tree), key=lambda entry: entry.mode == _LINK)
    try:
        for entry in files:
            (tree / entry.path).parent.mkdir(parents=True, exist_ok=True)
        for entry, content in _contents(tree, files):
            _write(tree / entry.path, content, link=entry.mode == _LINK)
    except OSError as error:
        raise GitError(f"cannot write the files of the revision: {error}") from error


def _files(tree: Path) -> list[_Entry]:
    """The files and links in the index; submodules have no content here."""
    listed = run(tree, "ls-files", "--stage", "-z").split(b"\0")
    return [entry for entry in map(_entry, filter(None, listed)) if entry.mode in _FILE_MODES]


def _entry(line: bytes) -> _Entry:
    info, _, path = line.partition(b"\t")
    mode, blob, _ = info.split()
    return _Entry(mode, blob, os.fsdecode(path))


def _contents(tree: Path, entries: list[_Entry]) -> Iterator[tuple[_Entry, bytes]]:
    """Each entry's content from one git process, one at a time."""
    with tempfile.TemporaryFile() as request:
        request.write(b"".join(entry.blob + b"\n" for entry in entries))
        request.seek(0)
        with reading(tree, "cat-file", "--batch", stdin=request) as blobs:
            for entry in entries:
                yield entry, _next_blob(blobs)


def _next_blob(stream: IO[bytes]) -> bytes:
    header = stream.readline().split()
    if len(header) != git.BATCH_HEADER_FIELDS:  # "<id> missing"
        raise GitError("the revision has files whose content is not in this clone")
    content = stream.read(int(header[2]))
    stream.read(1)  # the line end after it
    return content


def _write(destination: Path, content: bytes, *, link: bool) -> None:
    with suppress(FileExistsError):  # names that this disk cannot tell apart: the first stays
        if link:
            try:
                destination.symlink_to(os.fsdecode(content))
            except FileExistsError:
                raise
            except (OSError, ValueError):  # not a usable link here: a file, as git does
                pass
            else:
                return
        with destination.open("xb") as handle:
            handle.write(content)
