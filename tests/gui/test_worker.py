"""ToolWorker: running a tool on a background thread, with progress and Cancel."""

import dataclasses
import threading

import pytest

pytest.importorskip("pytestqt")

from pdfdesk.core.errors import InputError, ToolCancelled  # noqa: E402
from pdfdesk.core.files import safe_output  # noqa: E402
from pdfdesk.core.runner import ToolResult  # noqa: E402
from pdfdesk.gui.worker import ToolWorker, start_worker  # noqa: E402

TIMEOUT = 10_000          # ms; generous, the runs themselves take milliseconds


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
        thread.quit()
        assert thread.wait(TIMEOUT), "worker thread didn't stop"


def tool_with(make_tool, func):
    return dataclasses.replace(make_tool("fake", "Fake", "Edit"), func=func)


def writes_in_steps(src, output, *, progress):
    with safe_output(output) as tmp:
        for i in range(3):
            tmp.write_text(f"step {i}")
            progress(i + 1, 3, f"Step {i + 1} of 3")
    return output


def test_success_reports_progress_then_the_result(qtbot, start, make_tool, sample_pdf, tmp_path):
    out = tmp_path / "out.pdf"
    worker = ToolWorker(tool_with(make_tool, writes_in_steps), [sample_pdf], out)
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


def test_thread_stops_without_the_gui_event_loop(start, make_tool, sample_pdf, tmp_path):
    """Regression: quit() used to be queued to the GUI thread, so waiting for the
    thread on the GUI thread (without processing events) hung forever."""
    worker = ToolWorker(tool_with(make_tool, writes_in_steps), [sample_pdf], tmp_path / "out.pdf")
    thread = start(worker)
    assert thread.wait(3000)


def test_on_stopped_comes_after_the_result(qtbot, make_tool, sample_pdf, tmp_path):
    events = []
    worker = ToolWorker(tool_with(make_tool, writes_in_steps), [sample_pdf], tmp_path / "out.pdf")
    worker.finished.connect(lambda result: events.append("finished"))
    stopped_on = []

    def on_stopped():
        events.append("stopped")
        stopped_on.append(threading.current_thread())

    thread = start_worker(worker, on_stopped=on_stopped)
    qtbot.waitUntil(lambda: "stopped" in events, timeout=TIMEOUT)
    assert thread.wait(TIMEOUT)
    assert events == ["finished", "stopped"]
    assert stopped_on == [threading.main_thread()]       # the GUI thread


def test_runs_off_the_gui_thread(qtbot, start, make_tool, sample_pdf, tmp_path):
    seen = {}

    def note_thread(src, output, *, progress):
        seen["thread"] = threading.current_thread()
        output.write_bytes(b"%PDF-")
        return output

    worker = ToolWorker(tool_with(make_tool, note_thread), [sample_pdf], tmp_path / "out.pdf")
    with qtbot.waitSignal(worker.finished, timeout=TIMEOUT):
        start(worker)
    assert seen["thread"] is not threading.main_thread()


def test_user_error_arrives_as_failed(qtbot, start, make_tool, tmp_path):
    missing = tmp_path / "missing.pdf"            # run_tool's input check fails
    worker = ToolWorker(tool_with(make_tool, writes_in_steps), [missing], tmp_path / "out.pdf")
    with qtbot.waitSignal(worker.failed, timeout=TIMEOUT) as blocker:
        start(worker)
    assert isinstance(blocker.args[0], InputError)


def test_bug_arrives_as_failed_not_a_crash(qtbot, start, make_tool, sample_pdf, tmp_path):
    def boom(src, output, *, progress):
        raise RuntimeError("kaboom")

    worker = ToolWorker(tool_with(make_tool, boom), [sample_pdf], tmp_path / "out.pdf")
    with qtbot.waitSignal(worker.failed, timeout=TIMEOUT) as blocker:
        start(worker)
    assert isinstance(blocker.args[0], RuntimeError)


def test_cancel_stops_at_the_next_progress_and_leaves_no_file(qtbot, start, make_tool,
                                                              sample_pdf, tmp_path):
    release = threading.Event()

    def waits_halfway(src, output, *, progress):
        with safe_output(output) as tmp:
            tmp.write_text("half")
            progress(1, 2, "Half way")
            assert release.wait(TIMEOUT / 1000)  # hold here until the test has cancelled
            progress(2, 2, "Done")               # raises ToolCancelled
            tmp.write_text("all")
        return output

    out = tmp_path / "out.pdf"
    worker = ToolWorker(tool_with(make_tool, waits_halfway), [sample_pdf], out)
    with qtbot.waitSignal(worker.progress, timeout=TIMEOUT):
        start(worker)
    worker.cancel()
    assert worker.is_cancelled()
    with qtbot.waitSignal(worker.failed, timeout=TIMEOUT) as blocker:
        release.set()
    assert isinstance(blocker.args[0], ToolCancelled)
    assert sorted(tmp_path.iterdir()) == [sample_pdf]    # no output, no hidden temp file


def test_cancel_before_start_never_runs_the_tool(qtbot, start, make_tool, sample_pdf, tmp_path):
    calls = []

    def records(src, output, *, progress):
        calls.append(src)
        return output

    worker = ToolWorker(tool_with(make_tool, records), [sample_pdf], tmp_path / "out.pdf")
    worker.cancel()
    with qtbot.waitSignal(worker.failed, timeout=TIMEOUT) as blocker:
        start(worker)
    assert isinstance(blocker.args[0], ToolCancelled)
    assert calls == []
