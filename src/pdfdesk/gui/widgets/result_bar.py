"""The bar shown after a successful run: what was saved, plus what to do next.

    ✓ Saved report-rotate.pdf (0.1 s).        [Open] [Show in folder] [Use in ▾]

It sits above the Run row; the form stays visible so you can change an option
and run again. The tool page hides it as soon as files, options or the output
change, so it never describes a result that no longer matches the form.

"Use in" lists only the tools that accept the output files (their kind and
count), and emits `use_output(tool_id, paths)` when one is picked.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QWidget

from pdfdesk.core.registry import ToolSpec
from pdfdesk.gui import desktop, theme

# $success is filled in by theme.set_style (a light or dark variant).
RESULT_BAR_QSS = """
QFrame#resultBar {
    background: palette(alternate-base);
    border: 1px solid palette(mid);
    border-radius: 6px;
}
QLabel#resultIcon { color: $success; font-size: 14pt; font-weight: bold; }
QLabel#resultText { font-weight: bold; }
"""


def compatible_tools(tools: Iterable[ToolSpec], kind: str, count: int) -> list[ToolSpec]:
    """The tools that take `count` files of `kind` ("pdf", "image", …), in the
    order given. The tool that made the files is included (e.g. rotate again)."""
    return [spec for spec in tools
            if spec.inputs.kind == kind and spec.inputs.min <= count
            and (spec.inputs.max is None or count <= spec.inputs.max)]


class ResultBar(QFrame):
    """`show_result(...)` fills and shows it; `hide()` clears it. `tools` are
    the candidates for "Use in"."""

    use_output = Signal(str, list)          # (tool id, output paths)

    def __init__(self, tools: Sequence[ToolSpec] = (), parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("resultBar")
        theme.set_style(self, RESULT_BAR_QSS)
        self.tools = list(tools)
        self.output: Path | None = None
        self.files: list[Path] = []

        icon = QLabel("\u2713")
        icon.setObjectName("resultIcon")
        self.label = QLabel()
        self.label.setObjectName("resultText")
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.open_button = QPushButton("Open")
        self.open_button.clicked.connect(self.open_output)
        self.folder_button = QPushButton("Show in folder")
        self.folder_button.clicked.connect(self.show_output_in_folder)
        self.use_menu = QMenu(self)
        self.use_button = QPushButton("Use in")    # a push button with a menu: same size as
        self.use_button.setMenu(self.use_menu)     # its neighbours, arrow drawn beside the text

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 6, 8, 6)
        row.setSpacing(8)
        row.addWidget(icon)
        row.addWidget(self.label, 1)
        row.addWidget(self.open_button)
        row.addWidget(self.folder_button)
        row.addWidget(self.use_button)
        self.hide()

    def show_result(self, text: str, output: Path, files: Sequence[Path] = (),
                    kind: str = "pdf") -> None:
        """`output` is what the run wrote: a file, or a folder. `files` are the
        files it produced (`ToolResult.outputs`), all of `kind`."""
        self.output = Path(output)
        self.files = [Path(f) for f in files]
        self.label.setText(text)
        what = "folder" if self.output.is_dir() else "file"
        self.open_button.setToolTip(f"Open {self.output.name} ({what})")
        self.folder_button.setToolTip(f"Show {self.output.name} in the file manager")

        self.use_menu.clear()
        for spec in compatible_tools(self.tools, kind, len(self.files)):
            action = self.use_menu.addAction(spec.name)
            action.setToolTip(spec.description)
            action.triggered.connect(lambda _=False, tool_id=spec.id: self._use_in(tool_id))
        n = len(self.files)
        self.use_button.setToolTip(f"Open another tool with {'this file' if n == 1 else f'these {n} files'}")
        self.use_button.setVisible(not self.use_menu.isEmpty())
        self.show()

    def _use_in(self, tool_id: str) -> None:
        self.use_output.emit(tool_id, list(self.files))

    def open_output(self) -> None:
        if self.output is not None:
            desktop.open_path(self.output)

    def show_output_in_folder(self) -> None:
        if self.output is not None:
            desktop.show_in_folder(self.output)
