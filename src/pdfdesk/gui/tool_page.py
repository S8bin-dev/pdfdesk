"""The page for one tool: files → options → save to → Run.

Everything on it is generated from the tool's registry metadata (`ToolSpec`):
the file list from `spec.inputs`, the form from `spec.options`, the output
field from `spec.output`. No tool has page code of its own.

Run calls `runner.run_tool` (the same path as the CLI) in a worker process
through `worker.ToolWorker`, so the window stays responsive: a progress bar
follows the tool's progress reports, and Cancel stops it at the next one.
After a successful run the result bar offers Open, Show in folder and Use in.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from pdfdesk.core.errors import OptionError, ToolCancelled
from pdfdesk.core.registry import ToolSpec
from pdfdesk.core.runner import ToolResult, default_output
from pdfdesk.gui import messages, theme
from pdfdesk.gui.option_widgets import OptionForm
from pdfdesk.gui.visual import VisualEditor, editor_for
from pdfdesk.gui.widgets.file_list import FileList, local_paths
from pdfdesk.gui.widgets.menu_button import MenuButton
from pdfdesk.gui.widgets.output_picker import OutputPicker
from pdfdesk.gui.widgets.result_bar import ResultBar
from pdfdesk.gui.worker import ToolWorker, start_worker

TOOL_PAGE_QSS = """
QLabel#toolTitle { font-size: 18pt; font-weight: bold; }
QLabel#toolDescription { font-size: 11pt; }
QLabel#toolInputs, QLabel#status { color: palette(placeholder-text); }
QLabel#sectionHeader { font-size: 12pt; font-weight: bold; }
QPushButton#backButton, QPushButton#cancelButton { padding: 5px 12px; }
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
    """Emits `back_requested` from the Back button, Esc or Alt+Left.

    A run emits `run_started`, then `run_done(result)` once its thread has
    stopped: the `ToolResult`, or None after an error or Cancel.

    `tools` are offered under "Use in" after a run; picking one emits
    `use_output(tool_id, paths)` (the main window opens that tool).
    """

    back_requested = Signal()
    run_started = Signal()
    run_done = Signal(object)
    use_output = Signal(str, list)

    def __init__(self, tools: Sequence[ToolSpec] = (), parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setStyleSheet(TOOL_PAGE_QSS)
        self.setAcceptDrops(True)
        self.spec: ToolSpec | None = None
        self.files: FileList | None = None
        self.form: OptionForm | None = None
        self.editor: VisualEditor | None = None
        self.output: OutputPicker | None = None
        self._last_result = ""          # "Cancelled." after a cancelled run
        self.result_bar = ResultBar(tools)   # "Saved …" + Open / Show in folder / Use in
        self.result_bar.use_output.connect(self.use_output)
        # The run in progress: references kept until its thread has stopped.
        self._worker: ToolWorker | None = None
        self._thread = None
        self._outcome: ToolResult | Exception | None = None
        self._run_inputs: list[Path] = []
        self._run_output: Path | None = None
        self._after_run: Callable[[], object] | None = None    # see stop_then()

        self.back_button = QPushButton("\u2190  All tools")
        self.back_button.setObjectName("backButton")
        self.back_button.setToolTip("Back to all tools (Esc)")
        self.back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_button.clicked.connect(self.request_back)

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
        # Shown instead of Run while a tool runs.
        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedWidth(220)
        self.progress_bar.hide()
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setObjectName("cancelButton")
        self.cancel_button.setToolTip("Stop the tool; nothing is saved")
        self.cancel_button.clicked.connect(self.cancel)
        self.cancel_button.hide()

        self.menu_button = MenuButton()          # the main window sets its menu
        top = QHBoxLayout()
        top.addWidget(self.back_button)
        top.addStretch(1)
        top.addWidget(self.menu_button)
        bottom = QHBoxLayout()
        bottom.addWidget(self.status, 1)
        bottom.addWidget(self.progress_bar)
        bottom.addWidget(self.cancel_button)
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
        page.addWidget(self.result_bar)
        page.addLayout(bottom)

        for keys in (QKeySequence(Qt.Key.Key_Escape), QKeySequence(QKeySequence.StandardKey.Back)):
            QShortcut(keys, self, self.request_back)
        QShortcut(QKeySequence("Ctrl+Return"), self, self.run)

    # ---- building ----
    def set_tool(self, spec: ToolSpec) -> None:
        """Show `spec`'s page. Reopening the same tool keeps what was entered."""
        if self.spec is not None and spec.id == self.spec.id:
            return
        self.spec = spec
        color = theme.CATEGORY_COLORS.get(spec.category, "neutral")
        self.category.setText(spec.category.upper())
        theme.set_style(self.category, f"color: ${color}; font-weight: bold; letter-spacing: 1px;")
        self.title.setText(spec.name)
        self.description.setText(spec.description)
        self.inputs.setText(f"Takes {spec.inputs.describe_count()}.")
        self._last_result = ""
        self.result_bar.hide()
        self._build_body(spec)
        self._update_run()

    def _build_body(self, spec: ToolSpec) -> None:
        self.files = FileList(spec.inputs)
        self.files.files_changed.connect(self._files_changed)
        self.output = OutputPicker(spec)
        self.output.changed.connect(self._edited)

        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 8, 0)
        column.setSpacing(22)
        column.addWidget(_section("Files", self.files))
        self.form = OptionForm(spec.options) if spec.options else None
        # A visual editor (if the tool has one) fills in the options for you (V2).
        self.editor = editor_for(spec.id, self.form)
        if self.editor is not None:
            self.files.files_changed.connect(lambda: self.editor.load(self.files.paths()))
            column.addWidget(_section(self.editor.title, self.editor))
        if self.form is not None:
            self.form.changed.connect(self._edited)
            column.addWidget(_section("Options", self.form))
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

    def load_files(self, paths: Iterable[Path]) -> None:
        """Replace the file list with `paths` (e.g. another tool's output)."""
        if self.files is not None and not self.is_running():
            self.files.clear()
            self.files.add_paths(paths)

    def _files_changed(self) -> None:
        paths = self.files.paths()
        self.output.suggest(default_output(self.spec, paths) if paths else None)
        self._edited()

    def _edited(self) -> None:
        """Files, options or output changed: the last result no longer applies."""
        self.result_bar.hide()
        self._last_result = ""
        self._update_run()

    def _update_run(self) -> None:
        """Enable Run when nothing is missing. The status line shows the first
        problem, else a note about the last run ("Cancelled."), else "Ready."."""
        problems = self.problems()
        self.run_button.setEnabled(not problems)
        self.run_button.setToolTip("\n".join(problems) if problems else f"Run {self.spec.name}")
        self.status.setText(problems[0] if problems else (self._last_result or "Ready."))

    # ---- running ----
    def is_running(self) -> bool:
        return self._thread is not None

    def run(self) -> bool:
        """Start the tool with what's on the page, in a worker process.
        Returns True if it started; False if not ready, already running, or the
        user declined to replace an existing output. `run_done` follows."""
        if self.is_running() or self.problems():
            return False
        spec, output = self.spec, self.output.path()
        inputs = self.files.paths()
        options = self.form.raw_values() if self.form is not None else {}

        overwrite = output.exists()
        if overwrite and not messages.confirm_overwrite(self, output, spec.output_is_dir):
            return False

        worker = ToolWorker(spec, inputs, output, options, overwrite=overwrite)
        worker.progress.connect(self._on_progress)
        worker.finished.connect(self._on_outcome)
        worker.failed.connect(self._on_outcome)
        self._worker, self._outcome = worker, None
        self._run_inputs, self._run_output = inputs, output
        self.result_bar.hide()
        self._set_running(True)
        self.status.setText(f"Running {spec.name}\u2026")
        self._thread = start_worker(worker, on_stopped=self._on_stopped)
        self.run_started.emit()
        return True

    def request_back(self) -> None:
        """Back button, Esc, Alt+Left: leave now, or (while running) ask first."""
        if self.is_running():
            self.stop_then(self.back_requested.emit)
        else:
            self.back_requested.emit()

    def stop_then(self, action: Callable[[], object]) -> bool:
        """While a tool runs: ask "Stop?"; on Yes cancel it and call `action` once
        its thread has stopped (after `run_done`). Returns False if the user said
        No. Already stopping (Cancel was pressed, or asked before): no question."""
        if self._after_run is not None:
            return True
        if self._worker is not None and self._worker.is_cancelled():
            self._after_run = action
            return True
        if not messages.confirm_stop(self, self.spec.name):
            return False
        self._after_run = action
        self.cancel()
        return True

    def cancel(self) -> None:
        """Stop the running tool at its next progress report; nothing is saved."""
        if self._worker is not None and not self._worker.is_cancelled():
            self._worker.cancel()
            self.cancel_button.setEnabled(False)
            self.status.setText("Cancelling\u2026")

    def _set_running(self, running: bool) -> None:
        """Lock the form and swap Run for a progress bar + Cancel (or back)."""
        if self.body is not None:
            self.body.setEnabled(not running)
        self.run_button.setVisible(not running)
        self.cancel_button.setVisible(running)
        self.cancel_button.setEnabled(running)
        self.progress_bar.setVisible(running)
        self.progress_bar.setRange(0, 0)            # "busy" until the first report

    def _on_progress(self, done: int, total: int, message: str) -> None:
        if self._worker is None or self._worker.is_cancelled():
            return                                  # keep showing "Cancelling…"
        if total > 0:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(done)
        else:
            self.progress_bar.setRange(0, 0)
        if message:
            self.status.setText(message)

    def _on_outcome(self, outcome: ToolResult | Exception) -> None:
        self._outcome = outcome                     # handled once the thread has stopped

    def _on_stopped(self) -> None:
        """The thread has finished: unlock the page, report, emit `run_done`."""
        thread, self._thread, self._worker = self._thread, None, None
        thread.wait()                               # returns at once; then safe to drop
        outcome, self._outcome = self._outcome, None
        self._set_running(False)

        result = outcome if isinstance(outcome, ToolResult) else None
        if result is not None:
            # The old suggestion exists now: suggest the next free name (unless
            # user-chosen). First, because a changed output hides the result bar.
            self.output.suggest(default_output(self.spec, self._run_inputs))
            self.result_bar.show_result(self._describe(result, self._run_output),
                                        self._run_output, result.outputs, self.spec.output.kind)
        self._last_result = "Cancelled." if isinstance(outcome, ToolCancelled) else ""
        self._update_run()

        if isinstance(outcome, Exception) and not isinstance(outcome, ToolCancelled):
            if (isinstance(outcome, OptionError) and self.form is not None
                    and outcome.option in self.form.widgets):
                self.form.show_error(outcome.option, outcome.message)
            messages.show_error(self, outcome)
        self.run_done.emit(result)
        after, self._after_run = self._after_run, None
        if after is not None:
            after()                                 # leave (Back) or close the window

    def _describe(self, result: ToolResult, output: Path) -> str:
        seconds = f"{result.seconds:.1f} s"
        if self.spec.output_is_dir:
            n = len(result.outputs)
            return f"Saved {n} file{'s' if n != 1 else ''} in {output.name}/ ({seconds})."
        return f"Saved {result.outputs[0].name} ({seconds})."

    # ---- drops anywhere on the page go to the file list ----
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self.files is not None and not self.is_running() and local_paths(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = local_paths(event.mimeData())
        if self.files is not None and not self.is_running() and paths:
            event.acceptProposedAction()
            self.files.add_paths(paths)
