"""Dialogs shared by the tool pages: errors and the "replace?" and "stop?" questions.

Errors follow the engine's rule (docs/engine-design.md §4): a PdfDeskError is
something the user can fix, shown as its message + hint; any other exception
is a bug, shown with the traceback under "Show Details…" (the GUI's --debug).
"""

from __future__ import annotations

import traceback
from pathlib import Path

from PySide6.QtWidgets import QMessageBox, QWidget

from pdfdesk.core.errors import PdfDeskError
from pdfdesk.core.process import ToolCrashed


def error_box(parent: QWidget | None, exc: BaseException) -> QMessageBox:
    """Build (don't show) the box for `exc`; split out so tests can inspect it."""
    if isinstance(exc, PdfDeskError):
        box = QMessageBox(QMessageBox.Icon.Warning, "Can't do that", exc.message,
                          QMessageBox.StandardButton.Ok, parent)
        if exc.hint:
            box.setInformativeText(exc.hint)
    else:
        box = QMessageBox(QMessageBox.Icon.Critical, "Unexpected error",
                          "Something went wrong inside PDFDesk. This is a bug, not your fault.",
                          QMessageBox.StandardButton.Ok, parent)
        if isinstance(exc, ToolCrashed):     # a bug in the worker process: its own traceback
            box.setInformativeText(f"{exc.type_name}: {exc.message}")
            box.setDetailedText(exc.traceback_text or "(no traceback: the process ended)")
        else:
            box.setInformativeText(f"{type(exc).__name__}: {exc}")
            box.setDetailedText("".join(traceback.format_exception(exc)))
    return box


def show_error(parent: QWidget | None, exc: BaseException) -> None:
    error_box(parent, exc).exec()


def confirm_stop(parent: QWidget | None, tool_name: str) -> bool:
    """Ask before leaving a tool that is still running (Back or closing the window)."""
    answer = QMessageBox.question(
        parent, "Stop?",
        f"{tool_name} is still running.\nStop it? Nothing will be saved.",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No)
    return answer == QMessageBox.StandardButton.Yes


def confirm_overwrite(parent: QWidget | None, path: Path, is_dir: bool) -> bool:
    """Ask before replacing an existing output (engine decision D4)."""
    if is_dir:
        text = (f"The folder \u201c{path.name}\u201d already exists.\n"
                "Files in it with the same names will be replaced.")
    else:
        text = f"\u201c{path.name}\u201d already exists.\nDo you want to replace it?"
    answer = QMessageBox.question(
        parent, "Replace?", text,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No)
    return answer == QMessageBox.StandardButton.Yes
