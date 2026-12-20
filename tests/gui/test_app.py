"""MainWindow navigation, the tool page placeholder, and the two launchers."""

import importlib.metadata
import os
import subprocess
import sys

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402

from pdfdesk.core.registry import all_tools  # noqa: E402
from pdfdesk.gui import app as app_module  # noqa: E402
from pdfdesk.gui import theme  # noqa: E402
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


# ---- the ☰ menu and the theme ------------------------------------------------

def test_both_pages_have_the_menu_button(window):
    assert window.home.menu_button.menu() is window.main_menu
    assert window.tool_page.menu_button.menu() is window.main_menu


def test_theme_menu_lists_the_choices_with_system_checked(window):
    theme_menu = window.main_menu.actions()[0].menu()
    assert theme_menu.title() == "&Theme"
    assert [a.text() for a in theme_menu.actions()] == ["System", "Light", "Dark"]
    assert [n for n, a in window.theme_actions.items() if a.isChecked()] == ["system"]


def test_choosing_a_theme_saves_applies_and_checks_it(window, color_schemes):
    window.theme_actions["dark"].trigger()
    assert theme.load_theme() == "dark"
    assert color_schemes == [Qt.ColorScheme.Dark]
    assert [n for n, a in window.theme_actions.items() if a.isChecked()] == ["dark"]

    window.theme_actions["system"].trigger()
    assert theme.load_theme() == "system"
    assert color_schemes[-1] == Qt.ColorScheme.Unknown


def test_a_new_window_checks_the_saved_theme(qtbot, fake_tools):
    theme.save_theme("light")
    win = MainWindow(fake_tools)
    qtbot.addWidget(win)
    assert win.theme_actions["light"].isChecked()


def test_window_restyles_itself_when_the_palette_changes(qtbot, qapp, window, light_palette,
                                                         dark_palette):
    """What happens when Qt switches scheme (offscreen can't, so we switch palette).
    The window hears of it through a *posted* PaletteChange, hence the waits."""
    window.open_tool("rotate")                        # category label: Edit's colour
    light, dark = theme.COLORS["edit"]
    accent = window.home.cards["rotate"].accent

    qapp.setPalette(light_palette)
    qtbot.waitUntil(lambda: light in window.tool_page.category.styleSheet(), timeout=TIMEOUT)
    assert light in accent.styleSheet()

    qapp.setPalette(dark_palette)
    qtbot.waitUntil(lambda: dark in window.tool_page.category.styleSheet(), timeout=TIMEOUT)
    assert dark in accent.styleSheet()


def test_main_applies_the_saved_theme_before_showing_the_window(qapp, qtbot, monkeypatch,
                                                               fake_tools, color_schemes):
    theme.save_theme("dark")
    shown = []

    def build():
        win = MainWindow(fake_tools)
        qtbot.addWidget(win)
        shown.append((win, list(color_schemes)))
        return win

    monkeypatch.setattr(app_module, "build_main_window", build)
    monkeypatch.setattr(type(qapp), "exec", lambda self: 0)     # don't enter the event loop
    assert app_module.main([]) == 0
    win, asked_before_building = shown[0]
    assert asked_before_building == [Qt.ColorScheme.Dark]
    assert win.isVisible()
    assert win.theme_actions["dark"].isChecked()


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
