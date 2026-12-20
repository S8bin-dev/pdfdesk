"""Visual editors: optional helpers on a tool page that fill in its options.

A tool page shows an editor (if its tool has one) between Files and Options.
The editor gets the chosen files through `load` and writes option values into
the generic form with `set_raw_value`: the run itself is unchanged, and the
values stay visible and editable in the form (decisions V1, V2 in
docs/visual-tools-design.md).
"""

from __future__ import annotations

import importlib
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtWidgets import QWidget

from pdfdesk.gui.option_widgets import OptionForm

# tool id → "module:Class" (imported when a page needs it).
VISUAL_EDITORS = {
    "organize": "pdfdesk.gui.visual.organize_editor:OrganizeEditor",
    "fill-form": "pdfdesk.gui.visual.form_editor:FormEditor",
    "sign": "pdfdesk.gui.visual.sign_editor:SignEditor",
    "redact": "pdfdesk.gui.visual.redact_editor:RedactEditor",
    "edit-pdf": "pdfdesk.gui.visual.edit_editor:EditPdfEditor",
}


class VisualEditor(QWidget):
    """Base class. Subclasses set `title` and implement `load`."""

    title = "Editor"

    def __init__(self, form: OptionForm, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.form = form

    def load(self, paths: Sequence[Path]) -> None:
        """The tool page's files changed (possibly to none)."""
        raise NotImplementedError

    def set_option(self, name: str, value: object) -> None:
        self.form.widgets[name].set_raw_value(value)


def editor_for(tool_id: str, form: OptionForm | None) -> VisualEditor | None:
    """A new editor for `tool_id`, or None if it has none (or no options)."""
    target = VISUAL_EDITORS.get(tool_id)
    if target is None or form is None:
        return None
    module, cls = target.split(":")
    return getattr(importlib.import_module(module), cls)(form)
