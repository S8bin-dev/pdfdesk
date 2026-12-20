"""Fill PDF Form editor: one input per form field, read from the chosen PDF.

It writes the tool's `values` option ("Field = value" lines) for the fields
whose value was changed; the others are left as they are in the PDF.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QLabel, QLineEdit,
                               QVBoxLayout, QWidget)

from pdfdesk.core.edit import form_fields
from pdfdesk.core.errors import PdfDeskError
from pdfdesk.gui.option_widgets import OptionForm
from pdfdesk.gui.visual import VisualEditor


class FormEditor(VisualEditor):
    title = "Form fields"

    def __init__(self, form: OptionForm, parent: QWidget | None = None) -> None:
        super().__init__(form, parent)
        self.message = QLabel()
        self.message.setObjectName("editorMessage")
        self.message.setWordWrap(True)
        self.fields_box = QWidget()
        self.layout_ = QFormLayout(self.fields_box)
        self.layout_.setContentsMargins(0, 0, 0, 0)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.message)
        column.addWidget(self.fields_box)
        self.inputs: dict[str, QWidget] = {}
        self._original: dict[str, str] = {}
        self._loading = False
        self.load([])

    def load(self, paths: Sequence[Path]) -> None:
        self._loading = True
        while self.layout_.rowCount():
            self.layout_.removeRow(0)
        self.inputs.clear()
        self._original.clear()
        try:
            if not paths:
                self._say("Add a PDF form to fill in its fields here.")
                return
            try:
                fields = form_fields(Path(paths[0]))
            except PdfDeskError as exc:
                self._say(f"Can't read the form: {exc.message}")
                return
            if not fields:
                self._say("This PDF has no form fields.")
                return
            self._say("Change the fields you want to fill; the others stay as they are.")
            for field in fields:
                self.layout_.addRow(f"{field.name}:", self._input(field))
        finally:
            self._loading = False

    def _say(self, text: str) -> None:
        self.message.setText(text)

    def _input(self, field) -> QWidget:
        if field.read_only or field.kind in ("button", "signature"):
            note = "read-only" if field.read_only else f"{field.kind}: can't be filled here"
            return QLabel(f"{field.value or '—'}  ({note})")
        self._original[field.name] = field.value
        if field.kind == "checkbox":
            widget = QCheckBox()
            widget.setChecked(field.value == "yes")
            widget.toggled.connect(self._write_values)
        elif field.kind in ("choice", "radio"):
            widget = QComboBox()
            widget.addItems([""] + field.options if field.value == "" else field.options)
            widget.setCurrentText(field.value)
            widget.currentTextChanged.connect(self._write_values)
        else:
            widget = QLineEdit(field.value.replace("\n", "\\n"))
            widget.textChanged.connect(self._write_values)
        self.inputs[field.name] = widget
        return widget

    def value_of(self, name: str) -> str:
        widget = self.inputs[name]
        if isinstance(widget, QCheckBox):
            return "yes" if widget.isChecked() else "no"
        if isinstance(widget, QComboBox):
            return widget.currentText()
        return widget.text().replace("\\n", "\n")

    def _write_values(self, *args: object) -> None:
        if self._loading:
            return
        lines = [f"{name} = {self.value_of(name)}".replace("\n", "\\n")
                 for name in self.inputs if self.value_of(name) != self._original[name]]
        self.set_option("values", "\n".join(lines) or None)
