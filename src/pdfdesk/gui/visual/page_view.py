"""A page preview to point at: shows one page as the reader sees it, draws
overlays and reports drags (a box) and clicks (a point) in millimetres from
the page's visible top-left, the units the tools' options use (decision V3).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pymupdf
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QColor, QImage, QMouseEvent, QPainter, QPaintEvent, QPen, QPixmap)
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

MM = 72 / 25.4
CLICK_SLOP = 4                 # px: a drag shorter than this is a click


@dataclass
class Overlay:
    page: int                  # 0-based
    rect: QRectF               # mm, visible coordinates (a point: zero size)
    color: QColor
    filled: bool = False
    label: str = ""


class PageCanvas(QWidget):
    """The rendered page itself (PageView adds the navigation around it)."""

    rect_drawn = Signal(QRectF)          # mm
    clicked = Signal(QPointF)            # mm

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.pixmap: QPixmap | None = None
        self.zoom = 1.0                  # pixmap pixels per point
        self.overlays: list[Overlay] = []
        self._press: QPointF | None = None
        self._drag: QPointF | None = None
        self.setMouseTracking(False)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def sizeHint(self) -> QSize:
        return self.pixmap.size() if self.pixmap else QSize(400, 300)

    # ---- coordinates ----
    def _origin(self) -> QPointF:
        if self.pixmap is None:
            return QPointF(0, 0)
        return QPointF((self.width() - self.pixmap.width()) / 2, 0)

    def to_mm(self, point: QPointF) -> QPointF:
        local = point - self._origin()
        return QPointF(local.x() / self.zoom / MM, local.y() / self.zoom / MM)

    def to_px(self, point_mm: QPointF) -> QPointF:
        return QPointF(point_mm.x() * MM * self.zoom, point_mm.y() * MM * self.zoom) \
            + self._origin()

    def _page_box(self) -> QRectF:
        return QRectF(self._origin(), QPointF(self._origin().x() + self.pixmap.width(),
                                              self.pixmap.height()))

    def _clamp(self, point: QPointF) -> QPointF:
        box = self._page_box()
        return QPointF(min(max(point.x(), box.left()), box.right()),
                       min(max(point.y(), box.top()), box.bottom()))

    # ---- mouse ----
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self.pixmap is not None and event.button() == Qt.MouseButton.LeftButton:
            if self._page_box().contains(event.position()):
                self._press = event.position()
                self._drag = event.position()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._press is not None:
            self._drag = self._clamp(event.position())
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._press is None:
            return
        start, end = self._press, self._clamp(event.position())
        self._press = self._drag = None
        self.update()
        self.finish(start, end)

    def finish(self, start: QPointF, end: QPointF) -> None:
        """A press at `start` released at `end` (widget pixels): a click or a box."""
        if (end - start).manhattanLength() < CLICK_SLOP:
            self.clicked.emit(self.to_mm(start))
        else:
            self.rect_drawn.emit(QRectF(self.to_mm(start), self.to_mm(end)).normalized())

    # ---- drawing ----
    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        if self.pixmap is None:
            return
        painter.drawPixmap(self._origin(), self.pixmap)
        painter.setPen(QPen(self.palette().mid().color(), 1))
        painter.drawRect(self._page_box().adjusted(0, 0, -1, -1))
        for overlay in self.overlays:
            top_left = self.to_px(overlay.rect.topLeft())
            box = QRectF(top_left, self.to_px(overlay.rect.bottomRight()))
            painter.setPen(QPen(overlay.color, 2))
            if overlay.filled:
                fill = QColor(overlay.color)
                fill.setAlpha(110)
                painter.fillRect(box, fill)
            if box.width() < 1 and box.height() < 1:
                painter.drawEllipse(top_left, 3, 3)
            else:
                painter.drawRect(box)
            if overlay.label:                  # above a box; to the right of a point
                point = box.width() < 1 and box.height() < 1
                painter.drawText(top_left + (QPointF(6, 12) if point else QPointF(4, -4)),
                                 overlay.label)
        if self._press is not None and self._drag is not None:
            painter.setPen(QPen(self.palette().highlight().color(), 1, Qt.PenStyle.DashLine))
            painter.drawRect(QRectF(self._press, self._drag).normalized())


class PageView(QWidget):
    """A page preview with Previous / Next. Overlays are set for all pages and
    drawn on the one showing; `rect_drawn` / `clicked` carry the page index."""

    rect_drawn = Signal(int, QRectF)
    clicked = Signal(int, QPointF)
    page_changed = Signal(int)

    def __init__(self, width: int = 460, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.fit_width = width
        self.doc: pymupdf.Document | None = None
        self.index = 0
        self._overlays: list[Overlay] = []
        self.canvas = PageCanvas()
        self.canvas.rect_drawn.connect(lambda r: self.rect_drawn.emit(self.index, r))
        self.canvas.clicked.connect(lambda p: self.clicked.emit(self.index, p))
        self.message = QLabel()
        self.message.setObjectName("editorMessage")
        self.message.setWordWrap(True)
        self.previous_button = QPushButton("◀ Previous")
        self.next_button = QPushButton("Next ▶")
        self.position = QLabel()
        self.previous_button.clicked.connect(lambda: self.go(self.index - 1))
        self.next_button.clicked.connect(lambda: self.go(self.index + 1))
        nav = QHBoxLayout()
        nav.addWidget(self.previous_button)
        nav.addStretch(1)
        nav.addWidget(self.position)
        nav.addStretch(1)
        nav.addWidget(self.next_button)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.message)
        column.addWidget(self.canvas, 0, Qt.AlignmentFlag.AlignHCenter)
        column.addLayout(nav)
        self.set_document(None)

    @property
    def page_count(self) -> int:
        return self.doc.page_count if self.doc is not None else 0

    def set_document(self, path: Path | None, empty_text: str = "Add a PDF to see it here.") -> None:
        if self.doc is not None:
            self.doc.close()
            self.doc = None
        problem = empty_text
        if path is not None:
            try:
                doc = pymupdf.open(path)
                if doc.needs_pass:
                    doc.close()
                    problem = "This PDF is locked: unlock it first to see its pages."
                elif doc.page_count == 0:
                    doc.close()
                    problem = "This PDF has no pages."
                else:
                    self.doc, problem = doc, ""
            except Exception as exc:              # unreadable: the run reports it fully
                problem = f"Can't show the pages: {exc}"
        self.message.setText(problem)
        self.message.setVisible(bool(problem))
        self.canvas.setVisible(self.doc is not None)
        self.index = 0
        self._render()

    def go(self, index: int) -> None:
        if self.doc is not None and 0 <= index < self.page_count and index != self.index:
            self.index = index
            self._render()
            self.page_changed.emit(index)

    def page_size_mm(self) -> tuple[float, float]:
        rect = self.doc[self.index].rect
        return rect.width / MM, rect.height / MM

    def set_overlays(self, overlays: list[Overlay]) -> None:
        self._overlays = overlays
        self.canvas.overlays = [o for o in overlays if o.page == self.index]
        self.canvas.update()

    def _render(self) -> None:
        has_doc = self.doc is not None
        for widget in (self.previous_button, self.next_button, self.position):
            widget.setVisible(has_doc and self.page_count > 1)
        if not has_doc:
            self.canvas.pixmap = None
            return
        page = self.doc[self.index]
        zoom = min(self.fit_width / page.rect.width, 1.6 * self.fit_width / page.rect.height)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        image = QImage(pix.samples, pix.width, pix.height, pix.stride,
                       QImage.Format.Format_RGB888)
        self.canvas.pixmap = QPixmap.fromImage(image.copy())
        self.canvas.zoom = zoom
        self.canvas.setFixedSize(self.canvas.pixmap.size())
        self.position.setText(f"Page {self.index + 1} of {self.page_count}")
        self.previous_button.setEnabled(self.index > 0)
        self.next_button.setEnabled(self.index < self.page_count - 1)
        self.set_overlays(self._overlays)
