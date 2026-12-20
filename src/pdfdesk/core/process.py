"""Running a tool in a child process: the child's side (no Qt).

Why: PyMuPDF and similar C libraries keep Python's GIL while they render or
save. A tool on a *thread* would then starve the GUI thread for seconds. In
its own process the tool has its own GIL, and the window stays responsive.

The GUI (`gui/worker.py`) starts `child_main` in a "spawn" process and reads
messages from `conn`, in this order:

    ("progress", done, total, message)      zero or more
    ("result", ToolResult)                  or
    ("error", exception)                    a PdfDeskError (ToolCancelled
                                            included), or ToolCrashed for a bug

Cancelling follows engine decision D6: the parent sets `cancel`, and the next
progress report raises ToolCancelled, which unwinds through `safe_output`.
"""

from __future__ import annotations

import os
import traceback
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pdfdesk.core.errors import PdfDeskError, ToolCancelled
from pdfdesk.core.registry import ToolSpec
from pdfdesk.core.runner import run_tool


class ToolCrashed(Exception):
    """A bug inside a tool that ran in another process. The original exception
    may not be picklable, so it travels as its type name, message and the
    formatted traceback."""

    def __init__(self, type_name: str, message: str, traceback_text: str = "") -> None:
        super().__init__(type_name, message, traceback_text)
        self.type_name = type_name
        self.message = message
        self.traceback_text = traceback_text

    def __str__(self) -> str:
        return self.message

    @classmethod
    def from_exception(cls, exc: BaseException) -> ToolCrashed:
        return cls(type(exc).__name__, str(exc), "".join(traceback.format_exception(exc)))


def child_main(conn: Any, cancel: Any, spec: ToolSpec, inputs: Sequence[Path],
               output: Path | None, options: Mapping[str, Any], overwrite: bool) -> None:
    """Entry point of the child process. `conn` is the sending end of a Pipe,
    `cancel` a multiprocessing Event. Always ends by sending one final message,
    unless the process itself dies (the parent then sees the pipe close)."""
    parent = os.getppid()

    def report(done: int, total: int, message: str = "") -> None:
        # Also stop if the GUI went away (we were re-parented).
        if cancel.is_set() or os.getppid() != parent:
            raise ToolCancelled()
        conn.send(("progress", done, total, message))

    try:
        result = run_tool(spec, inputs, output, options, progress=report, overwrite=overwrite)
    except PdfDeskError as exc:
        final = ("error", exc)
    except KeyboardInterrupt:               # Ctrl+C in the terminal that started the GUI
        final = ("error", ToolCancelled())
    except Exception as exc:                # noqa: BLE001 - a bug: report it, don't die
        final = ("error", ToolCrashed.from_exception(exc))
    else:
        final = ("result", result)

    try:
        conn.send(final)
    except Exception as exc:                # noqa: BLE001 - e.g. an attribute that won't pickle
        conn.send(("error", ToolCrashed.from_exception(exc)))
    finally:
        conn.close()
