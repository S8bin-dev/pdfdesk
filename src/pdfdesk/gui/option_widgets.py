"""Option widgets: the type hint of a tool option picks its widget.

One widget per `OptionSpec` (see the table in docs/engine-design.md §3):

    bool → QCheckBox            Literal[...] → QComboBox
    int  → QSpinBox             float        → QDoubleSpinBox
    str  → QLineEdit / QPlainTextEdit (multiline) / password echo (secret)
    PageSpec → QLineEdit        Path         → QLineEdit + Browse…

`raw_value()` gives what the user entered, unconverted, or None for a blank
field ("not given": the runner uses the default, or says it's required).
Values are checked with `OptionSpec.convert`, so the GUI shows exactly the
messages the CLI prints.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
                               QSpinBox, QVBoxLayout, QWidget)

from pdfdesk.core.errors import OptionError
from pdfdesk.core.options import REQUIRED, File, Number, OptionSpec, Text
from pdfdesk.core.pages import PageSpec
from pdfdesk.core.registry import KIND_NOUNS, KINDS
from pdfdesk.gui import theme

SPIN_LIMIT = 1_000_000          # spin boxes need bounds; used when Number gives none

# $error is filled in by theme.set_style (a light or dark variant).
FORM_QSS = """
QLabel#optionHelp { color: palette(placeholder-text); font-size: 9pt; }
QLabel#optionError { color: $error; font-size: 9pt; }
"""


def file_filter(kind: str | None) -> str:
    """A QFileDialog filter: "PDF files (*.pdf *.PDF)"; any file if kind is None."""
    if kind is None:
        return "All files (*)"
    patterns = " ".join(f"*{ext} *{ext.upper()}" for ext in KINDS[kind])
    noun = KIND_NOUNS.get(kind, kind.capitalize())
    return f"{noun} files ({patterns})"


def _blank_to_none(text: str) -> str | None:
    return text if text.strip() else None


class OptionWidget(QWidget):
    """Base class: one option's editor. Emits `changed` on every edit."""

    changed = Signal()

    def __init__(self, opt: OptionSpec, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.opt = opt
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)

    def _set_editor(self, editor: QWidget, *, stretch: bool = True) -> None:
        """`stretch=False` for short values (numbers, choices): natural width, left-aligned."""
        self.editor = editor             # the focusable child; tests and tooltips use it
        editor.setToolTip(self.opt.help)
        editor.setAccessibleName(self.opt.label)
        self._layout.addWidget(editor, 1 if stretch else 0)
        if not stretch:
            self._layout.addStretch(1)
        self.setFocusProxy(editor)

    def _initial(self) -> Any:
        return None if self.opt.default is REQUIRED else self.opt.default

    def raw_value(self) -> Any:
        raise NotImplementedError

    def set_raw_value(self, value: Any) -> None:
        raise NotImplementedError


class BoolOption(OptionWidget):
    def __init__(self, opt: OptionSpec, parent: QWidget | None = None) -> None:
        super().__init__(opt, parent)
        self._set_editor(QCheckBox())
        self.editor.toggled.connect(self.changed)
        self.set_raw_value(self._initial())

    def raw_value(self) -> bool:
        return self.editor.isChecked()

    def set_raw_value(self, value: Any) -> None:
        self.editor.setChecked(bool(value))


class ChoiceOption(OptionWidget):
    def __init__(self, opt: OptionSpec, parent: QWidget | None = None) -> None:
        super().__init__(opt, parent)
        combo = QComboBox()
        combo.addItems(list(opt.choices or ()))
        combo.setMinimumWidth(160)
        self._set_editor(combo, stretch=False)
        combo.currentIndexChanged.connect(self.changed)
        self.set_raw_value(self._initial())

    def raw_value(self) -> str | None:
        return self.editor.currentText() if self.editor.currentIndex() >= 0 else None

    def set_raw_value(self, value: Any) -> None:
        self.editor.setCurrentIndex(self.editor.findText(value) if value is not None else -1)


class NumberOption(OptionWidget):
    """QSpinBox for int, QDoubleSpinBox for float; limits from Number(min, max, step)."""

    def __init__(self, opt: OptionSpec, parent: QWidget | None = None) -> None:
        super().__init__(opt, parent)
        meta = opt.meta if isinstance(opt.meta, Number) else Number()
        is_int = opt.py_type is int
        box: QSpinBox | QDoubleSpinBox = QSpinBox() if is_int else QDoubleSpinBox()
        if not is_int:
            box.setDecimals(1 if meta.step and float(meta.step).is_integer() else 2)
        lo = meta.min if meta.min is not None else -SPIN_LIMIT
        hi = meta.max if meta.max is not None else SPIN_LIMIT
        if is_int:
            box.setRange(int(lo), int(hi))
        else:
            box.setRange(float(lo), float(hi))
        if meta.step:
            box.setSingleStep(int(meta.step) if is_int else meta.step)
        box.setMinimumWidth(160)
        self._set_editor(box, stretch=False)
        box.valueChanged.connect(self.changed)
        initial = self._initial()
        self.set_raw_value(initial if initial is not None else box.minimum())

    def raw_value(self) -> int | float:
        return self.editor.value()

    def set_raw_value(self, value: Any) -> None:
        self.editor.setValue(value)


