"""The PDFDesk main window and the `pdfdesk-gui` entry point.

Launch with `pdfdesk-gui` or `python -m pdfdesk.gui`.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QEvent
from PySide6.QtGui import QAction, QActionGroup, QCloseEvent, QIcon
from PySide6.QtWidgets import QApplication, QMainWindow, QMenu, QStackedWidget, QWidget

from pdfdesk.core.registry import ToolSpec, all_tools, load_tools
from pdfdesk.gui import theme
from pdfdesk.gui.home import HomePage
from pdfdesk.gui.resources import icon_path
from pdfdesk.gui.style import PdfDeskStyle
from pdfdesk.gui.tool_page import ToolPage

APP_NAME = "PDFDesk"


class MainWindow(QMainWindow):
    """One window: the home page and a tool page in a stack (decision G1)."""

    def __init__(self, tools: Sequence[ToolSpec], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tools = {spec.id: spec for spec in tools}
        self._last_tool_id: str | None = None

        self.home = HomePage(tools)
        self.tool_page = ToolPage(tools)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.home)
        self.stack.addWidget(self.tool_page)
        self.setCentralWidget(self.stack)

        self.home.tool_chosen.connect(self.open_tool)
        self.tool_page.back_requested.connect(self.show_home)
        self.tool_page.use_output.connect(self.use_output_in)

        # ---- the ☰ menu, the same on both pages ----
        self.main_menu = QMenu(self)
        theme_menu = self.main_menu.addMenu("&Theme")
        group = QActionGroup(self)               # exclusive: one choice is checked
        self.theme_actions: dict[str, QAction] = {}
        current = theme.load_theme()
        for name in theme.THEMES:
            action = theme_menu.addAction(theme.THEME_LABELS[name])
            action.setCheckable(True)
            action.setChecked(name == current)
            action.triggered.connect(lambda _checked=False, n=name: self.set_theme(n))
            group.addAction(action)
            self.theme_actions[name] = action
        for page in (self.home, self.tool_page):
            page.menu_button.setMenu(self.main_menu)

        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(640, 480)
        self.resize(1000, 700)

    def open_tool(self, tool_id: str) -> None:
        spec = self._tools[tool_id]
        self._last_tool_id = tool_id
        self.tool_page.set_tool(spec)
        self.stack.setCurrentWidget(self.tool_page)
        self.setWindowTitle(f"{spec.name} \u2014 {APP_NAME}")
        self.tool_page.back_button.setFocus()

    def use_output_in(self, tool_id: str, paths: list[Path]) -> None:
        """The result bar's "Use in" menu: open `tool_id` with the output files
        loaded. The same tool keeps its options; only the files are replaced."""
        self.open_tool(tool_id)
        self.tool_page.load_files(paths)

    def set_theme(self, name: str) -> None:
        """Save and apply a theme from the menu. The palette change that follows
        comes back through changeEvent, which restyles the window."""
        theme.save_theme(name)
        theme.apply_theme(name)
        self.theme_actions[name].setChecked(True)

    def changeEvent(self, event: QEvent) -> None:
        # Our choice, or the desktop's when following the system: either way
        # Qt changes the palette, and stylesheets need re-applying to follow it.
        if event.type() == QEvent.Type.PaletteChange:
            theme.refresh_styles(self)
        super().changeEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        """While a tool runs, ask first. On Yes, cancel it and close once its
        thread has stopped, so the GUI never blocks waiting for it."""
        if self.tool_page.is_running():
            event.ignore()
            self.tool_page.stop_then(self.close)
            return
        super().closeEvent(event)

    def show_home(self) -> None:
        self.stack.setCurrentWidget(self.home)
        self.setWindowTitle(APP_NAME)
        card = self.home.cards.get(self._last_tool_id or "")
        if card is not None and not card.isHidden():
            card.setFocus()          # keyboard users land where they left off


def build_main_window(tools: Sequence[ToolSpec] | None = None) -> MainWindow:
    """A main window for `tools`; by default every tool in the registry."""
    if tools is None:
        load_tools()
        tools = all_tools()
    return MainWindow(tools)


def app_icon() -> QIcon:
    """The PDFDesk icon (gui/resources/pdfdesk.svg)."""
    return QIcon(str(icon_path()))


def main(argv: list[str] | None = None) -> int:
    app = QApplication.instance() or QApplication(sys.argv if argv is None else argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setDesktopFileName("pdfdesk")        # matches the Phase 8 pdfdesk.desktop launcher
    app.setWindowIcon(app_icon())            # every window; the launcher uses Icon=pdfdesk
    app.setStyle(PdfDeskStyle())             # Fusion with our own clear-button icon
    theme.apply_theme(theme.load_theme())    # before the window exists: no restyle needed
    window = build_main_window()
    window.show()
    return app.exec()
