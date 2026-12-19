"""Progress reporting and cancellation.

A tool receives `progress(done, total, message)` and calls it at least once per
page or file. `total == 0` means "busy" (no percentage known).

Cancelling = the callback raises `ToolCancelled`. The exception unwinds through
`atomic_output`, which deletes the half-written file, so tools need no extra
cancel parameter.
"""

from __future__ import annotations

from collections.abc import Callable

ProgressFn = Callable[[int, int, str], None]


def noop_progress(done: int, total: int, message: str = "") -> None:
    """The default callback: does nothing. Tools start with `progress = progress or noop_progress`."""