class TextOption(OptionWidget):
    """str options: one line, several lines (Text(multiline=True)) or a password."""

    def __init__(self, opt: OptionSpec, parent: QWidget | None = None) -> None:
        super().__init__(opt, parent)
        meta = opt.meta if isinstance(opt.meta, Text) else Text()
        if meta.multiline:
            editor: QLineEdit | QPlainTextEdit = QPlainTextEdit()
            editor.setFixedHeight(80)
        else:
            editor = QLineEdit()
            editor.setClearButtonEnabled(not meta.secret)
            if meta.secret:
                editor.setEchoMode(QLineEdit.EchoMode.Password)
        editor.setPlaceholderText(meta.placeholder)
        editor.textChanged.connect(self.changed)
        self._set_editor(editor)
        self.set_raw_value(self._initial())

    def raw_value(self) -> str | None:
        text = (self.editor.toPlainText() if isinstance(self.editor, QPlainTextEdit)
                else self.editor.text())
        return _blank_to_none(text)

    def set_raw_value(self, value: Any) -> None:
        text = "" if value is None else str(value)
        if isinstance(self.editor, QPlainTextEdit):
            self.editor.setPlainText(text)
        else:
            self.editor.setText(text)


class PagesOption(OptionWidget):
    def __init__(self, opt: OptionSpec, parent: QWidget | None = None) -> None:
        super().__init__(opt, parent)
        editor = QLineEdit()
        editor.setPlaceholderText("e.g. 1-3, 5, 8-  (or all, odd, even, last)")
        editor.setClearButtonEnabled(True)
        editor.textChanged.connect(self.changed)
        self._set_editor(editor)
        self.set_raw_value(self._initial())

    def raw_value(self) -> str | None:
        return _blank_to_none(self.editor.text())

    def set_raw_value(self, value: Any) -> None:
        self.editor.setText("" if value is None else
                            value.text if isinstance(value, PageSpec) else str(value))


class PathOption(OptionWidget):
    """A file path typed in, or picked with Browse… (filtered by File(kind=...))."""

    def __init__(self, opt: OptionSpec, parent: QWidget | None = None) -> None:
        super().__init__(opt, parent)
        self.kind = opt.meta.kind if isinstance(opt.meta, File) else None
        editor = QLineEdit()
        editor.textChanged.connect(self.changed)
        self._set_editor(editor)
        self.browse_button = QPushButton("Browse\u2026")
        self.browse_button.clicked.connect(self.browse)
        self._layout.addWidget(self.browse_button)
        self.set_raw_value(self._initial())

    def browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, f"Choose {self.opt.label.lower()}",
                                              self.editor.text(), file_filter(self.kind))
        if path:
            self.set_raw_value(path)

    def raw_value(self) -> str | None:
        return _blank_to_none(self.editor.text())

    def set_raw_value(self, value: Any) -> None:
        self.editor.setText("" if value is None else str(value))


def create_option_widget(opt: OptionSpec, parent: QWidget | None = None) -> OptionWidget:
    if opt.choices is not None:
        return ChoiceOption(opt, parent)
    widget_class = {bool: BoolOption, int: NumberOption, float: NumberOption, str: TextOption,
                    PageSpec: PagesOption, Path: PathOption}.get(opt.py_type)
    if widget_class is None:     # registry only allows SUPPORTED_TYPES; a new one needs a widget
        raise TypeError(f"No GUI widget for option '{opt.name}' of type {opt.py_type!r}")
    return widget_class(opt, parent)


def option_error(opt: OptionSpec, raw: Any) -> str | None:
    """The message the CLI would print for this value, or None if it's fine."""
    if raw is None:
        return f"{opt.label} is required." if opt.required else None
    try:
        opt.convert(raw)
    except OptionError as exc:
        return exc.message
    return None


class OptionForm(QWidget):
    """A form with one row per option: label, widget, help text, inline error.

    Errors show under a field once the user has edited it (a blank required
    field isn't red before you've typed anything), or when `show_error` is
    called after a failed run. `errors()` always reports every problem.
    """

    changed = Signal()
    validity_changed = Signal(bool)

    def __init__(self, options: Sequence[OptionSpec], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        theme.set_style(self, FORM_QSS)
        self.options = {opt.name: opt for opt in options}
        self.widgets: dict[str, OptionWidget] = {}
        self.error_labels: dict[str, QLabel] = {}

        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        for opt in options:
            widget = create_option_widget(opt)
            cell = QWidget()
            column = QVBoxLayout(cell)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(2)
            column.addWidget(widget)
            if opt.help:
                help_label = QLabel(opt.help)
                help_label.setObjectName("optionHelp")
                help_label.setWordWrap(True)
                column.addWidget(help_label)
            error = QLabel()
            error.setObjectName("optionError")
            error.setWordWrap(True)
            error.hide()
            column.addWidget(error)

            label = QLabel(f"{opt.label}:")
            label.setBuddy(widget.editor)
            form.addRow(label, cell)
            self.widgets[opt.name] = widget
            self.error_labels[opt.name] = error
            widget.changed.connect(lambda name=opt.name: self._on_changed(name))

        self._valid = not self.errors()

    def raw_values(self) -> dict[str, Any]:
        """For run_tool's `options`: None means "not given"."""
        return {name: widget.raw_value() for name, widget in self.widgets.items()}

    def errors(self) -> dict[str, str]:
        found = {}
        for name, opt in self.options.items():
            message = option_error(opt, self.widgets[name].raw_value())
            if message:
                found[name] = message
        return found

    def is_valid(self) -> bool:
        return not self.errors()

    def show_error(self, name: str, message: str) -> None:
        """Show a message under one field (e.g. from an OptionError raised by a run)."""
        label = self.error_labels[name]
        label.setText(message)
        label.show()

    def _on_changed(self, name: str) -> None:
        message = option_error(self.options[name], self.widgets[name].raw_value())
        label = self.error_labels[name]
        label.setText(message or "")
        label.setVisible(bool(message))
        self.changed.emit()
        valid = self.is_valid()
        if valid != self._valid:
            self._valid = valid
            self.validity_changed.emit(valid)
