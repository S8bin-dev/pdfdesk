"""The input files of a tool: add (dialog or drag-and-drop), reorder, remove.

Built from the tool's `FileSpec`: it accepts only that kind's extensions, a
single-file tool keeps one file (a new one replaces it), and multi-file tools
can be reordered by dragging or with Move up / Move down.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from PySide6.QtCore import QFileInfo, QMimeData, Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QFileIconProvider, QHBoxLayout,
                               QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout,
                               QWidget)

from pdfdesk.core.registry import FileSpec
from pdfdesk.gui.option_widgets import file_filter

PATH_ROLE = Qt.ItemDataRole.UserRole


def local_paths(mime: QMimeData) -> list[Path]:
    """The local files in a drag (file-manager drops carry file:// URLs)."""
    if not mime.hasUrls():
        return []
    return [Path(url.toLocalFile()) for url in mime.urls() if url.isLocalFile()]


def kind_noun(fs: FileSpec) -> str:
    return "PDF" if fs.kind == "pdf" else fs.kind


def a_or_an(noun: str) -> str:
    """ "a PDF", "an image"."""
    return f"{'an' if noun[:1].lower() in 'aeiou' else 'a'} {noun}"


class _DropList(QListWidget):
    """A list that takes files dropped from outside and, if allowed, reorders by drag."""

    paths_dropped = Signal(list)
    reordered = Signal()

    def __init__(self, placeholder: str, *, reorderable: bool) -> None:
        super().__init__()
        self.placeholder = placeholder
        self.setAcceptDrops(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setAlternatingRowColors(True)
        if reorderable:
            self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
            self.setDefaultDropAction(Qt.DropAction.MoveAction)
        else:
            self.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)

    def _is_external(self, event: QDragEnterEvent | QDragMoveEvent | QDropEvent) -> bool:
        return event.source() is not self and bool(local_paths(event.mimeData()))

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._is_external(event):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if self._is_external(event):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        if self._is_external(event):
            event.acceptProposedAction()
            self.paths_dropped.emit(local_paths(event.mimeData()))
        else:
            super().dropEvent(event)          # internal move
            self.reordered.emit()

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        if self.count() == 0:
            painter = QPainter(self.viewport())
            painter.setPen(self.palette().placeholderText().color())
            painter.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter,
                             self.placeholder)


