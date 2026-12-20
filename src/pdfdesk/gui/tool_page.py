"""The page for one tool: files → options → save to → Run.

Everything on it is generated from the tool's registry metadata (`ToolSpec`):
the file list from `spec.inputs`, the form from `spec.options`, the output
field from `spec.output`. No tool has page code of its own.

Run calls `runner.run_tool` directly, the same path as the CLI. Phase 3b runs
it on the GUI thread with a busy cursor; 3c moves it to a worker thread with
progress and Cancel.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from pdfdesk.core.errors import OptionError
from pdfdesk.core.registry import ToolSpec
from pdfdesk.core.runner import ToolResult, default_output, run_tool
from pdfdesk.gui import messages
from pdfdesk.gui.option_widgets import OptionForm
from pdfdesk.gui.widgets.file_list import FileList, local_paths
from pdfdesk.gui.widgets.output_picker import OutputPicker
from pdfdesk.gui.widgets.tool_card import CATEGORY_COLORS, DEFAULT_COLOR

TOOL_PAGE_QSS = """
QLabel#toolTitle { font-size: 18pt; font-weight: bold; }
QLabel#toolDescription { font-size: 11pt; }
QLabel#toolInputs, QLabel#status { color: palette(placeholder-text); }
QLabel#sectionHeader { font-size: 12pt; font-weight: bold; }
QPushButton#backButton { padding: 5px 12px; }
QPushButton#runButton {
    padding: 7px 28px;
    font-weight: bold;
    border-radius: 6px;
    background: palette(highlight);
    color: palette(highlighted-text);
    border: 1px solid palette(highlight);
}
QPushButton#runButton:disabled {
    background: palette(button);
    color: palette(placeholder-text);
    border: 1px solid palette(mid);
}
"""


def _section(title: str, body: QWidget) -> QWidget:
    box = QWidget()
    column = QVBoxLayout(box)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(8)
    heading = QLabel(title)
    heading.setObjectName("sectionHeader")
    column.addWidget(heading)
    column.addWidget(body)
    return box


class ToolPage(QWidget):
    """Emits `back_requested` from the Back button, Esc or Alt+Left."""

    back_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setStyleSheet(TOOL_PAGE_QSS)
        self.setAcceptDrops(True)
        self.spec: ToolSpec | None = None
        self.files: FileList | None = None
        self.form: OptionForm | None = None
        self.output: OutputPicker | None = None
        self._last_result = ""          # "Saved …" after a successful run

        self.back_button = QPushButton("\u2190  All tools")
        self.back_button.setObjectName("backButton")
        self.back_button.setToolTip("Back to all tools (Esc)")
        self.back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_button.clicked.connect(self.back_requested)

        self.category = QLabel()
        self.category.setObjectName("toolCategory")
        self.title = QLabel()
        self.title.setObjectName("toolTitle")
        self.description = QLabel()
        self.description.setObjectName("toolDescription")
        self.description.setWordWrap(True)
        self.inputs = QLabel()
        self.inputs.setObjectName("toolInputs")

        # The body (files, options, output) is rebuilt for each tool, inside a scroll area.
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.body: QWidget | None = None

        self.status = QLabel()
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        self.run_button = QPushButton("Run")
        self.run_button.setObjectName("runButton")
        self.run_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.run_button.setEnabled(False)
        self.run_button.clicked.connect(self.run)

        top = QHBoxLayout()
        top.addWidget(self.back_button)
        top.addStretch(1)
        bottom = QHBoxLayout()
        bottom.addWidget(self.status, 1)
        bottom.addWidget(self.run_button)

        page = QVBoxLayout(self)
        page.setContentsMargins(24, 20, 24, 20)
        page.setSpacing(6)
        page.addLayout(top)
        page.addSpacing(10)
        page.addWidget(self.category)
        page.addWidget(self.title)
        page.addWidget(self.description)
        page.addWidget(self.inputs)
        page.addSpacing(14)
        page.addWidget(self.scroll, 1)
        page.addSpacing(8)
        page.addLayout(bottom)

        for keys in (QKeySequence(Qt.Key.Key_Escape), QKeySequence(QKeySequence.StandardKey.Back)):
            QShortcut(keys, self, self.back_requested.emit)
        QShortcut(QKeySequence("Ctrl+Return"), self, self.run)

    # ---- building ----
    def set_tool(self, spec: ToolSpec) -> None:
        """Show `spec`'s page. Reopening the same tool keeps what was entered."""
        if self.spec is not None and spec.id == self.spec.id:
            return
        self.spec = spec
        color = CATEGORY_COLORS.get(spec.category, DEFAULT_COLOR)
        self.category.setText(spec.category.upper())
        self.category.setStyleSheet(f"color: {color}; font-weight: bold; letter-spacing: 1px;")
        self.title.setText(spec.name)
        self.description.setText(spec.description)
        self.inputs.setText(f"Takes {spec.inputs.describe_count()}.")
        self._last_result = ""
        self._build_body(spec)
        self._update_run()

    def _build_body(self, spec: ToolSpec) -> None:
        self.files = FileList(spec.inputs)
        self.files.files_changed.connect(self._files_changed)
        self.output = OutputPicker(spec)
        self.output.changed.connect(self._update_run)

        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 8, 0)
        column.setSpacing(22)
        column.addWidget(_section("Files", self.files))
        if spec.options:
            self.form = OptionForm(spec.options)
            self.form.changed.connect(self._update_run)
            column.addWidget(_section("Options", self.form))
        else:
            self.form = None
        column.addWidget(_section("Save to", self.output))
        column.addStretch(1)

        old = self.scroll.takeWidget()
        if old is not None:
            old.deleteLater()
        self.scroll.setWidget(body)
        self.body = body

    # ---- state ----
    def problems(self) -> list[str]:
        """What stops Run, in the order the page shows things. Empty = ready."""
        if self.spec is None or self.files is None or self.output is None:
            return ["Choose a tool."]
        found = []
        if not self.files.count_ok():
            found.append(f"Add {self.spec.inputs.describe_count()}.")
        if self.form is not None:
            found.extend(self.form.errors().values())
        if self.output.path() is None:
            found.append("Choose where to save the result.")
        return found

    def _files_changed(self) -> None:
        paths = self.files.paths()
        self.output.suggest(default_output(self.spec, paths) if paths else None)
        self._last_result = ""
        self._update_run()

    def _update_run(self) -> None:
        """Enable Run when nothing is missing. The status line shows the first
        problem, else the last run's result, else "Ready."."""
        problems = self.problems()
        self.run_button.setEnabled(not problems)
        self.run_button.setToolTip("\n".join(problems) if problems else f"Run {self.spec.name}")
        self.status.setText(problems[0] if problems else (self._last_result or "Ready."))

    # ---- running ----
    def run(self) -> ToolResult | None:
        """Run the tool with what's on the page. Returns the result, or None if
        nothing ran (not ready, the user declined to replace, or an error)."""
        if self.problems():
            return None
        spec, output = self.spec, self.output.path()
        inputs = self.files.paths()
        options = self.form.raw_values() if self.form is not None else {}

        overwrite = output.exists()
        if overwrite and not messages.confirm_overwrite(self, output, spec.output_is_dir):
            return None

        self.run_button.setEnabled(False)
        self.status.setText(f"Running {spec.name}\u2026")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()                 # paint the status before blocking
        result = None
        try:
            result = run_tool(spec, inputs, output, options, overwrite=overwrite)
        except Exception as exc:                     # noqa: BLE001 - every error is shown
            QApplication.restoreOverrideCursor()
            if (isinstance(exc, OptionError) and self.form is not None
                    and exc.option in self.form.widgets):
                self.form.show_error(exc.option, exc.message)
            self._last_result = ""
            messages.show_error(self, exc)
        else:
            QApplication.restoreOverrideCursor()
            self._last_result = self._describe(result, output)
            # The old suggestion exists now: suggest the next free name (unless user-chosen).
            self.output.suggest(default_output(spec, inputs))
        self._update_run()
        return result

    def _describe(self, result: ToolResult, output: Path) -> str:
        seconds = f"{result.seconds:.1f} s"
        if self.spec.output_is_dir:
            n = len(result.outputs)
            return f"Saved {n} file{'s' if n != 1 else ''} in {output.name}/ ({seconds})."
        return f"Saved {result.outputs[0].name} ({seconds})."

    # ---- drops anywhere on the page go to the file list ----
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self.files is not None and local_paths(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = local_paths(event.mimeData())
        if self.files is not None and paths:
            event.acceptProposedAction()
            self.files.add_paths(paths)
