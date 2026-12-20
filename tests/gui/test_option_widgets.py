"""Option widgets and OptionForm: the type hint picks the widget."""

from pathlib import Path
from typing import Annotated, Literal

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog,  # noqa: E402
                               QLineEdit, QPlainTextEdit, QSpinBox)

from pdfdesk.core.options import File, Number, Option, OptionSpec, Text  # noqa: E402
from pdfdesk.core.pages import ALL, PageSpec  # noqa: E402
from pdfdesk.core.registry import all_tools  # noqa: E402
from pdfdesk.core.runner import coerce_options  # noqa: E402
from pdfdesk.gui.option_widgets import (SPIN_LIMIT, OptionForm, create_option_widget,  # noqa: E402
                                        file_filter, option_error)

REQUIRED_PAGES = OptionSpec.from_hint("pages", Annotated[PageSpec, Option(help="Pages to remove")])
ANGLE = OptionSpec.from_hint("angle", Annotated[int, Number(min=90, max=270, step=90)], 90)


@pytest.fixture
def make_widget(qtbot):
    def _make(name, hint, *default):
        widget = create_option_widget(OptionSpec.from_hint(name, hint, *default))
        qtbot.addWidget(widget)
        return widget
    return _make


# ---- one widget per option kind -------------------------------------------

@pytest.mark.parametrize("hint, default, editor_class, raw", [
    (bool, False, QCheckBox, False),
    (Literal["png", "jpg"], "jpg", QComboBox, "jpg"),
    (Annotated[int, Number(min=90, max=270, step=90)], 90, QSpinBox, 90),
    (Annotated[float, Number(min=0, max=50, step=1)], 2.5, QDoubleSpinBox, 2.5),
    (str, "", QLineEdit, None),                    # blank → None ("not given")
    (str, "hello", QLineEdit, "hello"),
    (PageSpec, ALL, QLineEdit, "all"),
    (Annotated[Path, File(kind="image")], Path("logo.png"), QLineEdit, "logo.png"),
], ids=["bool", "literal", "int", "float", "str-blank", "str", "pages", "path"])
def test_widget_for_each_kind(make_widget, hint, default, editor_class, raw):
    widget = make_widget("value", hint, default)
    assert type(widget.editor) is editor_class
    assert widget.raw_value() == raw
    if raw is not None:
        widget.opt.convert(raw)                    # what the widget gives is valid input


@pytest.mark.parametrize("hint, default, new", [
    (bool, False, True),
    (Literal["png", "jpg"], "png", "jpg"),
    (int, 1, 42),
    (float, 0.5, 3.25),
    (str, "", "text"),
    (PageSpec, ALL, "1-3, 5"),
    (Path, Path("a.pdf"), "/tmp/b.pdf"),
], ids=["bool", "literal", "int", "float", "str", "pages", "path"])
def test_set_raw_value_round_trips(make_widget, hint, default, new):
    widget = make_widget("value", hint, default)
    with_signal = []
    widget.changed.connect(lambda: with_signal.append(True))
    widget.set_raw_value(new)
    assert widget.raw_value() == new
    assert with_signal                              # edits are announced


# Keep the OptionWidget in a variable: holding only `.editor` would let Python
# drop the parent, and Qt would delete the editor with it.

def test_spin_box_limits_come_from_number(make_widget):
    angle = make_widget("angle", Annotated[int, Number(min=90, max=270, step=90)], 90)
    box = angle.editor
    assert (box.minimum(), box.maximum(), box.singleStep()) == (90, 270, 90)

    every = make_widget("every", int, 1)
    assert (every.editor.minimum(), every.editor.maximum()) == (-SPIN_LIMIT, SPIN_LIMIT)

    margin = make_widget("margin", Annotated[float, Number(min=0, max=50, step=1)], 0)
    assert (margin.editor.minimum(), margin.editor.maximum(), margin.editor.decimals()) == (0, 50, 1)


def test_literal_lists_its_choices(make_widget):
    widget = make_widget("format", Literal["png", "jpg"], "png")
    combo = widget.editor
    assert [combo.itemText(i) for i in range(combo.count())] == ["png", "jpg"]


