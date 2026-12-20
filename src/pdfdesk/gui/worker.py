"""Run a tool in a child process, so the window stays responsive.

    worker = ToolWorker(spec, inputs, output, options, overwrite=False)
    worker.progress.connect(...)      # (done, total, message); total == 0 = busy
    worker.finished.connect(...)      # ToolResult
    worker.failed.connect(...)        # the exception, ToolCancelled included
    thread = start_worker(worker)

Two layers:
- The tool runs in a "spawn" child process (`core/process.child_main`), which
  calls `runner.run_tool`, the same path as the CLI. A process, not a thread:
  PyMuPDF keeps Python's GIL while it renders and saves, which starved the GUI
  thread for seconds when the tool ran on a thread.
- A QThread in the GUI process starts the child and waits on the pipe for its
  messages (waiting releases the GIL), turning them into Qt signals.

Cancelling follows engine decision D6: `cancel()` sets an Event the child
checks at its next progress report, which raises `ToolCancelled` there and
unwinds through `safe_output`, so no half-written file is left behind.

A bug in the tool arrives as `ToolCrashed` (type name, message, traceback
text); so does a child that dies without reporting (e.g. a crash in C code).
Tool functions must be importable (module-level), since the spec is pickled.

Lifetime: keep Python references to both the worker and the thread until the
thread's `finished` signal arrives, then call `thread.wait()` and drop them.
Dropping a QThread while it still runs aborts the program ("QThread: Destroyed
while thread is still running").
"""

from __future__ import annotations

import multiprocessing
import threading
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot

from pdfdesk.core.errors import ToolCancelled
from pdfdesk.core.process import ToolCrashed, child_main
from pdfdesk.core.registry import ToolSpec

# "spawn": a fresh interpreter. Forking a process that runs Qt threads can deadlock.
_MP = multiprocessing.get_context("spawn")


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
        self._cancel = threading.Event()        # seen by this process
        self._child_cancel = _MP.Event()        # seen by the child

    def cancel(self) -> None:
        """Ask the tool to stop; it does at its next progress report. Thread-safe."""
        self._cancel.set()
        self._child_cancel.set()

    def is_cancelled(self) -> bool:
        return self._cancel.is_set()

    @Slot()
    def run(self) -> None:
        """Runs on the worker thread. Never raises: every outcome is a signal."""
        if self._cancel.is_set():
            self.failed.emit(ToolCancelled())
            return
        try:
            outcome = self._run_child()
        except Exception as exc:       # noqa: BLE001 - e.g. the spec won't pickle: a bug
            outcome = ("error", ToolCrashed.from_exception(exc))
        kind, value = outcome
        if kind == "result":
            self.finished.emit(value)
        else:
            self.failed.emit(value)

    def _run_child(self) -> tuple[str, Any]:
        """Start the child, relay its progress, return its final message."""
        receiver, sender = _MP.Pipe(duplex=False)
        child = _MP.Process(
            target=child_main, name=f"pdfdesk-{self.spec.id}",
            args=(sender, self._child_cancel, self.spec, self.inputs, self.output,
                  self.options, self.overwrite))
        try:
            child.start()
        except BaseException:
            receiver.close()
            raise
        finally:
            sender.close()             # only the child writes; EOF once it's gone
        try:
            while True:
                message = receiver.recv()                # blocks without holding the GIL
                if message[0] != "progress":
                    return message
                self.progress.emit(*message[1:])
        except EOFError:               # the child died without a final message
            child.join()
            return ("error", ToolCrashed(
                "ProcessExit",
                f"The tool stopped unexpectedly (exit code {child.exitcode}).",
            ))
        finally:
            receiver.close()
            child.join()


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
