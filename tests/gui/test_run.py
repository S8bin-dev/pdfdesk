"""Running tools from the GUI, end to end: files in, click Run, check the output.

Tools run in a worker process, so `click_run` waits for the page's `run_done`
signal, and fake tools come from fake_tools.py (importable by the child).
Dialogs never open: the `dialogs` fixture (conftest.py) replaces the
`messages` dialogs with recorders.
"""

import dataclasses

import pymupdf
import pytest

pytest.importorskip("pytestqt")

from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from pdfdesk.core.errors import InputError  # noqa: E402
from pdfdesk.core.process import ToolCrashed  # noqa: E402
from pdfdesk.core.registry import get_tool  # noqa: E402
from pdfdesk.gui import messages  # noqa: E402
from pdfdesk.gui.tool_page import ToolPage  # noqa: E402
from tests.gui import fake_tools  # noqa: E402
from tests.helpers import page_rotations, page_texts  # noqa: E402


TIMEOUT = 10_000          # ms


@pytest.fixture
def page(qtbot, dialogs):
    widget = ToolPage()
    qtbot.addWidget(widget)
    widget.show()
    yield widget
    if widget.is_running():                      # never leave a thread behind
        with qtbot.waitSignal(widget.run_done, timeout=TIMEOUT):
            widget.cancel()


def prepare(page, tool_id, files, **options):
    page.set_tool(get_tool(tool_id))
    page.files.add_paths(files)
    for name, value in options.items():
        page.form.widgets[name].set_raw_value(value)
    assert page.run_button.isEnabled(), page.problems()
    return page


def click_run(qtbot, page):
    """Click Run and wait until the run is over; returns what run_done carried."""
    with qtbot.waitSignal(page.run_done, timeout=TIMEOUT) as blocker:
        qtbot.mouseClick(page.run_button, Qt.MouseButton.LeftButton)
    return blocker.args[0]


def start_slow(qtbot, page, slow_tool, sample_pdf):
    """Start the `slow_tool` fixture's tool and wait until it reports progress."""
    page.set_tool(slow_tool.spec)
    page.files.add_paths([sample_pdf])
    with qtbot.waitSignal(page.run_started, timeout=TIMEOUT):
        qtbot.mouseClick(page.run_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: page.status.text() == "Half way", timeout=TIMEOUT)
    return slow_tool.release


# ---- every Phase 2 tool works from the GUI --------------------------------

def test_merge(qtbot, page, make_pdf, tmp_path, dialogs):
    a, b = make_pdf("a.pdf", pages=1, text="A"), make_pdf("b.pdf", pages=1, text="B")
    prepare(page, "merge", [a, b])
    page.files.list.setCurrentRow(1)
    page.files.move_selected(-1)                     # reorder: b first
    click_run(qtbot, page)
    assert dialogs.errors == []
    assert page_texts(tmp_path / "b-merge.pdf") == ["B", "A"]
    assert page.result_bar.label.text().startswith("Saved b-merge.pdf (")


def test_split(qtbot, page, sample_pdf, tmp_path):
    prepare(page, "split", [sample_pdf], every=2)
    click_run(qtbot, page)
    folder = tmp_path / "sample-split"
    parts = sorted(folder.iterdir())
    assert [page_texts(p) for p in parts] == [["Page 1", "Page 2"], ["Page 3"]]
    assert page.result_bar.label.text().startswith("Saved 2 files in sample-split/ (")


def test_remove_pages(qtbot, page, sample_pdf, tmp_path):
    prepare(page, "remove-pages", [sample_pdf], pages="2")
    click_run(qtbot, page)
    assert page_texts(tmp_path / "sample-remove-pages.pdf") == ["Page 1", "Page 3"]


def test_rotate(qtbot, page, sample_pdf, tmp_path):
    prepare(page, "rotate", [sample_pdf], angle=180, pages="2")
    click_run(qtbot, page)
    assert page_rotations(tmp_path / "sample-rotate.pdf") == [0, 180, 0]


def test_images_to_pdf(qtbot, page, make_image, tmp_path):
    images = [make_image("one.png"), make_image("two.jpg", color=(0, 0, 255))]
    prepare(page, "images-to-pdf", images, page_size="A4")
    click_run(qtbot, page)
    with pymupdf.open(tmp_path / "one-images-to-pdf.pdf") as doc:
        assert doc.page_count == 2
        rect = doc[0].rect           # A4, turned sideways for a landscape image
        assert (round(rect.width), round(rect.height)) == (842, 595)


def test_pdf_to_images(qtbot, page, sample_pdf, tmp_path):
    prepare(page, "pdf-to-images", [sample_pdf], format="jpg", pages="1-2")
    click_run(qtbot, page)
    out = sorted(p.suffix for p in (tmp_path / "sample-pdf-to-images").iterdir())
    assert out == [".jpg", ".jpg"]


