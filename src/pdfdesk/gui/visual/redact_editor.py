"""Redact PDF editor: drag boxes over a page preview; see what Search will hit.

Boxes are added to the tool's `areas` option ("page: x0,y0,x1,y1" in mm). The
preview re-reads `areas`, `search` and `regex` whenever the form changes, so
typed values show too: areas as dark boxes, search hits as red outlines.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from pdfdesk.core.errors import OptionError
from pdfdesk.core.security import parse_areas, search_hits
from pdfdesk.gui.option_widgets import OptionForm
from pdfdesk.gui.visual import VisualEditor
from pdfdesk.gui.visual.page_view import MM, Overlay, PageView

AREA_COLOR = QColor(0, 0, 0)
HIT_COLOR = QColor("#e5484d")


def area_line(index: int, rect: QRectF) -> str:
    """'2: 10.0,20.0,80.0,30.0' for a box (mm) on page `index` (0-based)."""
    return (f"{index + 1}: {rect.left():.1f},{rect.top():.1f},"
            f"{rect.right():.1f},{rect.bottom():.1f}")


class RedactEditor(VisualEditor):
    title = "Preview"

    def __init__(self, form: OptionForm, parent: QWidget | None = None) -> None:
        super().__init__(form, parent)
        self.view = PageView()
        self.view.rect_drawn.connect(self.add_area)
        self.view.page_changed.connect(lambda _: self.refresh())
        self.hint = QLabel("Drag a box over anything to black it out. Words from Search "
                           "are outlined in red.")
        self.hint.setWordWrap(True)
        self.undo_button = QPushButton("Undo last box")
        self.clear_button = QPushButton("Clear boxes")
        self.undo_button.clicked.connect(self.undo_area)
        self.clear_button.clicked.connect(lambda: self.set_option("areas", None))
        buttons = QHBoxLayout()
        buttons.addWidget(self.hint, 1)
        buttons.addWidget(self.undo_button)
        buttons.addWidget(self.clear_button)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.view)
        column.addLayout(buttons)
        self.hits_on_page = 0
        form.changed.connect(self.refresh)
        self.load([])

    def load(self, paths: Sequence[Path]) -> None:
        self.view.set_document(Path(paths[0]) if paths else None)
        self.refresh()

    # ---- areas ----
    def _area_lines(self) -> list[str]:
        text = self.form.widgets["areas"].raw_value() or ""
        return [line for line in re.split(r"[;\n]", text) if line.strip()]

    def add_area(self, index: int, rect: QRectF) -> None:
        lines = self._area_lines() + [area_line(index, rect)]
        self.set_option("areas", "\n".join(lines))

    def undo_area(self) -> None:
        lines = self._area_lines()[:-1]
        self.set_option("areas", "\n".join(lines) or None)

    # ---- preview ----
    def refresh(self, *args: object) -> None:
        has_doc = self.view.doc is not None
        overlays: list[Overlay] = []
        if has_doc:
            overlays += self._areas()
            overlays += self._hits()
        self.view.set_overlays(overlays)
        boxes = len(self._area_lines())
        self.undo_button.setEnabled(boxes > 0)
        self.clear_button.setEnabled(boxes > 0)

    def _areas(self) -> list[Overlay]:
        try:
            areas = parse_areas(self.form.widgets["areas"].raw_value() or "",
                                self.view.page_count)
        except OptionError:
            return []                        # half-typed: the form shows the error
        return [Overlay(index, QRectF(QPointF(r.x0, r.y0), QPointF(r.x1, r.y1)), AREA_COLOR,
                        filled=True)
                for index, rects in areas.items() for r in rects]

    def _hits(self) -> list[Overlay]:
        """Search hits on the page showing (only: searching is per page)."""
        text = self.form.widgets["search"].raw_value() or ""
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        patterns: list[re.Pattern] = []
        if self.form.widgets["regex"].raw_value():
            try:
                patterns = [re.compile(line) for line in lines]
            except re.error:
                return []
            lines = []
        page = self.view.doc[self.view.index]
        found = search_hits(page, lines, patterns) if (lines or patterns) else []
        self.hits_on_page = len(found)
        overlays = []
        for rect in found:
            seen = rect * page.rotation_matrix          # as the reader sees it
            overlays.append(Overlay(self.view.index,
                                    QRectF(QPointF(seen.x0 / MM, seen.y0 / MM),
                                           QPointF(seen.x1 / MM, seen.y1 / MM)), HIT_COLOR))
        return overlays
