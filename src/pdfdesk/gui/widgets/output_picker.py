"""Where a tool saves its result: a file, or a folder for multi-file outputs.

The field follows the suggested name (runner.default_output) until the user
types in it or picks a place with Change…; after that it's theirs.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLineEdit, QPushButton, QWidget

from pdfdesk.core.registry import ToolSpec
from pdfdesk.gui.option_widgets import file_filter


class OutputPicker(QWidget):
    changed = Signal()

    def __init__(self, spec: ToolSpec, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.spec = spec
        self.user_chosen = False

        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Add files to get a suggested "
                                     + ("folder" if spec.output_is_dir else "file name"))
        self.edit.setAccessibleName("Save to")
        self.edit.textEdited.connect(self._typed)        # only fires for the user's typing
        self.edit.textChanged.connect(self.changed)
        self.change_button = QPushButton("Change\u2026")
        self.change_button.clicked.connect(self.choose)

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.edit, 1)
        row.addWidget(self.change_button)

    def path(self) -> Path | None:
        text = self.edit.text().strip()
        return Path(text).expanduser() if text else None

    def suggest(self, path: Path | None) -> None:
        """Show the suggested output, unless the user has chosen their own."""
        if not self.user_chosen:
            self.edit.setText("" if path is None else str(path))

    def reset(self) -> None:
        """Follow suggestions again (e.g. after a successful run)."""
        self.user_chosen = False

    def choose(self) -> None:
        current = self.path()
        if self.spec.output_is_dir:
            # The output folder usually doesn't exist yet: pick where it goes, keep its name.
            start = str(current.parent) if current else ""
            parent = QFileDialog.getExistingDirectory(self, "Choose where to save the folder",
                                                      start)
            if not parent:
                return
            name = current.name if current else f"{self.spec.id}-output"
            chosen = Path(parent) / name
        else:
            # No replace question here: Run asks once, for typed names too.
            path, _ = QFileDialog.getSaveFileName(
                self, "Save as", str(current or ""), file_filter(self.spec.output.kind),
                options=QFileDialog.Option.DontConfirmOverwrite)
            if not path:
                return
            chosen = Path(path)
            allowed = self.spec.output.extensions()
            if chosen.suffix.lower() not in allowed:
                chosen = chosen.with_name(chosen.name + allowed[0])
        self.user_chosen = True
        self.edit.setText(str(chosen))

    def _typed(self, _text: str) -> None:
        self.user_chosen = True
