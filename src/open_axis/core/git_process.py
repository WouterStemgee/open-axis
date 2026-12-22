"""Running git on a repository that is not trusted (SPEC §16.3, ADR 0033).

A repository's configuration can name programs that git starts by itself: hooks, a file system
monitor, content filters, a signature checker. Every git process Open Axis starts gets settings
that switch those off, never downloads missing objects, and takes no lock on the user's index.
The settings go through `GIT_CONFIG_COUNT`, which needs git 2.31.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from functools import cache
from pathlib import Path
from typing import IO, cast

_ENVIRONMENT = {
    # Git never fetches missing objects of a partial clone on Open Axis's behalf: reading a
    # revision stays local (SPEC §16.2).
    "GIT_NO_LAZY_FETCH": "1",
    # `git status` does not lock the user's index to refresh it: their own command would fail.
    "GIT_OPTIONAL_LOCKS": "0",
    "GIT_LITERAL_PATHSPECS": "1",
}
SETTINGS = (
    ("core.quotePath", "false"),
    ("color.ui", "never"),
    ("core.fsmonitor", ""),  # empty is off in every version; older ones run "false" as a program
    ("core.hooksPath", os.devnull),
    ("log.showSignature", "false"),  # `git log` would start `gpg.program`
)
# Set by git when it runs a hook: they point git at the user's index and working tree.
LOCATION = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX")
# Settings that apply per name: a content filter without commands leaves content as it is, and
# recent versions (2.54) also run hooks named in the configuration, whatever `core.hooksPath` says.
_OFF = {
    "filter": (("clean", ""), ("smudge", ""), ("process", ""), ("required", "false")),
    "hook": (("enabled", "false"),),
}
_RELEVANT = r"^(extensions\.partialclone|remote\..*\.promisor|(filter|hook)\..*)$"


class PartialCloneError(RuntimeError):
    """A partial clone that git could only read by downloading objects. Not a `GitError`, so no
    caller takes it for a missing revision."""


class GitError(RuntimeError):
    """A git command failed."""


def run(
    repo: Path, *args: str, env: Mapping[str, str] | None = None, stdin: bytes | None = None
) -> bytes:
    """The output of a git command in a repository; raises `GitError` when it fails."""
    _refuse_lazy_fetch(str(repo))
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        check=False,
        env={**environment(repo), **(env or {})},
        input=stdin,
    )
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", "replace").strip()
        raise GitError(f"git {' '.join(args)}: {message}")
    return result.stdout


@contextmanager
def reading(repo: Path, *args: str, stdin: IO[bytes]) -> Iterator[IO[bytes]]:
    """The output of a git command as a stream, for output too large to hold."""
    with subprocess.Popen(
        ["git", "-C", str(repo), *args],
        stdin=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=environment(repo),
    ) as process:
        yield cast(IO[bytes], process.stdout)


def environment(repo: Path) -> dict[str, str]:
    """The environment of a git process in a repository: nothing it configures runs."""
    return with_settings((*SETTINGS, *_programs_off(str(repo))))


def with_settings(settings: Iterable[tuple[str, str]]) -> dict[str, str]:
    """This process's environment, with git settings that win over every configuration file."""
    given = os.environ.get("GIT_CONFIG_COUNT", "")
    first = int(given) if given.isdigit() else 0
    values = {**os.environ, **_ENVIRONMENT}
    for index, (key, value) in enumerate(settings, first):
        values |= {f"GIT_CONFIG_KEY_{index}": key, f"GIT_CONFIG_VALUE_{index}": value}
        values["GIT_CONFIG_COUNT"] = str(index + 1)
    return values


def forget() -> None:
    """Read the configuration of every repository again."""
    _configuration.cache_clear()
    _refuse_lazy_fetch.cache_clear()


def _programs_off(repo: str) -> list[tuple[str, str]]:
    names = sorted({key.rpartition(".")[0] for key, _ in _configuration(repo)})
    return [
        (f"{name}.{key}", value)
        for name in names
        for key, value in _OFF.get(name.partition(".")[0], ())
    ]


@cache
def _configuration(repo: str) -> tuple[tuple[str, str], ...]:
    """The repository's settings that matter here, from every configuration file git reads."""
    output = subprocess.run(
        ["git", "-C", repo, "config", "--null", "--get-regexp", _RELEVANT],
        capture_output=True,
        check=False,
    ).stdout.decode("utf-8", "surrogateescape")
    pairs = (entry.partition("\n") for entry in output.split("\0") if entry)
    return tuple((key, value.strip()) for key, _, value in pairs)


@cache
def _refuse_lazy_fetch(repo: str) -> None:
    """In a partial clone, a git that cannot switch lazy fetching off would download missing
    objects to read them: refuse instead."""
    if _is_partial(repo) and not _can_stay_offline():
        raise PartialCloneError(
            "this is a partial clone, and this git cannot read it without downloading missing "
            "objects (git --no-lazy-fetch is not supported); upgrade git, or analyse a full clone"
        )


def _is_partial(repo: str) -> bool:
    """A partial clone: a promisor remote, `extensions.partialClone`, or promisor packs."""
    for key, value in _configuration(repo):
        if key.endswith(".promisor") and value.lower() in ("true", "yes", "on", "1"):
            return True
        if key == "extensions.partialclone" and value:
            return True
    common = subprocess.run(
        ["git", "-C", repo, "rev-parse", "--git-common-dir"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    packs = (Path(repo) / common / "objects" / "pack") if common else None
    return packs is not None and packs.is_dir() and any(packs.glob("*.promisor"))


@cache
def _can_stay_offline() -> bool:
    """Whether git supports switching lazy fetching off (`--no-lazy-fetch`, `GIT_NO_LAZY_FETCH`)."""
    probe = subprocess.run(["git", "--no-lazy-fetch", "version"], capture_output=True, check=False)
    return probe.returncode == 0
