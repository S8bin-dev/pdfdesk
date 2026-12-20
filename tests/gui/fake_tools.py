"""Tool functions for GUI tests.

The GUI runs tools in a "spawn" child process, which receives the ToolSpec by
pickle, so a tool function must be importable by name: no lambdas or closures.
Anything a test needs to control or observe goes through files (`release`,
`marker`), bound with functools.partial. No pytest or Qt imports here, so the
child process starts quickly.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from pdfdesk.core.files import safe_output

TIMEOUT_S = 10


def returns_output(src, output, *, progress=None):
    """Does nothing; claims success."""
    return output


def writes_in_steps(src, output, *, progress):
    """Three progress steps, writing through safe_output."""
    with safe_output(output) as tmp:
        for i in range(3):
            tmp.write_text(f"step {i}")
            progress(i + 1, 3, f"Step {i + 1} of 3")
    return output


def writes_pid(src, output, *, progress):
    """Writes the process id it ran in."""
    output.write_text(str(os.getpid()))
    return output


def boom(src, output, *, progress):
    raise RuntimeError("kaboom")


def dies(src, output, *, progress):
    """The process ends abruptly, as if C code had crashed."""
    os._exit(3)


def touches(marker: Path, src, output, *, progress):
    """Leaves `marker` behind if it ever runs."""
    marker.touch()
    output.write_bytes(b"%PDF-")
    return output


def waits_for(release: Path, src, output, *, progress):
    """Reports "Half way" (1 of 2) every 10 ms until `release` exists, then
    finishes. Like a real tool it reports often, so Cancel stops it any time.
    Writes through safe_output, so a cancelled run leaves nothing."""
    deadline = time.monotonic() + TIMEOUT_S
    with safe_output(output) as tmp:
        tmp.write_text("half")
        while not release.exists():
            progress(1, 2, "Half way")       # raises ToolCancelled once cancelled
            assert time.monotonic() < deadline, "slow tool was never released"
            time.sleep(0.01)
        progress(2, 2, "Done")
        tmp.write_bytes(b"%PDF-1.7\n")
    return output


class FileEvent:
    """A cross-process 'event': set() creates the file."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def set(self) -> None:
        self.path.touch()

    def is_set(self) -> bool:
        return self.path.exists()
