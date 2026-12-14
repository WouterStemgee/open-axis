"""Git history for the process properties of the architecture model (SPEC §9.2.5).

Author identities (after `.mailmap`) are reduced to opaque keys in memory and never written to any
output, unless a caller asks for them (`--show-authors`) for the output of that one run. A shallow
clone has no reliable history: its boundary commit appears to add every file, so
process properties are then `not measured`.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from spokeshave.core import git

DAYS_PER_MONTH = 30.4375
_AUTHOR = "\x01"
_NAME = "\x02"
_NUMSTAT_FIELDS = 3


@dataclass(frozen=True)
class Commit:
    """A non-merge commit: an opaque author key and the changed lines per file."""

    author: str
    files: dict[str, int]


def commits(
    repo: Path, months: int, identities: dict[str, str] | None = None
) -> list[Commit] | None:
    """Non-merge commits of the `months` before the committer date of `HEAD`, or ``None`` when
    the history cannot be measured (no commits, or a shallow clone). With `identities`, the
    author behind each key is filled in (`Name <email>`)."""
    head = git.head(repo)
    if head is None or git.is_shallow(repo):
        return None
    stamp = int(git.log(repo, "-1", "--format=%ct", head).strip())
    since = datetime.fromtimestamp(stamp, UTC) - timedelta(days=months * DAYS_PER_MONTH)
    output = git.log(
        repo,
        "--no-merges",
        "-M",
        "-z",
        f"--since={since.isoformat()}",
        f"--format={_AUTHOR}%aE{_NAME}%aN",
        "--numstat",
        head,
    )
    return parse(output, identities)


def parse(output: str, identities: dict[str, str] | None = None) -> list[Commit]:
    """Parse `git log -z -M --numstat --format=<marker>%aE[<marker>%aN]` output, newest commit
    first. A moved file's lines count for the path it has now, in the commits before the move too.
    Only changed lines count, so a pure move touches no file."""
    log = _Log(identities)
    tokens = output.split("\0")
    index = 0
    while index < len(tokens):
        index = log.read(tokens, index)
    return log.commits


@dataclass
class _Log:
    """The commits read so far, newest first, and where moved files went."""

    identities: dict[str, str] | None
    commits: list[Commit] = field(default_factory=list)
    moved: dict[str, str] = field(default_factory=dict)  # a path -> the path it has now
    moving: dict[str, str] = field(default_factory=dict)  # the moves of the current commit

    def read(self, tokens: list[str], index: int) -> int:
        """Read the token at `index`; return the index of the next unread token."""
        token = tokens[index].lstrip("\n")
        if token.startswith(_AUTHOR):
            self._start(token[1:])
            return index + 1
        numstat = _numstat(token)
        if numstat is None:
            return index + 1
        lines, path = numstat
        if path:
            self._count(path, lines)
            return index + 1
        self._move([*tokens[index + 1 : index + 3], "", ""][:2], lines)  # both paths follow
        return index + 3

    def _start(self, author: str) -> None:
        self.moved.update(self.moving)  # older commits see this commit's moves
        self.moving = {}
        self.commits.append(Commit(_author(author, self.identities), {}))

    def _move(self, paths: list[str], lines: int) -> None:
        old, new = paths
        if old and new:
            self.moving[old] = self.moved.get(new, new)
        self._count(new, lines)

    def _count(self, path: str, lines: int) -> None:
        path = self.moved.get(path, path)
        if path and lines and self.commits:  # a pure move changes no lines and touches nothing
            files = self.commits[-1].files
            files[path] = files.get(path, 0) + lines


def _numstat(token: str) -> tuple[int, str] | None:
    """The changed lines and the path of a numstat line (no path for a move), or ``None`` for
    anything else: an empty token or a binary file ("-\t-\t...")."""
    fields = token.split("\t", 2)
    if len(fields) != _NUMSTAT_FIELDS or not (fields[0].isdigit() and fields[1].isdigit()):
        return None
    return int(fields[0]) + int(fields[1]), fields[2]


def _author(token: str, identities: dict[str, str] | None) -> str:
    """The opaque key of a commit's author; with `identities`, also who it is."""
    email, _, name = token.partition(_NAME)
    key = _key(email)
    if identities is not None:
        identities.setdefault(key, f"{name.strip()} <{email.strip()}>".strip())
    return key


def _key(email: str) -> str:
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()[:16]
