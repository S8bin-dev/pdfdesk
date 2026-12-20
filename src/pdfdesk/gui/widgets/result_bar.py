"""The bar shown after a successful run: what was saved, plus what to do next.

    ✓ Saved report-rotate.pdf (0.1 s).        [Open] [Show in folder]

It sits above the Run row; the form stays visible so you can change an option
and run again. The tool page hides it as soon as files, options or the output
change, so it never describes a result that no longer matches the form.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from pdfdesk.gui import desktop

RESULT_BAR_QSS = """
QFrame#resultBar {
    background: palette(alternate-base);
    border: 1px solid palette(mid);
    border-radius: 6px;
}
QLabel#resultIcon { color: #2e9d4f; font-size: 14pt; font-weight: bold; }
QLabel#resultText { font-weight: bold; }
"""


class ResultBar(QFrame):
    """`show_result(text, output)` fills and shows it; `hide()` clears it."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("resultBar")
        self.setStyleSheet(RESULT_BAR_QSS)
        self.output: Path | None = None

        icon = QLabel("\u2713")
        icon.setObjectName("resultIcon")
        self.label = QLabel()
        self.label.setObjectName("resultText")
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.open_button = QPushButton("Open")
        self.open_button.clicked.connect(self.open_output)
        self.folder_button = QPushButton("Show in folder")
        self.folder_button.clicked.connect(self.show_output_in_folder)

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 6, 8, 6)
        row.setSpacing(8)
        row.addWidget(icon)
        row.addWidget(self.label, 1)
        row.addWidget(self.open_button)
        row.addWidget(self.folder_button)
        self.hide()

    def show_result(self, text: str, output: Path) -> None:
        """`output` is what the run wrote: a file, or a folder of files."""
        self.output = Path(output)
        self.label.setText(text)
        kind = "folder" if self.output.is_dir() else "file"
        self.open_button.setToolTip(f"Open {self.output.name} ({kind})")
        self.folder_button.setToolTip(f"Show {self.output.name} in the file manager")
        self.show()

    def open_output(self) -> None:
        if self.output is not None:
            desktop.open_path(self.output)

    def show_output_in_folder(self) -> None:
        if self.output is not None:
            desktop.show_in_folder(self.output)
