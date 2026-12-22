"""The time budget of a hook (SPEC §12.1, ADR 0034).

`within_budget` gives up on work that takes too long, but it cannot interrupt a single call that
never lets another Python thread run, such as a regular expression that backtracks for hours. So a
hook that checks code runs in a worker process. The worker announces its budget, with the output
that says the check was skipped, and starts a timer that ends the process without needing Python.
The process that the agent started waits for the worker, passes its output on, and exits 0.

This module imports only the standard library: the waiting process must start fast.
"""

from __future__ import annotations

import faulthandler
import json
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")

# The hooks that read code or match the repository's patterns.
SUPERVISED = ("post-edit", "stop", "pre-commit", "pre-push")
TIME_BUDGET = "time budget"
GRACE = 0.5  # seconds a worker gets to stop by itself after its budget
_WORKER = "OPEN_AXIS_HOOK_WORKER"
_MARK = b"\x1eopen-axis-budget "
_TIMER_STATUS = 1  # how faulthandler ends the process


def within_budget(seconds: float, work: Callable[[], T]) -> T | None:
    """Run work in a daemon thread and give up after `seconds`; errors propagate (SPEC §12.1)."""
    box: list[T] = []
    errors: list[BaseException] = []

    def run() -> None:
        try:
            box.append(work())
        except BaseException as error:
            errors.append(error)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(seconds)
    if errors:
        raise errors[0]
    return box[0] if box else None


def needs_worker(arguments: list[str]) -> bool:
    """Whether a command line runs a hook that has to be supervised, outside a worker."""
    if _WORKER in os.environ or not sys.executable:
        return False
    return "hook" in arguments and any(event in arguments for event in SUPERVISED)


def supervise(arguments: list[str]) -> int:
    """Run a hook in a worker process and print its output, or the skipped notice it announced
    when it was ended. Returns the exit status: 0 once the worker has announced its budget."""
    # `-P` keeps the current directory, which is the analysed repository, off the import path.
    command = [sys.executable, "-P", "-m", "open_axis", *arguments]
    worker = subprocess.run(  # noqa: S603 - this program itself, never a shell
        command, stdout=subprocess.PIPE, env={**os.environ, _WORKER: "1"}, check=False
    )
    first, _, output = worker.stdout.partition(b"\n")
    if not first.startswith(_MARK):
        _write(worker.stdout)
        return max(worker.returncode, 0)
    _write(output if worker.returncode == 0 else _skipped(first, worker.returncode))
    return 0


def _skipped(announcement: bytes, status: int) -> bytes:
    notice = str(json.loads(announcement.removeprefix(_MARK)))
    if status != _TIMER_STATUS:
        notice = notice.replace(TIME_BUDGET, f"the check ended with status {status}")
    return notice.encode()


def _write(output: bytes) -> None:
    sys.stdout.buffer.write(output)
    sys.stdout.buffer.flush()


def announce(seconds: float, skipped: str) -> None:
    """In a worker: tell the waiting process what to print when the check does not finish, and
    start the timer that ends this process. Elsewhere it does nothing."""
    if os.environ.pop(_WORKER, None) is None:
        return
    sys.stdout.write(f"{_MARK.decode()}{json.dumps(skipped)}\n")
    sys.stdout.flush()
    # The timer runs outside the interpreter, so a call that blocks Python cannot hold it up.
    # Its thread dump goes nowhere, to a file that stays open as long as the process.
    descriptor = os.open(os.devnull, os.O_WRONLY)
    faulthandler.dump_traceback_later(seconds + GRACE, exit=True, file=descriptor)
