"""Where the `open-axis` program starts (SPEC §12.1, §13).

It imports the rest of the command line only when this process needs it: a supervised hook only
waits here for its worker.
"""

from __future__ import annotations

import sys

from open_axis.agents import budget


def main() -> int:
    """Run the command line, or a hook in a worker process that keeps to its time budget."""
    arguments = sys.argv[1:]
    if budget.needs_worker(arguments):
        return budget.supervise(arguments)
    from open_axis.cli.cli import main as run  # noqa: PLC0415 - slow to import

    return run(arguments)