class FileList(QWidget):
    """Emits `files_changed` whenever the list or its order changes."""

    files_changed = Signal()

    def __init__(self, spec: FileSpec, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.spec = spec
        self._last_dir = ""
        self._icons = QFileIconProvider()
        noun = kind_noun(spec)
        many = spec.multiple

        add_text = "Add files\u2026" if many else "Choose file\u2026"
        self.list = _DropList(f"Drop {noun} file{'s' if many else ''} here, "
                              f"or click {add_text}", reorderable=many)
        if many:
            self.list.setMinimumHeight(130)
            self.list.setMaximumHeight(240)
        else:
            self.list.setFixedHeight(48)           # room for one file
        self.list.paths_dropped.connect(self.add_paths)
        self.list.reordered.connect(self.files_changed)
        self.list.itemSelectionChanged.connect(self._update_buttons)

        self.add_button = QPushButton(add_text)
        self.add_button.clicked.connect(self.open_dialog)
        self.remove_button = QPushButton("Remove")
        self.remove_button.clicked.connect(self.remove_selected)
        self.up_button = QPushButton("Move up")
        self.up_button.clicked.connect(lambda: self.move_selected(-1))
        self.down_button = QPushButton("Move down")
        self.down_button.clicked.connect(lambda: self.move_selected(+1))
        self.clear_button = QPushButton("Clear")
        self.clear_button.clicked.connect(self.clear)
        for button in (self.up_button, self.down_button):
            button.setVisible(many)

        self.note = QLabel()
        self.note.setObjectName("fileNote")
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color: palette(placeholder-text);")
        self.note.hide()

        buttons = QHBoxLayout()
        for button in (self.add_button, self.remove_button, self.up_button, self.down_button,
                       self.clear_button):
            buttons.addWidget(button)
        buttons.addStretch(1)

        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.list)
        column.addLayout(buttons)
        column.addWidget(self.note)
        self._update_buttons()

    # ---- reading ----
    def paths(self) -> list[Path]:
        return [self.list.item(i).data(PATH_ROLE) for i in range(self.list.count())]

    def count_ok(self) -> bool:
        n = self.list.count()
        return n >= self.spec.min and (self.spec.max is None or n <= self.spec.max)

    # ---- changing ----
    def add_paths(self, paths: Iterable[Path | str]) -> None:
        """Add files that fit the spec; say which ones were skipped and why."""
        skipped: list[str] = []
        allowed = self.spec.extensions()
        noun = kind_noun(self.spec)
        added = False
        for raw in paths:
            path = Path(raw).expanduser()
            if path.is_dir():
                skipped.append(f"{path.name} (a folder)")
                continue
            if path.suffix.lower() not in allowed:
                skipped.append(f"{path.name} (not {a_or_an(noun)} file)")
                continue
            if not path.is_file():
                skipped.append(f"{path.name} (not found)")
                continue
            if self.spec.max == 1:
                self.list.clear()                  # single-file tool: replace
            elif path in self.paths():
                skipped.append(f"{path.name} (already in the list)")
                continue
            elif self.spec.max is not None and self.list.count() >= self.spec.max:
                skipped.append(f"{path.name} (at most {self.spec.max} files)")
                continue
            self._append(path)
            added = True

        if skipped:
            self.note.setText("Skipped: " + ", ".join(skipped) + ".")
            self.note.show()
        else:
            self.note.hide()
        if added:
            self._update_buttons()
            self.files_changed.emit()

    def remove_selected(self) -> None:
        rows = sorted((self.list.row(item) for item in self.list.selectedItems()), reverse=True)
        for row in rows:
            self.list.takeItem(row)
        if rows:
            self._update_buttons()
            self.files_changed.emit()

    def move_selected(self, delta: int) -> None:
        """Move the selected row up (-1) or down (+1)."""
        row = self.list.currentRow()
        target = row + delta
        if row < 0 or not 0 <= target < self.list.count():
            return
        item = self.list.takeItem(row)
        self.list.insertItem(target, item)
        self.list.setCurrentRow(target)
        self.files_changed.emit()

    def clear(self) -> None:
        if self.list.count():
            self.list.clear()
            self.note.hide()
            self._update_buttons()
            self.files_changed.emit()

    def open_dialog(self) -> None:
        noun = kind_noun(self.spec)
        filter_ = file_filter(self.spec.kind)
        if self.spec.multiple:
            paths, _ = QFileDialog.getOpenFileNames(self, f"Add {noun} files", self._last_dir,
                                                    filter_)
        else:
            path, _ = QFileDialog.getOpenFileName(self, f"Choose {a_or_an(noun)} file", self._last_dir,
                                                  filter_)
            paths = [path] if path else []
        if paths:
            self._last_dir = str(Path(paths[-1]).parent)
            self.add_paths(paths)

    # ---- internals ----
    def _append(self, path: Path) -> None:
        item = QListWidgetItem(self._icons.icon(QFileInfo(str(path))), path.name)
        item.setData(PATH_ROLE, path)
        item.setToolTip(str(path))
        self.list.addItem(item)
        self._last_dir = str(path.parent)

    def _update_buttons(self) -> None:
        has_items = self.list.count() > 0
        has_selection = bool(self.list.selectedItems())
        self.remove_button.setEnabled(has_selection)
        self.clear_button.setEnabled(has_items)
        self.up_button.setEnabled(has_selection and self.list.currentRow() > 0)
        self.down_button.setEnabled(has_selection
                                    and self.list.currentRow() < self.list.count() - 1)
