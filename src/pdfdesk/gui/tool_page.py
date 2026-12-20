"""The page for one tool.

Phase 3a: a placeholder showing the tool's name and description with a Back
button. Phase 3b grows this class into the generic page (files → options → Run),
built from the tool's registry metadata.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from pdfdesk.core.registry import ToolSpec
from pdfdesk.gui.widgets.tool_card import CATEGORY_COLORS, DEFAULT_COLOR

TOOL_PAGE_QSS = """
QLabel#toolTitle { font-size: 18pt; font-weight: bold; }
QLabel#toolDescription { font-size: 11pt; }
QLabel#toolInputs, QLabel#placeholder { color: palette(placeholder-text); }
QPushButton#backButton { padding: 5px 12px; }
"""


class ToolPage(QWidget):
    """Emits `back_requested` from the Back button, Esc or Alt+Left."""

    back_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setStyleSheet(TOOL_PAGE_QSS)
        self.spec: ToolSpec | None = None

        self.back_button = QPushButton("\u2190  All tools")
        self.back_button.setObjectName("backButton")
        self.back_button.setToolTip("Back to all tools (Esc)")
        self.back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_button.clicked.connect(self.back_requested)

        self.category = QLabel()
        self.category.setObjectName("toolCategory")
        self.title = QLabel()
        self.title.setObjectName("toolTitle")
        self.description = QLabel()
        self.description.setObjectName("toolDescription")
        self.description.setWordWrap(True)
        self.inputs = QLabel()
        self.inputs.setObjectName("toolInputs")
        self.placeholder = QLabel("Choosing files and options comes in Phase 3b.")
        self.placeholder.setObjectName("placeholder")

        top = QHBoxLayout()
        top.addWidget(self.back_button)
        top.addStretch(1)

        page = QVBoxLayout(self)
        page.setContentsMargins(24, 20, 24, 24)
        page.setSpacing(8)
        page.addLayout(top)
        page.addSpacing(12)
        page.addWidget(self.category)
        page.addWidget(self.title)
        page.addWidget(self.description)
        page.addWidget(self.inputs)
        page.addSpacing(24)
        page.addWidget(self.placeholder)
        page.addStretch(1)

        for keys in (QKeySequence(Qt.Key.Key_Escape), QKeySequence(QKeySequence.StandardKey.Back)):
            QShortcut(keys, self, self.back_requested.emit)

    def set_tool(self, spec: ToolSpec) -> None:
        self.spec = spec
        color = CATEGORY_COLORS.get(spec.category, DEFAULT_COLOR)
        self.category.setText(spec.category.upper())
        self.category.setStyleSheet(f"color: {color}; font-weight: bold; letter-spacing: 1px;")
        self.title.setText(spec.name)
        self.description.setText(spec.description)
        self.inputs.setText(f"Takes {spec.inputs.describe_count()}.")
