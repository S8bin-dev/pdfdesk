"""Run a tool on a background thread, so the window stays responsive.

    worker = ToolWorker(spec, inputs, output, options, overwrite=False)
    worker.progress.connect(...)      # (done, total, message); total == 0 = busy
    worker.finished.connect(...)      # ToolResult
    worker.failed.connect(...)        # the exception, ToolCancelled included
    thread = start_worker(worker)

The worker calls `runner.run_tool`, the same path as the CLI. Cancelling
follows engine decision D6: `cancel()` sets a flag, and the next progress call
raises `ToolCancelled`, which unwinds through `safe_output` so no half-written
file is left behind.

Lifetime: keep Python references to both the worker and the thread until the
thread's `finished` signal arrives, then call `thread.wait()` and drop them.
Dropping a QThread while it still runs aborts the program ("QThread: Destroyed
while thread is still running").
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot

from pdfdesk.core.errors import ToolCancelled
from pdfdesk.core.registry import ToolSpec
from pdfdesk.core.runner import run_tool


class ToolWorker(QObject):
    """One run of one tool. Signals arrive on the GUI thread (queued)."""

    progress = Signal(int, int, str)
    finished = Signal(object)          # ToolResult
    failed = Signal(object)            # Exception

    def __init__(self, spec: ToolSpec, inputs: Sequence[Path], output: Path | None,
                 options: Mapping[str, Any] | None = None, *, overwrite: bool = False) -> None:
        super().__init__()             # no parent: moveToThread needs a parentless object
        self.spec = spec
        self.inputs = list(inputs)
        self.output = output
        self.options = dict(options or {})
        self.overwrite = overwrite
        self._cancel = threading.Event()

    def cancel(self) -> None:
        """Ask the tool to stop; it does at its next progress report. Thread-safe."""
        self._cancel.set()

    def is_cancelled(self) -> bool:
        return self._cancel.is_set()

    def _report(self, done: int, total: int, message: str = "") -> None:
        if self._cancel.is_set():
            raise ToolCancelled()
        self.progress.emit(done, total, message)

    @Slot()
    def run(self) -> None:
        """Runs on the worker thread. Never raises: every outcome is a signal."""
        if self._cancel.is_set():
            self.failed.emit(ToolCancelled())
            return
        try:
            result = run_tool(self.spec, self.inputs, self.output, self.options,
                              progress=self._report, overwrite=self.overwrite)
        except Exception as exc:       # noqa: BLE001 - user errors and bugs both go to the GUI
            self.failed.emit(exc)
        else:
            self.finished.emit(result)


def start_worker(worker: ToolWorker, on_stopped: Callable[[], None] | None = None) -> QThread:
    """Move `worker` to a new thread and start it. The thread quits by itself
    after `finished` or `failed`; the caller keeps references until then.

    `on_stopped` is connected to the thread's `finished` *before* it starts (a
    fast tool could otherwise finish first). It runs on the GUI thread after
    the worker's own `finished`/`failed` have been delivered.
    """
    thread = QThread()
    if on_stopped is not None:
        thread.finished.connect(on_stopped)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    # Direct: quit() is thread-safe and runs right away on the worker thread. A
    # queued quit() would wait for the GUI event loop, and anyone calling
    # thread.wait() on the GUI thread first would then wait forever.
    direct = Qt.ConnectionType.DirectConnection
    worker.finished.connect(thread.quit, direct)
    worker.failed.connect(thread.quit, direct)
    thread.start()
    return thread
