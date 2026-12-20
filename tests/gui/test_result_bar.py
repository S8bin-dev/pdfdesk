"""The result bar after a run (Open, Show in folder) and the desktop helpers.

Nothing is opened for real: the autouse `desktop_calls` fixture (conftest.py)
records what would have been opened.
"""

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402

from pdfdesk.core.registry import get_tool  # noqa: E402
from pdfdesk.gui import desktop  # noqa: E402
from pdfdesk.gui.tool_page import ToolPage  # noqa: E402
from pdfdesk.gui.widgets.result_bar import ResultBar  # noqa: E402

TIMEOUT = 10_000          # ms


@pytest.fixture
def page(qtbot, dialogs):
    widget = ToolPage()
    qtbot.addWidget(widget)
    widget.show()
    return widget


def run(qtbot, page, tool_id, files, **options):
    page.set_tool(get_tool(tool_id))
    page.files.add_paths(files)
    for name, value in options.items():
        page.form.widgets[name].set_raw_value(value)
    with qtbot.waitSignal(page.run_done, timeout=TIMEOUT) as blocker:
        qtbot.mouseClick(page.run_button, Qt.MouseButton.LeftButton)
    assert blocker.args[0] is not None, "the run failed"
    return blocker.args[0]


# ---- the bar on its own ------------------------------------------------------

def test_hidden_until_there_is_a_result(qtbot):
    bar = ResultBar()
    qtbot.addWidget(bar)
    assert bar.isHidden()


def test_buttons_hand_the_output_to_the_desktop(qtbot, tmp_path, desktop_calls):
    out = tmp_path / "out.pdf"
    out.write_bytes(b"%PDF-")
    bar = ResultBar()
    qtbot.addWidget(bar)
    bar.show_result("Saved out.pdf (0.1 s).", out)
    assert not bar.isHidden()
    assert bar.label.text() == "Saved out.pdf (0.1 s)."
    qtbot.mouseClick(bar.open_button, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(bar.folder_button, Qt.MouseButton.LeftButton)
    assert desktop_calls.opened == [out]
    assert desktop_calls.shown == [out.as_uri()]


# ---- the bar on the tool page ----------------------------------------------

def test_shown_after_a_run(qtbot, page, sample_pdf, tmp_path, desktop_calls):
    run(qtbot, page, "rotate", [sample_pdf])
    assert page.result_bar.isVisible()
    assert page.result_bar.label.text().startswith("Saved sample-rotate.pdf (")
    assert page.status.text() == "Ready."              # the bar carries the result now
    qtbot.mouseClick(page.result_bar.open_button, Qt.MouseButton.LeftButton)
    assert desktop_calls.opened == [tmp_path / "sample-rotate.pdf"]


def test_folder_output_opens_the_folder(qtbot, page, sample_pdf, tmp_path, desktop_calls):
    run(qtbot, page, "split", [sample_pdf], every=2)
    folder = tmp_path / "sample-split"
    qtbot.mouseClick(page.result_bar.open_button, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(page.result_bar.folder_button, Qt.MouseButton.LeftButton)
    assert desktop_calls.opened == [folder]
    assert desktop_calls.shown == [folder.as_uri()]     # selected in its parent folder


def test_changing_an_option_hides_it(qtbot, page, sample_pdf):
    run(qtbot, page, "rotate", [sample_pdf])
    page.form.widgets["angle"].set_raw_value(180)
    assert not page.result_bar.isVisible()


def test_changing_the_files_hides_it(qtbot, page, sample_pdf, make_pdf):
    run(qtbot, page, "merge", [sample_pdf, make_pdf("b.pdf")])
    page.files.list.setCurrentRow(1)
    page.files.move_selected(-1)
    assert not page.result_bar.isVisible()


def test_typing_an_output_name_hides_it(qtbot, page, sample_pdf, tmp_path):
    run(qtbot, page, "rotate", [sample_pdf])
    qtbot.keyClicks(page.output.edit, "x")
    assert not page.result_bar.isVisible()


def test_hidden_during_the_next_run_and_after_cancel(qtbot, page, slow_tool, sample_pdf):
    run(qtbot, page, "rotate", [sample_pdf])
    page.set_tool(slow_tool.spec)                     # another tool: no old result
    assert not page.result_bar.isVisible()
    page.files.add_paths([sample_pdf])
    with qtbot.waitSignal(page.run_done, timeout=TIMEOUT):
        page.run()
        page.cancel()
    assert not page.result_bar.isVisible()
    assert page.status.text() == "Cancelled."


def test_reopening_the_same_tool_keeps_it(qtbot, page, sample_pdf):
    run(qtbot, page, "rotate", [sample_pdf])
    page.set_tool(get_tool("rotate"))
    assert page.result_bar.isVisible()


# ---- desktop helpers ---------------------------------------------------------

def test_show_in_folder_asks_the_file_manager(tmp_path, desktop_calls):
    desktop.show_in_folder(tmp_path / "out.pdf")
    assert desktop_calls.shown == [(tmp_path / "out.pdf").as_uri()]
    assert desktop_calls.opened == []


def test_show_in_folder_falls_back_to_opening_the_folder(tmp_path, desktop_calls):
    desktop_calls.show_items_works = False             # e.g. no FileManager1 service
    desktop.show_in_folder(tmp_path / "out.pdf")
    assert desktop_calls.opened == [tmp_path]


def test_open_path(tmp_path, desktop_calls):
    assert desktop.open_path(tmp_path / "a b.pdf") is True
    assert desktop_calls.opened == [tmp_path / "a b.pdf"]
