"""A clickable card for one tool on the home page."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from pdfdesk.core.registry import ToolSpec

# One accent colour per category (readable on light and dark backgrounds).
CATEGORY_COLORS: dict[str, str] = {
    "Organize": "#e5484d",
    "Optimize": "#30a46c",
    "Convert to PDF": "#f76b15",
    "Convert from PDF": "#0090ff",
    "Edit": "#8e4ec6",
    "Security": "#12a594",
}
DEFAULT_COLOR = "#8b8d98"

CARD_WIDTH = 240
CARD_HEIGHT = 124

# palette(...) colours follow the system light/dark palette.
CARD_QSS = """
QFrame#toolCard {
    background: palette(base);
    border: 1px solid palette(mid);
    border-radius: 8px;
}
QFrame#toolCard:hover { border: 1px solid palette(highlight); }
QFrame#toolCard:focus { border: 2px solid palette(highlight); }
QFrame#toolCard QLabel { background: transparent; border: none; }
QLabel#cardTitle { font-weight: bold; font-size: 11pt; }
QLabel#cardHint { color: palette(placeholder-text); font-size: 9pt; }
"""


def input_hint(spec: ToolSpec) -> str:
    """ "At least 2 PDF files", "1 PDF file", "1 or more image files"."""
    text = spec.inputs.describe_count()
    return text[:1].upper() + text[1:]


class ToolCard(QFrame):
    """Shows a tool's name, description and what it takes; emits `activated(tool_id)`."""

    activated = Signal(str)

    def __init__(self, spec: ToolSpec, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.spec = spec
        self.setObjectName("toolCard")
        self.setStyleSheet(CARD_QSS)
        self.setFixedSize(CARD_WIDTH, CARD_HEIGHT)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setToolTip(spec.description)
        self.setAccessibleName(spec.name)
        self.setAccessibleDescription(spec.description)

        accent = QFrame(self)
        accent.setObjectName("cardAccent")
        accent.setFixedWidth(4)
        color = CATEGORY_COLORS.get(spec.category, DEFAULT_COLOR)
        accent.setStyleSheet(f"QFrame#cardAccent {{ background: {color}; border-radius: 2px; }}")

        self.title = QLabel(spec.name)
        self.title.setObjectName("cardTitle")
        self.description = QLabel(spec.description)
        self.description.setObjectName("cardDescription")
        self.description.setWordWrap(True)
        self.description.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.hint = QLabel(input_hint(spec))
        self.hint.setObjectName("cardHint")

        text = QVBoxLayout()
        text.setSpacing(4)
        text.addWidget(self.title)
        text.addWidget(self.description, 1)
        text.addWidget(self.hint)

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 10, 12, 10)
        row.setSpacing(10)
        row.addWidget(accent)
        row.addLayout(text, 1)

    @property
    def tool_id(self) -> str:
        return self.spec.id

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if (event.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(event.position().toPoint())):
            self.activated.emit(self.spec.id)
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.activated.emit(self.spec.id)
            event.accept()
        else:
            super().keyPressEvent(event)
