"""Organize Pages editor: page thumbnails to drag into order, turn and remove.

It writes the tool's `order` option ("3, 1-2, 4@90"); typing in that field
directly still works, but the thumbnails don't follow typed changes.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pymupdf
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QImage, QPixmap, QTransform
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QListView, QListWidget,
                               QListWidgetItem, QPushButton, QVBoxLayout, QWidget)

from pdfdesk.gui.option_widgets import OptionForm
from pdfdesk.gui.visual import VisualEditor

THUMB = QSize(110, 150)
PAGE_ROLE = Qt.ItemDataRole.UserRole           # (0-based page, extra turn)
PIXMAP_ROLE = Qt.ItemDataRole.UserRole + 1     # the unturned thumbnail


def order_text(items: Sequence[tuple[int, int]]) -> str:
    """[(0, 0), (1, 0), (2, 0), (4, 90)] → "1-3, 5@90": runs of following pages with
    the same turn become ranges (also backwards: "7-5")."""
    parts: list[str] = []
    i = 0
    while i < len(items):
        start, turn = items[i]
        j = i
        step = 0
        if i + 1 < len(items) and items[i + 1][1] == turn and abs(items[i + 1][0] - start) == 1:
            step = items[i + 1][0] - start
            while (j + 1 < len(items) and items[j + 1][1] == turn
                   and items[j + 1][0] == items[j][0] + step):
                j += 1
        end = items[j][0]
        text = f"{start + 1}" if j == i else f"{start + 1}-{end + 1}"
        parts.append(text + (f"@{turn}" if turn else ""))
        i = j + 1
    return ", ".join(parts)


def render_thumbnail(page: pymupdf.Page, size: QSize = THUMB) -> QPixmap:
    """The page as the reader sees it, fitted into `size`."""
    zoom = min(size.width() / page.rect.width, size.height() / page.rect.height)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    image = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888)
    return QPixmap.fromImage(image.copy())       # copy: `pix` owns the bytes


class OrganizeEditor(VisualEditor):
    title = "Pages"

    def __init__(self, form: OptionForm, parent: QWidget | None = None) -> None:
        super().__init__(form, parent)
        self.message = QLabel("Add a PDF to see its pages here.")
        self.message.setObjectName("editorMessage")
        self.pages = QListWidget()
        self.pages.setViewMode(QListView.ViewMode.IconMode)
        self.pages.setIconSize(THUMB)
        self.pages.setGridSize(QSize(THUMB.width() + 24, THUMB.height() + 36))
        self.pages.setResizeMode(QListView.ResizeMode.Adjust)
        self.pages.setMovement(QListView.Movement.Snap)
        self.pages.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.pages.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.pages.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.pages.setMinimumHeight(THUMB.height() + 60)
        self.pages.setToolTip("Drag pages into a new order. Select pages to turn or remove.")
        model = self.pages.model()
        for signal in (model.rowsMoved, model.rowsInserted, model.rowsRemoved,
                       model.layoutChanged):
            signal.connect(self._write_order)

        self.left_button = QPushButton("Turn left")
        self.right_button = QPushButton("Turn right")
        self.remove_button = QPushButton("Remove")
        self.reset_button = QPushButton("Start over")
        self.left_button.clicked.connect(lambda: self.turn(-90))
        self.right_button.clicked.connect(lambda: self.turn(90))
        self.remove_button.clicked.connect(self.remove_selected)
        self.reset_button.clicked.connect(lambda: self.load(self._paths))
        self.pages.itemSelectionChanged.connect(self._update_buttons)

        buttons = QHBoxLayout()
        for button in (self.left_button, self.right_button, self.remove_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        buttons.addWidget(self.reset_button)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.message)
        column.addWidget(self.pages)
        column.addLayout(buttons)
        self._paths: list[Path] = []
        self._loading = False
        self.load([])

    # ---- loading ----
    def load(self, paths: Sequence[Path]) -> None:
        self._paths = list(paths)
        self._loading = True
        self.pages.clear()
        try:
            if not self._paths:
                self._show_message("Add a PDF to see its pages here.")
                return
            try:
                with pymupdf.open(self._paths[0]) as doc:
                    if doc.needs_pass:
                        self._show_message("This PDF is locked: unlock it first to see "
                                           "its pages.")
                        return
                    for page in doc:
                        item = QListWidgetItem()
                        item.setData(PAGE_ROLE, (page.number, 0))
                        item.setData(PIXMAP_ROLE, render_thumbnail(page))
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDropEnabled)
                        self._decorate(item)
                        self.pages.addItem(item)
            except Exception as exc:              # unreadable: the run reports it fully
                self._show_message(f"Can't show the pages: {exc}")
                return
            self.message.hide()
            self.pages.show()
        finally:
            self._loading = False
        self._write_order()

    def _show_message(self, text: str) -> None:
        self.message.setText(text)
        self.message.show()
        self.pages.hide()
        self._update_buttons()

    def _decorate(self, item: QListWidgetItem) -> None:
        index, turn = item.data(PAGE_ROLE)
        pixmap: QPixmap = item.data(PIXMAP_ROLE)
        if turn:
            pixmap = pixmap.transformed(QTransform().rotate(turn))
        item.setIcon(QIcon(pixmap))
        item.setText(f"{index + 1}" + (f"  ↻{turn}°" if turn else ""))

    # ---- editing ----
    def items(self) -> list[tuple[int, int]]:
        return [self.pages.item(row).data(PAGE_ROLE) for row in range(self.pages.count())]

    def turn(self, degrees: int) -> None:
        for item in self.pages.selectedItems():
            index, turn = item.data(PAGE_ROLE)
            item.setData(PAGE_ROLE, (index, (turn + degrees) % 360))
            self._decorate(item)
        self._write_order()

    def remove_selected(self) -> None:
        doomed = self.pages.selectedItems()
        if len(doomed) >= self.pages.count():
            return                                # a PDF needs at least one page
        for item in doomed:
            self.pages.takeItem(self.pages.row(item))
        self._write_order()

    def _update_buttons(self) -> None:
        selected = bool(self.pages.selectedItems()) and self.pages.isVisibleTo(self)
        for button in (self.left_button, self.right_button):
            button.setEnabled(selected)
        self.remove_button.setEnabled(selected and len(self.pages.selectedItems())
                                      < self.pages.count())
        self.reset_button.setEnabled(bool(self._paths))

    def _write_order(self, *args: object) -> None:
        if self._loading:
            return
        items = self.items()
        self.set_option("order", order_text(items) if items else None)
        self._update_buttons()
