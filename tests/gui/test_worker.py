"""ToolWorker: running a tool in a child process, with progress and Cancel.

Tool functions come from fake_tools.py: the child gets the spec by pickle, so
they must be importable, and tests talk to them through files.
"""

import dataclasses
import functools
import os
import threading

import pytest

pytest.importorskip("pytestqt")

from pdfdesk.core.errors import InputError, ToolCancelled  # noqa: E402
from pdfdesk.core.process import ToolCrashed  # noqa: E402
from pdfdesk.core.runner import ToolResult  # noqa: E402
from pdfdesk.gui.worker import ToolWorker, start_worker  # noqa: E402
from tests.gui import fake_tools  # noqa: E402

TIMEOUT = 10_000          # ms; generous, the runs themselves take well under a second


@pytest.fixture
def start(qtbot):
    """start(worker) -> thread; the test always waits for the thread to stop."""
    threads = []

    def _start(worker):
        thread = start_worker(worker)
        threads.append(thread)
        return thread

    yield _start
    for thread in threads:
        assert thread.wait(TIMEOUT), "worker thread didn't stop"


def tool_with(make_tool, func):
    return dataclasses.replace(make_tool("fake", "Fake", "Edit"), func=func)


def test_success_reports_progress_then_the_result(qtbot, start, make_tool, sample_pdf, tmp_path):
    out = tmp_path / "out.pdf"
    worker = ToolWorker(tool_with(make_tool, fake_tools.writes_in_steps), [sample_pdf], out)
    steps = []
    worker.progress.connect(lambda *args: steps.append(args))
    with qtbot.waitSignal(worker.finished, timeout=TIMEOUT) as blocker:
        thread = start(worker)
    result = blocker.args[0]
    assert isinstance(result, ToolResult)
    assert result.outputs == [out]
    assert out.read_text() == "step 2"
    assert thread.wait(TIMEOUT)                  # quits by itself after finishing
    qtbot.waitUntil(lambda: len(steps) == 3)     # queued signals may trail a little
    assert steps == [(1, 3, "Step 1 of 3"), (2, 3, "Step 2 of 3"), (3, 3, "Step 3 of 3")]


def test_runs_in_another_process(qtbot, start, make_tool, sample_pdf, tmp_path):
    out = tmp_path / "out.pdf"
    worker = ToolWorker(tool_with(make_tool, fake_tools.writes_pid), [sample_pdf], out)
    with qtbot.waitSignal(worker.finished, timeout=TIMEOUT):
        start(worker)
    assert int(out.read_text()) != os.getpid()


def test_thread_stops_without_the_gui_event_loop(start, make_tool, sample_pdf, tmp_path):
    """Regression: quit() used to be queued to the GUI thread, so waiting for the
    thread on the GUI thread (without processing events) hung forever."""
    worker = ToolWorker(tool_with(make_tool, fake_tools.writes_in_steps), [sample_pdf],
                        tmp_path / "out.pdf")
    thread = start(worker)
    assert thread.wait(TIMEOUT)


def test_on_stopped_comes_after_the_result(qtbot, make_tool, sample_pdf, tmp_path):
    events, stopped_on = [], []
    worker = ToolWorker(tool_with(make_tool, fake_tools.writes_in_steps), [sample_pdf],
                        tmp_path / "out.pdf")
    worker.finished.connect(lambda result: events.append("finished"))

    def on_stopped():
        events.append("stopped")
        stopped_on.append(threading.current_thread())

    thread = start_worker(worker, on_stopped=on_stopped)
    qtbot.waitUntil(lambda: "stopped" in events, timeout=TIMEOUT)
    assert thread.wait(TIMEOUT)
    assert events == ["finished", "stopped"]
    assert stopped_on == [threading.main_thread()]       # the GUI thread


def test_user_error_arrives_as_failed(qtbot, start, make_tool, tmp_path):
    missing = tmp_path / "missing.pdf"            # run_tool's input check fails (in the child)
    worker = ToolWorker(tool_with(make_tool, fake_tools.writes_in_steps), [missing],
                        tmp_path / "out.pdf")
    with qtbot.waitSignal(worker.failed, timeout=TIMEOUT) as blocker:
        start(worker)
    error = blocker.args[0]
    assert isinstance(error, InputError)
    assert error.message == f"File not found: {missing}"


def test_bug_arrives_as_tool_crashed_with_its_traceback(qtbot, start, make_tool, sample_pdf,
                                                       tmp_path):
    worker = ToolWorker(tool_with(make_tool, fake_tools.boom), [sample_pdf], tmp_path / "out.pdf")
    with qtbot.waitSignal(worker.failed, timeout=TIMEOUT) as blocker:
        start(worker)
    error = blocker.args[0]
    assert isinstance(error, ToolCrashed)
    assert (error.type_name, error.message) == ("RuntimeError", "kaboom")
    assert "fake_tools.py" in error.traceback_text and "in boom" in error.traceback_text


def test_child_that_dies_is_reported(qtbot, start, make_tool, sample_pdf, tmp_path):
    worker = ToolWorker(tool_with(make_tool, fake_tools.dies), [sample_pdf], tmp_path / "out.pdf")
    with qtbot.waitSignal(worker.failed, timeout=TIMEOUT) as blocker:
        start(worker)
    error = blocker.args[0]
    assert isinstance(error, ToolCrashed)
    assert "stopped unexpectedly (exit code 3)" in error.message


def test_cancel_stops_at_the_next_progress_and_leaves_no_file(qtbot, start, make_tool,
                                                              sample_pdf, tmp_path,
                                                              tmp_path_factory):
    release = tmp_path_factory.mktemp("release") / "go"      # never created: cancel instead
    out = tmp_path / "out.pdf"
    worker = ToolWorker(tool_with(make_tool, functools.partial(fake_tools.waits_for, release)),
                        [sample_pdf], out)
    with qtbot.waitSignal(worker.progress, timeout=TIMEOUT):
        start(worker)
    with qtbot.waitSignal(worker.failed, timeout=TIMEOUT) as blocker:
        worker.cancel()
    assert worker.is_cancelled()
    assert isinstance(blocker.args[0], ToolCancelled)
    assert sorted(tmp_path.iterdir()) == [sample_pdf]    # no output, no hidden temp file


def test_cancel_before_start_never_runs_the_tool(qtbot, start, make_tool, sample_pdf, tmp_path,
                                                 tmp_path_factory):
    marker = tmp_path_factory.mktemp("marker") / "ran"
    worker = ToolWorker(tool_with(make_tool, functools.partial(fake_tools.touches, marker)),
                        [sample_pdf], tmp_path / "out.pdf")
    worker.cancel()
    with qtbot.waitSignal(worker.failed, timeout=TIMEOUT) as blocker:
        start(worker)
    assert isinstance(blocker.args[0], ToolCancelled)
    assert not marker.exists()
