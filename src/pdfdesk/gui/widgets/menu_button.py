"""The ☰ button in the top-right corner of each page; it opens the main menu.

Each page has its own button (a widget has one parent); the main window gives
them all the same `QMenu` with `setMenu`.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QToolButton, QWidget

# Text, not an icon: it takes the palette's text colour in light and dark.
MENU_BUTTON_QSS = """
QToolButton#menuButton {
    font-size: 14pt;
    padding: 2px 8px;
    border: 1px solid transparent;
    border-radius: 6px;
}
QToolButton#menuButton:hover, QToolButton#menuButton:focus {
    border-color: palette(mid);
    background: palette(button);
}
QToolButton#menuButton::menu-indicator { image: none; width: 0px; }
"""


class MenuButton(QToolButton):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("menuButton")
        self.setText("\u2630")
        self.setToolTip("Menu")
        self.setAccessibleName("Main menu")
        self.setStyleSheet(MENU_BUTTON_QSS)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
