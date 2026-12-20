"""Sign PDF editor: draw a signature with the mouse, or type your name.

"Use this signature" saves it as a PNG with a transparent background (in a
temporary folder: `signature_dir`) and puts that file in the Signature option,
so the run is the same as with a picture you chose yourself (decision V5).
"""

from __future__ import annotations

import tempfile
import time
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QMouseEvent, QPainter,
                           QPainterPath, QPaintEvent, QPen)
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QPushButton, QTabWidget,
                               QVBoxLayout, QWidget)

from pdfdesk.gui.option_widgets import OptionForm
from pdfdesk.gui.visual import VisualEditor

INK = QColor("#1b1f4a")              # dark blue-black, like a pen
EXPORT_SCALE = 3                     # the PNG is drawn 3× the pad size: sharp when printed


def signature_dir() -> Path:
    """Where made signatures are saved (tests point it elsewhere)."""
    folder = Path(tempfile.gettempdir()) / "pdfdesk-signatures"
    folder.mkdir(exist_ok=True)
    return folder


def _new_signature_path() -> Path:
    return signature_dir() / f"signature-{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**6}.png"


class SignaturePad(QWidget):
    """A white area to sign on with the mouse (or a pen tablet)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(420, 150)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setToolTip("Sign here with the mouse")
        self.strokes: list[list[QPointF]] = []
        self.on_change = lambda: None

    def is_empty(self) -> bool:
        return not any(len(s) > 1 for s in self.strokes)

    def clear(self) -> None:
        self.strokes.clear()
        self.update()
        self.on_change()

    # Strokes are also added directly by tests: one list of points per pen-down.
    def add_stroke(self, points: Sequence[QPointF]) -> None:
        self.strokes.append(list(points))
        self.update()
        self.on_change()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.strokes.append([event.position()])

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton and self.strokes:
            self.strokes[-1].append(event.position())
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self.on_change()

    def _path(self) -> QPainterPath:
        path = QPainterPath()
        for stroke in self.strokes:
            if len(stroke) > 1:
                path.moveTo(stroke[0])
                for point in stroke[1:]:
                    path.lineTo(point)
        return path

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("white"))
        painter.setPen(QPen(QColor("#b0b4ba"), 1, Qt.PenStyle.DashLine))
        baseline = self.height() * 0.72
        painter.drawLine(QPointF(20, baseline), QPointF(self.width() - 20, baseline))
        painter.setPen(QPen(INK, 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin))
        painter.drawPath(self._path())

    def to_image(self) -> QImage:
        """The strokes on a transparent background, cropped to the ink, 3× size."""
        path = self._path()
        box = path.boundingRect().adjusted(-6, -6, 6, 6)
        image = QImage(int(box.width() * EXPORT_SCALE), int(box.height() * EXPORT_SCALE),
                       QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(EXPORT_SCALE, EXPORT_SCALE)
        painter.translate(-box.topLeft())
        painter.setPen(QPen(INK, 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin))
        painter.drawPath(path)
        painter.end()
        return image


def typed_signature(name: str) -> QImage:
    """`name` in a large italic handwriting-like font, transparent background."""
    font = QFont()
    font.setFamilies(["Z003", "URW Chancery L", "DejaVu Serif", "Serif"])
    font.setItalic(True)
    font.setPointSizeF(64)
    metrics = QFontMetricsF(font)
    box = metrics.tightBoundingRect(name).adjusted(-12, -12, 12, 12)
    image = QImage(int(box.width()), int(box.height()), QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setFont(font)
    painter.setPen(INK)
    painter.drawText(QPointF(-box.left(), -box.top()), name)
    painter.end()
    return image


class SignEditor(VisualEditor):
    title = "Signature"

    def __init__(self, form: OptionForm, parent: QWidget | None = None) -> None:
        super().__init__(form, parent)
        self.pad = SignaturePad()
        self.pad.on_change = self._update_buttons
        clear = QPushButton("Clear")
        clear.clicked.connect(self.pad.clear)
        draw_tab = QWidget()
        draw_column = QVBoxLayout(draw_tab)
        draw_column.addWidget(self.pad)
        draw_row = QHBoxLayout()
        draw_row.addWidget(QLabel("Sign above the line with the mouse."))
        draw_row.addStretch(1)
        draw_row.addWidget(clear)
        draw_column.addLayout(draw_row)

        self.name = QLineEdit()
        self.name.setPlaceholderText("Your name")
        self.name.textChanged.connect(self._update_buttons)
        type_tab = QWidget()
        type_column = QVBoxLayout(type_tab)
        type_column.addWidget(QLabel("Your name, written in a script font:"))
        type_column.addWidget(self.name)
        type_column.addStretch(1)

        self.tabs = QTabWidget()
        self.tabs.addTab(draw_tab, "Draw")
        self.tabs.addTab(type_tab, "Type")
        self.tabs.currentChanged.connect(self._update_buttons)
        self.use_button = QPushButton("Use this signature")
        self.use_button.clicked.connect(self.use_signature)
        self.saved = QLabel("Or choose a picture of your signature in Options.")
        self.saved.setObjectName("editorMessage")
        row = QHBoxLayout()
        row.addWidget(self.saved, 1)
        row.addWidget(self.use_button)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.tabs)
        column.addLayout(row)
        self._update_buttons()

    def load(self, paths: Sequence[Path]) -> None:
        """The signature doesn't depend on the PDF."""

    def _update_buttons(self, *args: object) -> None:
        drawing = self.tabs.currentIndex() == 0
        ready = not self.pad.is_empty() if drawing else bool(self.name.text().strip())
        self.use_button.setEnabled(ready)

    def use_signature(self) -> Path | None:
        """Save the drawn or typed signature and select it in the Signature option."""
        if not self.use_button.isEnabled():
            return None
        image = (self.pad.to_image() if self.tabs.currentIndex() == 0
                 else typed_signature(self.name.text().strip()))
        path = _new_signature_path()
        if not image.save(str(path), "PNG"):
            self.saved.setText("Couldn't save the signature picture.")
            return None
        self.set_option("signature", str(path))
        self.saved.setText(f"Using your signature ({path.name}).")
        return path
