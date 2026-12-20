"""MainWindow navigation, the tool page placeholder, and the two launchers."""

import importlib.metadata
import os
import subprocess
import sys

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402

from pdfdesk.core.registry import all_tools  # noqa: E402
from pdfdesk.gui.app import APP_NAME, MainWindow, build_main_window  # noqa: E402

TIMEOUT = 10_000          # ms


@pytest.fixture
def window(qtbot, fake_tools):
    win = MainWindow(fake_tools)
    qtbot.addWidget(win)
    win.show()
    qtbot.waitExposed(win)
    win.activateWindow()
    qtbot.waitActive(win)
    return win


def open_merge(qtbot, window):
    qtbot.mouseClick(window.home.cards["merge"], Qt.MouseButton.LeftButton)


def test_starts_on_home(window):
    assert window.stack.currentWidget() is window.home
    assert window.windowTitle() == APP_NAME


def test_clicking_a_card_opens_its_tool_page(qtbot, window):
    open_merge(qtbot, window)
    page = window.tool_page
    assert window.stack.currentWidget() is page
    assert page.spec.id == "merge"
    assert page.title.text() == "Merge PDF"
    assert page.description.text() == "Combine several PDFs into one."
    assert page.inputs.text() == "Takes at least 2 PDF files."
    assert page.category.text() == "ORGANIZE"
    assert window.windowTitle() == "Merge PDF \u2014 PDFDesk"


def test_back_button_returns_home_keeping_the_filter(qtbot, window):
    window.home.set_category("Organize")
    qtbot.keyClicks(window.home.search, "merge")
    open_merge(qtbot, window)

    qtbot.mouseClick(window.tool_page.back_button, Qt.MouseButton.LeftButton)
    assert window.stack.currentWidget() is window.home
    assert window.windowTitle() == APP_NAME
    assert window.home.search.text() == "merge"
    assert window.home.category() == "Organize"
    assert window.home.visible_tool_ids() == ["merge"]


@pytest.mark.parametrize("key, modifier", [
    (Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier),
    (Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier),
], ids=["esc", "alt-left"])
def test_keyboard_back(qtbot, window, key, modifier):
    open_merge(qtbot, window)
    qtbot.keyClick(window.tool_page.back_button, key, modifier)
    assert window.stack.currentWidget() is window.home
    assert window.home.cards["merge"].hasFocus()      # focus returns to the card


def test_esc_on_home_does_nothing(qtbot, window):
    window.home.cards["merge"].setFocus()
    qtbot.keyClick(window.home.cards["merge"], Qt.Key.Key_Escape)
    assert window.stack.currentWidget() is window.home


def test_open_another_tool_after_back(qtbot, window):
    open_merge(qtbot, window)
    window.tool_page.back_requested.emit()
    qtbot.mouseClick(window.home.cards["rotate"], Qt.MouseButton.LeftButton)
    assert window.tool_page.title.text() == "Rotate PDF"


# ---- closing the window --------------------------------------------------

@pytest.fixture
def running_window(qtbot, fake_tools, slow_tool, sample_pdf, dialogs):
    """A shown window whose tool page is running the slow tool.

    Each test must let the run end: pytest-qt closes and deletes the window
    *before* fixture teardown, and a deleted page never hears its thread stop.
    The teardown only makes sure no thread outlives the test."""
    win = MainWindow([*fake_tools, slow_tool.spec])
    qtbot.addWidget(win)
    win.show()
    win.open_tool("slow")
    win.tool_page.files.add_paths([sample_pdf])
    with qtbot.waitSignal(win.tool_page.run_started, timeout=TIMEOUT):
        win.tool_page.run()
    thread = win.tool_page._thread
    yield win
    slow_tool.release.set()
    assert thread.wait(TIMEOUT)


def test_close_when_idle_does_not_ask(qtbot, window, dialogs):
    assert window.close()
    assert dialogs.stops == []


def test_close_while_running_and_no_stays_open(qtbot, running_window, dialogs, slow_tool,
                                               tmp_path):
    dialogs.stop = False
    assert running_window.close() is False
    assert dialogs.stops == ["Slow"]
    assert running_window.isVisible()
    assert running_window.tool_page.is_running()
    with qtbot.waitSignal(running_window.tool_page.run_done, timeout=TIMEOUT):
        slow_tool.release.set()                     # the run goes on and finishes
    assert (tmp_path / "sample-slow.pdf").exists()
    assert running_window.isVisible()


def test_close_while_running_and_yes_cancels_then_closes(qtbot, running_window, dialogs,
                                                         sample_pdf, tmp_path):
    page = running_window.tool_page
    with qtbot.waitSignal(page.run_done, timeout=TIMEOUT):
        assert running_window.close() is False      # not yet: waits for the thread
        assert running_window.isVisible()
    qtbot.waitUntil(lambda: not running_window.isVisible(), timeout=TIMEOUT)
    assert dialogs.stops == ["Slow"]
    assert not page.is_running()
    assert sorted(tmp_path.iterdir()) == [sample_pdf]       # nothing saved


# ---- "Use in" another tool -------------------------------------------------

def test_use_in_opens_the_tool_with_the_output_files(qtbot, sample_pdf, dialogs):
    win = build_main_window()                      # the real registry
    qtbot.addWidget(win)
    win.show()
    win.open_tool("split")
    page = win.tool_page
    page.files.add_paths([sample_pdf])
    page.form.widgets["every"].set_raw_value(1)
    with qtbot.waitSignal(page.run_done, timeout=TIMEOUT) as blocker:
        page.run()
    parts = blocker.args[0].outputs
    assert len(parts) == 3

    merge = next(a for a in page.result_bar.use_menu.actions() if a.text() == "Merge PDF")
    merge.trigger()
    assert page.spec.id == "merge"
    assert win.windowTitle() == "Merge PDF \u2014 PDFDesk"
    assert page.files.paths() == parts
    assert page.run_button.isEnabled()             # ready to merge them back
    assert not page.result_bar.isVisible()


def test_build_main_window_uses_the_registry(qtbot):
    win = build_main_window()
    qtbot.addWidget(win)
    assert list(win.home.cards) == [t.id for t in all_tools()]


def test_gui_script_entry_point_is_declared():
    """Needs `pip install -e .` after pyproject.toml changed."""
    scripts = {ep.name: ep.value for ep in importlib.metadata.entry_points(group="gui_scripts")}
    assert scripts.get("pdfdesk-gui") == "pdfdesk.gui.app:main"


SMOKE = """
import runpy
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

app = QApplication([])

def report_and_quit():
    titles = [w.windowTitle() for w in app.topLevelWidgets() if w.isVisible()]
    print("WINDOWS", titles)
    app.quit()

QTimer.singleShot(0, report_and_quit)
runpy.run_module("pdfdesk.gui", run_name="__main__")   # main() reuses `app`, then sys.exit
"""


def test_python_m_pdfdesk_gui_opens_the_window():
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    result = subprocess.run([sys.executable, "-c", SMOKE], capture_output=True, text=True,
                            timeout=60, env=env)
    assert result.returncode == 0, result.stderr
    assert "WINDOWS ['PDFDesk']" in result.stdout