def test_required_literal_starts_unselected(make_widget):
    widget = make_widget("level", Literal["low", "high"])
    assert widget.raw_value() is None
    assert option_error(widget.opt, None) == "Level is required."


def test_text_variants(make_widget):
    secret = make_widget("password", Annotated[str, Text(secret=True)])
    assert secret.editor.echoMode() == QLineEdit.EchoMode.Password
    assert secret.raw_value() is None

    multi = make_widget("note", Annotated[str, Text(multiline=True)], "")
    assert isinstance(multi.editor, QPlainTextEdit)

    placeholder = make_widget("ranges", Annotated[str, Text(placeholder="1-3, 4-6")], "")
    assert placeholder.editor.placeholderText() == "1-3, 4-6"


def test_help_is_the_tooltip(make_widget):
    widget = make_widget("pages", Annotated[PageSpec, Option(help="Pages to rotate")], ALL)
    assert widget.editor.toolTip() == "Pages to rotate"


def test_path_browse_uses_the_kind_filter(make_widget, monkeypatch):
    seen = {}

    def fake_dialog(parent, caption, folder, filter_):
        seen["filter"] = filter_
        return "/tmp/logo.png", filter_

    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(fake_dialog))
    widget = make_widget("image", Annotated[Path, File(kind="image")])
    widget.browse_button.click()
    assert widget.raw_value() == "/tmp/logo.png"
    assert "*.png" in seen["filter"] and "*.PNG" in seen["filter"]


def test_file_filter():
    assert file_filter("pdf") == "PDF files (*.pdf *.PDF)"
    assert file_filter(None) == "All files (*)"


def test_unsupported_type_is_a_clear_error():
    with pytest.raises(TypeError, match="No GUI widget"):
        create_option_widget(OptionSpec(name="x", py_type=list, default=[]))


# ---- OptionForm -----------------------------------------------------------

@pytest.fixture
def form(qtbot):
    widget = OptionForm([REQUIRED_PAGES, ANGLE])
    qtbot.addWidget(widget)
    widget.show()
    return widget


def test_form_has_a_row_per_option(form):
    assert list(form.widgets) == ["pages", "angle"]
    assert form.raw_values() == {"pages": None, "angle": 90}


def test_blank_required_field_is_invalid_but_not_red_yet(form):
    assert form.errors() == {"pages": "Pages is required."}
    assert not form.is_valid()
    assert form.error_labels["pages"].isHidden()


def test_inline_error_uses_the_cli_message(qtbot, form):
    qtbot.keyClicks(form.widgets["pages"].editor, "5-2")
    label = form.error_labels["pages"]
    assert not label.isHidden()
    assert label.text() == "'5-2' goes backwards; write it as 2-5."
    assert form.errors()["pages"] == label.text()


def test_fixing_the_value_clears_the_error(qtbot, form):
    qtbot.keyClicks(form.widgets["pages"].editor, "5-2")
    form.widgets["pages"].editor.clear()
    with qtbot.waitSignal(form.validity_changed, timeout=1000) as signal:
        qtbot.keyClicks(form.widgets["pages"].editor, "2-5")
    assert signal.args == [True]
    assert form.error_labels["pages"].isHidden()
    assert form.errors() == {}


def test_show_error_from_a_failed_run(form):
    form.show_error("pages", "Page 9 doesn't exist, the PDF has 3 pages.")
    assert not form.error_labels["pages"].isHidden()
    assert "Page 9" in form.error_labels["pages"].text()


@pytest.mark.parametrize("spec", all_tools(), ids=lambda s: s.id)
def test_every_registered_tool_gets_a_form(qtbot, spec):
    """A new tool's options must always produce a working form."""
    form = OptionForm(spec.options)
    qtbot.addWidget(form)
    assert list(form.widgets) == [opt.name for opt in spec.options]
    required = {opt.name for opt in spec.options if opt.required}
    assert set(form.errors()) == required          # defaults are valid; only blanks complain
    if not required:
        coerce_options(spec, form.raw_values())    # what the runner will get is accepted
