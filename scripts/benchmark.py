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

ROOT = Path(__file__).resolve().parent.parent
LIST = ROOT / "benchmark" / "repositories.toml"
RESULTS = ROOT / "benchmark" / "results"
GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1"}


def repositories() -> list[dict[str, str]]:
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
        if (target / ".git").is_dir() and _git("rev-parse", "HEAD", cwd=target).strip() == commit:
            continue
        target.mkdir(parents=True, exist_ok=True)
        _git("init", "--quiet", cwd=target)
        _git("fetch", "--quiet", "--depth", "1", repository["url"], commit, cwd=target)
        _git("-c", "advice.detachedHead=false", "checkout", "--quiet", "FETCH_HEAD", cwd=target)
        print(f"{repository['name']}: {commit[:12]}")


def measure(cache: Path) -> None:
    """Measure every fetched repository and write its result file."""
    RESULTS.mkdir(parents=True, exist_ok=True)
    for repository in repositories():
        result = _measure(cache / repository["name"], repository)
        target = RESULTS / f"{repository['name']}.json"
        target.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"{repository['name']}: {result['production_loc']} LOC")


def _measure(clone: Path, repository: dict[str, str]) -> dict[str, object]:
    from spokeshave import __version__  # noqa: PLC0415 - the package, from this checkout
    from spokeshave.calibration import measurement  # noqa: PLC0415
    from spokeshave.config import load_config  # noqa: PLC0415
    from spokeshave.model import load_model  # noqa: PLC0415
    from spokeshave.system import working_snapshot  # noqa: PLC0415

    with tempfile.TemporaryDirectory() as empty:
        config = load_config(Path(empty), environ={})  # the defaults, for every repository
    snapshot = working_snapshot(clone, config, load_model())
    return {
        "repository": repository["name"],
        "url": repository["url"],
        "commit": repository["commit"],
        "language": repository["language"],
        "spokeshave": __version__,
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