def test_ctrl_enter_runs(qtbot, page, sample_pdf, tmp_path):
    prepare(page, "rotate", [sample_pdf])
    page.activateWindow()
    qtbot.waitActive(page)
    with qtbot.waitSignal(page.run_done, timeout=TIMEOUT):
        qtbot.keyClick(page.run_button, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    assert (tmp_path / "sample-rotate.pdf").exists()


# ---- while a tool runs -----------------------------------------------------

def test_page_while_running(qtbot, page, slow_tool, sample_pdf, tmp_path, dialogs):
    release = start_slow(qtbot, page, slow_tool, sample_pdf)
    assert page.is_running()
    assert page.progress_bar.isVisible()
    assert (page.progress_bar.value(), page.progress_bar.maximum()) == (1, 2)
    assert page.cancel_button.isVisible() and page.cancel_button.isEnabled()
    assert not page.run_button.isVisible()
    assert not page.body.isEnabled()                       # form locked
    assert page.run() is False                             # Ctrl+Enter does nothing

    with qtbot.waitSignal(page.run_done, timeout=TIMEOUT) as blocker:
        release.set()
    assert blocker.args[0].outputs == [tmp_path / "sample-slow.pdf"]
    assert not page.is_running()
    assert not page.progress_bar.isVisible() and not page.cancel_button.isVisible()
    assert page.run_button.isVisible() and page.run_button.isEnabled()
    assert page.body.isEnabled()
    assert dialogs.errors == []


def test_cancel(qtbot, page, slow_tool, sample_pdf, tmp_path, dialogs):
    start_slow(qtbot, page, slow_tool, sample_pdf)
    with qtbot.waitSignal(page.run_done, timeout=TIMEOUT) as blocker:
        qtbot.mouseClick(page.cancel_button, Qt.MouseButton.LeftButton)
        assert page.status.text() == "Cancelling\u2026"
        assert not page.cancel_button.isEnabled()          # one click is enough
    assert blocker.args[0] is None
    assert page.status.text() == "Cancelled."
    assert dialogs.errors == []                            # cancelling isn't an error
    assert sorted(tmp_path.iterdir()) == [sample_pdf]
    assert page.run_button.isEnabled()                     # can run again
    slow_tool.release.set()
    result = click_run(qtbot, page)
    assert result.outputs == [tmp_path / "sample-slow.pdf"]
    assert page.result_bar.label.text().startswith("Saved sample-slow.pdf")


def test_files_dropped_while_running_are_ignored(qtbot, page, slow_tool, sample_pdf, make_pdf):
    release = start_slow(qtbot, page, slow_tool, sample_pdf)
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(make_pdf("other.pdf")))])
    event = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, mime,
                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    page.dropEvent(event)
    assert page.files.paths() == [sample_pdf]
    with qtbot.waitSignal(page.run_done, timeout=TIMEOUT):
        release.set()


# ---- leaving while a tool runs ---------------------------------------------

def test_back_when_idle_leaves_without_asking(qtbot, page, dialogs):
    page.set_tool(get_tool("rotate"))
    with qtbot.waitSignal(page.back_requested, timeout=TIMEOUT):
        qtbot.mouseClick(page.back_button, Qt.MouseButton.LeftButton)
    assert dialogs.stops == []


def test_back_while_running_and_no_keeps_running(qtbot, page, slow_tool, sample_pdf, tmp_path,
                                                 dialogs):
    release = start_slow(qtbot, page, slow_tool, sample_pdf)
    dialogs.stop = False
    with qtbot.assertNotEmitted(page.back_requested, wait=100):
        qtbot.mouseClick(page.back_button, Qt.MouseButton.LeftButton)
    assert dialogs.stops == ["Slow"]
    assert page.is_running()
    assert page.status.text() == "Half way"                 # not cancelling
    with qtbot.waitSignal(page.run_done, timeout=TIMEOUT):
        release.set()
    assert (tmp_path / "sample-slow.pdf").exists()


def test_esc_while_running_and_yes_cancels_then_leaves(qtbot, page, slow_tool, sample_pdf,
                                                       tmp_path, dialogs):
    start_slow(qtbot, page, slow_tool, sample_pdf)
    page.activateWindow()
    qtbot.waitActive(page)
    events = []
    page.run_done.connect(lambda result: events.append(("done", result)))
    page.back_requested.connect(lambda: events.append(("back", None)))
    with qtbot.waitSignal(page.back_requested, timeout=TIMEOUT):
        qtbot.keyClick(page, Qt.Key.Key_Escape)
    assert dialogs.stops == ["Slow"]
    assert events == [("done", None), ("back", None)]      # left only after it stopped
    assert not page.is_running()
    assert sorted(tmp_path.iterdir()) == [sample_pdf]       # nothing saved


def test_back_after_cancel_does_not_ask_again(qtbot, page, slow_tool, sample_pdf, dialogs):
    start_slow(qtbot, page, slow_tool, sample_pdf)
    with qtbot.waitSignal(page.back_requested, timeout=TIMEOUT):
        page.cancel()
        qtbot.mouseClick(page.back_button, Qt.MouseButton.LeftButton)
    assert dialogs.stops == []


# ---- after a run -----------------------------------------------------------

