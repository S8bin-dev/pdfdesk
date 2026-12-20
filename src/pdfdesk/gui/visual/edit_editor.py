"""Edit PDF editor: click on the preview to place text, drag to draw white-out
or a box. Each one is appended to the tool's `edits` JSON (one item per line);
the preview shows every item the JSON holds, typed ones included.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QVBoxLayout, QWidget)

from pdfdesk.core.edit import parse_edits
from pdfdesk.core.errors import OptionError
from pdfdesk.gui.option_widgets import OptionForm
from pdfdesk.gui.visual import VisualEditor
from pdfdesk.gui.visual.page_view import MM, Overlay, PageView

MODES = {"Text": "text", "White-out": "whiteout", "Box": "rect"}
ITEM_COLOR = QColor("#0c6cc1")


def edits_json(items: list[dict]) -> str | None:
    """The items as a JSON list, one item per line (readable in the form)."""
    if not items:
        return None
    return "[\n" + ",\n".join("  " + json.dumps(item) for item in items) + "\n]"


class EditPdfEditor(VisualEditor):
    title = "Preview"

    def __init__(self, form: OptionForm, parent: QWidget | None = None) -> None:
        super().__init__(form, parent)
        self.view = PageView()
        self.view.clicked.connect(self.page_clicked)
        self.view.rect_drawn.connect(self.page_dragged)
        self.view.page_changed.connect(lambda _: self.refresh())
        self.mode = QComboBox()
        self.mode.addItems(list(MODES))
        self.mode.currentTextChanged.connect(self._update_hint)
        self.text = QLineEdit()
        self.text.setPlaceholderText("Text to add")
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.undo_button = QPushButton("Undo last")
        self.clear_button = QPushButton("Clear all")
        self.undo_button.clicked.connect(self.undo)
        self.clear_button.clicked.connect(lambda: self.set_option("edits", None))
        tools = QHBoxLayout()
        tools.addWidget(QLabel("Add:"))
        tools.addWidget(self.mode)
        tools.addWidget(self.text, 3)
        tools.addStretch(1)                 # takes the room when the text field is hidden
        tools.addWidget(self.undo_button)
        tools.addWidget(self.clear_button)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.addLayout(tools)
        column.addWidget(self.hint)
        column.addWidget(self.view)
        form.changed.connect(self.refresh)
        self._update_hint()
        self.load([])

    def load(self, paths: Sequence[Path]) -> None:
        self.view.set_document(Path(paths[0]) if paths else None)
        self.refresh()

    def _update_hint(self, *args: object) -> None:
        kind = MODES[self.mode.currentText()]
        self.text.setVisible(kind == "text")
        self.hint.setText("Type the text, then click where it should start."
                          if kind == "text" else
                          "Drag over the page to draw it. White-out hides what's under it; "
                          "to remove content for good, use Redact PDF.")

    # ---- the JSON in the form ----
    def items(self) -> list[dict] | None:
        """The current edits, or None if the form holds text that isn't a JSON list."""
        raw = self.form.widgets["edits"].raw_value()
        if not raw:
            return []
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return None
        data = [data] if isinstance(data, dict) else data
        return data if isinstance(data, list) else None

    def _append(self, item: dict) -> bool:
        items = self.items()
        if items is None:
            self.hint.setText("Fix the Edits text below first (it isn't a valid JSON list).")
            return False
        self.set_option("edits", edits_json(items + [item]))
        return True

    def page_clicked(self, index: int, point: QPointF) -> None:
        if MODES[self.mode.currentText()] != "text":
            return
        text = self.text.text().strip()
        if not text:
            self.hint.setText("Type the text to add first, then click on the page.")
            return
        self._append({"page": index + 1, "type": "text", "x": round(point.x(), 1),
                      "y": round(point.y(), 1), "text": text})

    def page_dragged(self, index: int, rect: QRectF) -> None:
        kind = MODES[self.mode.currentText()]
        if kind == "text":
            self.page_clicked(index, rect.topLeft())
            return
        item = {"page": index + 1, "type": kind, "x": round(rect.left(), 1),
                "y": round(rect.top(), 1), "w": round(rect.width(), 1),
                "h": round(rect.height(), 1)}
        if kind == "rect":
            item["color"] = "red"
        self._append(item)

    def undo(self) -> None:
        items = self.items()
        if items:
            self.set_option("edits", edits_json(items[:-1]))

    # ---- preview ----
    def refresh(self, *args: object) -> None:
        items = self.items()
        self.undo_button.setEnabled(bool(items))
        self.clear_button.setEnabled(bool(self.form.widgets["edits"].raw_value()))
        if self.view.doc is None or not items:
            self.view.set_overlays([])
            return
        try:
            parsed = parse_edits(json.dumps(items))
        except OptionError:
            self.view.set_overlays([])        # the form shows what's wrong
            return
        overlays = []
        for item in parsed:
            try:
                pages = item.pages.resolve(self.view.page_count)
            except OptionError:
                continue
            v = item.values
            x, y = v.get("x", v.get("x1", 0)) / MM, v.get("y", v.get("y1", 0)) / MM
            if item.kind in ("rect", "whiteout"):
                rect = QRectF(x, y, v["w"] / MM, v["h"] / MM)
                label = "white-out" if item.kind == "whiteout" else ""
            else:
                rect = QRectF(x, y, 0, 0)
                label = str(v.get("text", item.kind)) if item.kind == "text" else item.kind
            overlays += [Overlay(index, rect, ITEM_COLOR, filled=item.kind == "whiteout",
                                 label=label) for index in pages]
        self.view.set_overlays(overlays)
