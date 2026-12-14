"""Run the open benchmark (ADR 0006): pin, fetch and measure its repositories.

Usage (fetching needs network access; nothing of a repository is ever run):

    uv run python scripts/benchmark.py pin --cache DIR      # fill empty commits from HEAD
    uv run python scripts/benchmark.py fetch --cache DIR    # shallow clones at the pinned commits
    uv run python scripts/benchmark.py measure --cache DIR  # write benchmark/results/<name>.json

Each repository is measured with Spokeshave's default configuration, whatever configuration the
repository has, so every system is measured the same way. Results hold no timestamps or absolute
paths: measuring the same commits with the same Spokeshave version gives the same files. Then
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
from typing import Any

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


def pin(_cache: Path) -> None:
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


def fetch(cache: Path) -> None:
    """Shallow clones at the pinned commits, without submodules, LFS files or hooks."""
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


def measure(cache: Path) -> None:
    """Measure every fetched repository and write its result file."""
    RESULTS.mkdir(parents=True, exist_ok=True)
    for repository in repositories():
        clone = cache / repository["name"]
        if not _clean_at(clone, repository["commit"]):
            sys.exit(f"{repository['name']}: the clone is not the pinned commit; run `fetch`")
        result = _measure(clone, repository)
        target = RESULTS / f"{repository['name']}.json"
        target.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"{repository['name']}: {result['production_loc']} LOC")


def _measure(clone: Path, repository: dict[str, Any]) -> dict[str, object]:
    from spokeshave import __version__  # noqa: PLC0415 - the package, from this checkout
    from spokeshave.assessment.system import working_snapshot  # noqa: PLC0415
    from spokeshave.core.config import load_config  # noqa: PLC0415
    from spokeshave.core.model import load_model  # noqa: PLC0415
    from spokeshave.maintainability.calibration import measurement  # noqa: PLC0415

    exclude = json.dumps(list(repository.get("exclude", [])))
    with tempfile.TemporaryDirectory() as empty:
        # The defaults for every repository, with its own non-production folders excluded.
        config = load_config(Path(empty), environ={"SPOKESHAVE__SCOPE__EXCLUDE": exclude})
    snapshot = working_snapshot(clone, config, load_model())
    return {
        "repository": repository["name"],
        "url": repository["url"],
        "commit": repository["commit"],
        "language": repository["language"],
        "spokeshave": __version__,
        "exclude": list(repository.get("exclude", [])),
        **measurement(snapshot),
    }


COMMANDS = {"pin": pin, "fetch": fetch, "measure": measure}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=sorted(COMMANDS))
    parser.add_argument("--cache", type=Path, required=True, help="where the clones are kept")
    args = parser.parse_args()
    COMMANDS[args.command](args.cache.resolve())


if __name__ == "__main__":
    main()