def test_next_suggestion_avoids_the_file_just_written(qtbot, page, sample_pdf, tmp_path):
    prepare(page, "rotate", [sample_pdf])
    click_run(qtbot, page)
    assert page.output.path() == tmp_path / "sample-rotate (2).pdf"
    assert page.result_bar.isVisible()                  # the new suggestion doesn't hide it
    assert page.result_bar.label.text().startswith("Saved sample-rotate.pdf")


def test_existing_output_asks_first(qtbot, page, sample_pdf, tmp_path, dialogs):
    target = tmp_path / "mine.pdf"
    prepare(page, "rotate", [sample_pdf])
    page.output.edit.clear()
    qtbot.keyClicks(page.output.edit, str(target))      # user-chosen: kept after a run
    click_run(qtbot, page)
    assert page_rotations(target) == [90, 90, 90]
    assert dialogs.confirms == []                       # didn't exist yet: no question

    page.form.widgets["angle"].set_raw_value(270)
    dialogs.replace = False
    qtbot.mouseClick(page.run_button, Qt.MouseButton.LeftButton)   # "No": nothing starts
    assert not page.is_running()
    assert dialogs.confirms == [target]
    assert page_rotations(target) == [90, 90, 90]       # "No": untouched

    dialogs.replace = True
    click_run(qtbot, page)
    assert page_rotations(target) == [270, 270, 270]    # "Yes": replaced


# ---- errors ----------------------------------------------------------------

def test_user_error_is_shown_and_marks_the_option(qtbot, page, sample_pdf, tmp_path, dialogs):
    prepare(page, "remove-pages", [sample_pdf], pages="9")    # valid syntax, no page 9
    click_run(qtbot, page)
    assert len(dialogs.errors) == 1
    message = dialogs.errors[0].message
    assert "Page 9" in message
    assert page.form.error_labels["pages"].text() == message
    assert not (tmp_path / "sample-remove-pages.pdf").exists()
    assert QApplication.overrideCursor() is None              # busy cursor restored
    assert not page.result_bar.isVisible()


def test_bug_in_a_tool_is_shown_not_crashed(qtbot, page, sample_pdf, make_tool, dialogs):
    spec = dataclasses.replace(make_tool("boom", "Boom", "Edit"), func=fake_tools.boom)
    page.set_tool(spec)
    page.files.add_paths([sample_pdf])
    click_run(qtbot, page)
    assert [type(e) for e in dialogs.errors] == [ToolCrashed]    # from the worker process
    assert dialogs.errors[0].type_name == "RuntimeError"
    assert QApplication.overrideCursor() is None
    assert page.run_button.isEnabled()                         # can try again


# ---- the dialogs themselves -------------------------------------------------

def test_error_box_for_user_errors(qtbot):
    box = messages.error_box(None, InputError("x.pdf isn't a PDF.", hint="Pick another file."))
    qtbot.addWidget(box)
    assert box.icon() == QMessageBox.Icon.Warning
    assert box.text() == "x.pdf isn't a PDF."
    assert box.informativeText() == "Pick another file."
    assert box.detailedText() == ""


def test_error_box_for_bugs_has_the_traceback(qtbot):
    try:
        raise ValueError("bad state")
    except ValueError as exc:
        box = messages.error_box(None, exc)
    qtbot.addWidget(box)
    assert box.icon() == QMessageBox.Icon.Critical
    assert box.informativeText() == "ValueError: bad state"
    assert "Traceback" in box.detailedText()


def test_error_box_for_a_crash_in_the_worker_process(qtbot):
    crash = ToolCrashed("ZeroDivisionError", "division by zero", "Traceback (child):\n  ...")
    box = messages.error_box(None, crash)
    qtbot.addWidget(box)
    assert box.icon() == QMessageBox.Icon.Critical
    assert box.informativeText() == "ZeroDivisionError: division by zero"
    assert box.detailedText() == "Traceback (child):\n  ..."    # the child's, not ours


@pytest.mark.parametrize("answer, expected", [
    (QMessageBox.StandardButton.Yes, True),
    (QMessageBox.StandardButton.No, False),
], ids=["yes", "no"])
def test_confirm_overwrite(monkeypatch, tmp_path, answer, expected):
    asked = {}

    def fake_question(parent, title, text, buttons, default):
        asked.update(text=text, default=default)
        return answer

    monkeypatch.setattr(QMessageBox, "question", staticmethod(fake_question))
    assert messages.confirm_overwrite(None, tmp_path / "out.pdf", False) is expected
    assert "out.pdf" in asked["text"]
    assert asked["default"] == QMessageBox.StandardButton.No          # safe default


@pytest.mark.parametrize("answer, expected", [
    (QMessageBox.StandardButton.Yes, True),
    (QMessageBox.StandardButton.No, False),
], ids=["yes", "no"])
def test_confirm_stop(monkeypatch, answer, expected):
    asked = {}

    def fake_question(parent, title, text, buttons, default):
        asked.update(text=text, default=default)
        return answer

    monkeypatch.setattr(QMessageBox, "question", staticmethod(fake_question))
    assert messages.confirm_stop(None, "Merge PDF") is expected
    assert "Merge PDF is still running" in asked["text"]
    assert asked["default"] == QMessageBox.StandardButton.No          # keep running
