"""PDFDesk's application style: Fusion, with a few of its icons replaced.

Fusion takes some standard icons from the desktop's icon theme. On Pop!_OS the
line edits' clear button is `edit-clear`, a broom, drawn in a fixed colour that
is hard to see in dark mode. `PdfDeskStyle` draws a plain ✕ instead, painted
with the palette's placeholder-text colour *when it is drawn*, so it follows a
light/dark switch without any restyling.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QGuiApplication, QIcon, QIconEngine, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QProxyStyle, QStyle, QStyleFactory


class CrossIconEngine(QIconEngine):
    """A ✕ in the current palette's placeholder-text colour."""

    def paint(self, painter: QPainter, rect: QRect, mode: QIcon.Mode, state: QIcon.State) -> None:
        palette = QGuiApplication.palette()
        group = (QPalette.ColorGroup.Disabled if mode == QIcon.Mode.Disabled
                 else QPalette.ColorGroup.Active)
        pen = QPen(palette.color(group, QPalette.ColorRole.PlaceholderText),
                   max(1.5, rect.width() / 9))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(pen)
        margin = round(min(rect.width(), rect.height()) * 0.3)
        box = rect.adjusted(margin, margin, -margin, -margin)
        painter.drawLine(box.topLeft(), box.bottomRight())
        painter.drawLine(box.topRight(), box.bottomLeft())
        painter.restore()

    def pixmap(self, size: QSize, mode: QIcon.Mode, state: QIcon.State) -> QPixmap:
        pixmap = QPixmap(size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        self.paint(painter, QRect(QPoint(0, 0), size), mode, state)
        painter.end()
        return pixmap

    def clone(self) -> QIconEngine:
        return CrossIconEngine()


class PdfDeskStyle(QProxyStyle):
    """Fusion, with our own clear-button icon."""

    def __init__(self) -> None:
        super().__init__(QStyleFactory.create("Fusion"))

    def standardIcon(self, standard_icon, option=None, widget=None) -> QIcon:
        if standard_icon == QStyle.StandardPixmap.SP_LineEditClearButton:
            return QIcon(CrossIconEngine())
        return super().standardIcon(standard_icon, option, widget)
