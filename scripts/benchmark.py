"""Run the open benchmark (ADR 0006): pin, fetch and measure its repositories.

Usage (fetching needs network access; nothing of a repository is ever run):

    uv run python scripts/benchmark.py pin --cache DIR      # fill empty commits from HEAD
    uv run python scripts/benchmark.py fetch --cache DIR    # shallow clones at the pinned commits
    # write benchmark/results/<model>/<repository>.json, the results a model is calibrated from
    uv run python scripts/benchmark.py measure --cache DIR --name MODEL

Each repository is measured with Open Axis's default configuration, whatever configuration the
repository has, so every system is measured the same way. Results hold no timestamps or absolute
paths: measuring the same commits with the same Open Axis version gives the same files. Then
`scripts/calibrate.py` derives a model from the results.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from open_axis.core.config import Config
    from open_axis.maintainability.analysis import Snapshot

ROOT = Path(__file__).resolve().parent.parent
LIST = ROOT / "benchmark" / "repositories.toml"
RESULTS = ROOT / "benchmark" / "results"
GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1"}


def repositories() -> list[dict[str, Any]]:  # Any: TOML values
    return list(tomllib.loads(LIST.read_text(encoding="utf-8"))["repository"])


def _git(*args: str, cwd: Path | None = None) -> str:
    result = subprocess.run(  # noqa: S603 - git with fixed arguments
        ["git", "-c", "protocol.file.allow=never", *args],  # noqa: S607
        cwd=cwd,
        env={**os.environ, **GIT_ENV},
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def pin(_args: argparse.Namespace) -> None:
    """Fill in empty commits with the current head of each repository's default branch."""
    text = LIST.read_text(encoding="utf-8")
    for repository in repositories():
        if repository["commit"]:
            continue
        head = _git("ls-remote", repository["url"], "HEAD").split()[0]
        block = re.compile(
            rf'(name = "{re.escape(repository["name"])}"\n(?:[^\n]*\n)*?commit = )""'
        )
        text = block.sub(rf'\g<1>"{head}"', text, count=1)
        print(f"{repository['name']}: {head}")
    LIST.write_text(text, encoding="utf-8")


def fetch(args: argparse.Namespace) -> None:
    """Shallow clones at the pinned commits, without submodules, LFS files or hooks."""
    cache = args.cache.resolve()
    for repository in repositories():
        target = cache / repository["name"]
        commit = repository["commit"]
        if not commit:
            sys.exit(f"{repository['name']}: no pinned commit; run `pin` first")
        if (target / ".git").is_dir() and _clean_at(target, commit):
            continue
        target.mkdir(parents=True, exist_ok=True)
        _git("init", "--quiet", cwd=target)
        _git("fetch", "--quiet", "--depth", "1", repository["url"], commit, cwd=target)
        _git(
            "-c",
            "advice.detachedHead=false",
            "checkout",
            "--force",
            "--quiet",
            "FETCH_HEAD",
            cwd=target,
        )
        _git("clean", "-ffdxq", cwd=target)
        print(f"{repository['name']}: {commit[:12]}")


def _clean_at(clone: Path, commit: str) -> bool:
    """Whether a clone is at the commit with nothing changed or added."""
    head = _git("rev-parse", "HEAD", cwd=clone).strip()
    return head == commit and not _git("status", "--porcelain", "--ignored", cwd=clone).strip()


def measure(args: argparse.Namespace) -> None:
    """Measure every fetched repository and write its result file."""
    if not args.name:
        sys.exit("measure needs --name, the model the results are for")
    results = RESULTS / args.name
    results.mkdir(parents=True, exist_ok=True)
    for repository in repositories():
        clone = pinned_clone(args.cache.resolve(), repository)
        result = _measure(clone, repository)
        target = results / f"{repository['name']}.json"
        target.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"{repository['name']}: {result['production_loc']} LOC")


def pinned_clone(cache: Path, repository: dict[str, Any]) -> Path:
    """The clone of a repository, which must be at the pinned commit."""
    clone = cache / repository["name"]
    if not _clean_at(clone, repository["commit"]):
        sys.exit(f"{repository['name']}: the clone is not the pinned commit; run `fetch`")
    return clone


def _config(repository: dict[str, Any]) -> Config:
    """The defaults for every repository, with its own non-production folders excluded."""
    from open_axis.core.config import load_config  # noqa: PLC0415 - from this checkout

    exclude = json.dumps(list(repository.get("exclude", [])))
    with tempfile.TemporaryDirectory() as empty:
        return load_config(Path(empty), environ={"OPEN_AXIS__SCOPE__EXCLUDE": exclude})


def snapshot(clone: Path, repository: dict[str, Any], model: str | None = None) -> Snapshot:
    """A clone as Open Axis's defaults see it, rated with a model (default: the default one)."""
    from open_axis.assessment.system import working_snapshot  # noqa: PLC0415 - this checkout
    from open_axis.core.model import DEFAULT_MODEL, load_model  # noqa: PLC0415

    return working_snapshot(clone, _config(repository), load_model(model or DEFAULT_MODEL))


def _measure(clone: Path, repository: dict[str, Any]) -> dict[str, object]:
    from open_axis import __version__  # noqa: PLC0415 - the package, from this checkout
    from open_axis.maintainability.calibration import measurement  # noqa: PLC0415

    return {
        "repository": repository["name"],
        "url": repository["url"],
        "commit": repository["commit"],
        "language": repository["language"],
        "open-axis": __version__,
        "exclude": list(repository.get("exclude", [])),
        **measurement(snapshot(clone, repository)),
    }


COMMANDS = {"pin": pin, "fetch": fetch, "measure": measure}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=sorted(COMMANDS))
    parser.add_argument("--cache", type=Path, required=True, help="where the clones are kept")
    parser.add_argument("--name", help="measure: the model the results are for")
    args = parser.parse_args()
    COMMANDS[args.command](args)


if __name__ == "__main__":
    main()
