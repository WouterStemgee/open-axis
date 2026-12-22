"""History for a scanner that starts git itself (SPEC §9.3.1, §16.3, ADR 0033)."""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from open_axis.core.git_process import LOCATION, SETTINGS, run, with_settings

_CONFIG = b"""[core]
\trepositoryformatversion = 1
\tbare = true
[extensions]
\tobjectFormat = %s
"""


@contextmanager
def isolated_history(repo: Path) -> Iterator[Path]:
    """A temporary bare repository with the objects of this one and nothing else: no
    configuration, hooks or attributes. A program that reads history through git sees all of it
    there, and runs nothing; start it with `history_environment`. Revisions are named by commit
    id: the view has no references."""
    asked = ("--git-path", "objects", "--git-path", "shallow", "--show-object-format")
    answer = run(repo, "rev-parse", "--path-format=absolute", *asked)
    objects, shallow, object_format = answer.splitlines()
    with tempfile.TemporaryDirectory(prefix="open-axis-history-") as folder:
        view = Path(folder) / "history.git"
        for directory in ("objects/info", "refs"):
            (view / directory).mkdir(parents=True)
        (view / "HEAD").write_bytes(b"ref: refs/heads/none\n")
        (view / "config").write_bytes(_CONFIG % object_format)
        (view / "objects" / "info" / "alternates").write_bytes(objects + b"\n")
        if (boundary := Path(os.fsdecode(shallow))).is_file():
            shutil.copyfile(boundary, view / "shallow")
        yield view


def history_environment(view: Path) -> dict[str, str]:
    """The environment for a program that runs git on an isolated history: the attributes in the
    user's own configuration do not apply either."""
    values = with_settings((*SETTINGS, ("core.attributesFile", os.devnull)))
    values = {name: value for name, value in values.items() if name not in LOCATION}
    return {**values, "GIT_DIR": str(view), "GIT_ATTR_NOSYSTEM": "1"}
