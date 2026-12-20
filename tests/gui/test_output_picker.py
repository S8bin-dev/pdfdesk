"""OutputPicker: follows suggestions until the user chooses."""

from pathlib import Path

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QFileDialog  # noqa: E402

from pdfdesk.gui.widgets.output_picker import OutputPicker  # noqa: E402


@pytest.fixture
def make_picker(qtbot, make_tool):
    def _make(output="pdf"):
        picker = OutputPicker(make_tool("merge", "Merge PDF", "Organize", output=output))
        qtbot.addWidget(picker)
        picker.show()
        return picker
    return _make


def test_blank_until_suggested(make_picker):
    picker = make_picker()
    assert picker.path() is None
    assert "file name" in picker.edit.placeholderText()
    picker.suggest(Path("/docs/a-merge.pdf"))
    assert picker.path() == Path("/docs/a-merge.pdf")
    picker.suggest(None)
    assert picker.path() is None


def test_typing_takes_over_from_suggestions(qtbot, make_picker):
    picker = make_picker()
    picker.suggest(Path("/docs/a-merge.pdf"))
    picker.edit.clear()
    qtbot.keyClicks(picker.edit, "/docs/mine.pdf")
    assert picker.user_chosen
    picker.suggest(Path("/docs/b-merge.pdf"))           # ignored: the user chose
    assert picker.path() == Path("/docs/mine.pdf")

    picker.reset()
    picker.suggest(Path("/docs/b-merge.pdf"))
    assert picker.path() == Path("/docs/b-merge.pdf")


def test_tilde_is_expanded(make_picker):
    picker = make_picker()
    picker.suggest(Path("~/out.pdf"))
    assert picker.path() == Path.home() / "out.pdf"


def test_change_file_adds_the_extension(make_picker, monkeypatch):
    seen = {}

    def fake_save(parent, caption, start, filter_, *args, **kwargs):
        seen.update(filter=filter_, options=kwargs.get("options"))
        return "/docs/report", filter_

    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(fake_save))
    picker = make_picker()
    picker.change_button.click()
    assert picker.path() == Path("/docs/report.pdf")
    assert picker.user_chosen
    assert seen["filter"] == "PDF files (*.pdf *.PDF)"
    assert seen["options"] == QFileDialog.Option.DontConfirmOverwrite   # Run asks instead


def test_change_cancelled_keeps_the_value(make_picker, monkeypatch):
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: ("", "")))
    picker = make_picker()
    picker.suggest(Path("/docs/a-merge.pdf"))
    picker.change_button.click()
    assert picker.path() == Path("/docs/a-merge.pdf")
    assert not picker.user_chosen


def test_change_folder_keeps_the_folder_name(make_picker, monkeypatch):
    monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                        staticmethod(lambda *a, **k: "/elsewhere"))
    picker = make_picker(output="pdf+")
    assert "folder" in picker.edit.placeholderText()
    picker.suggest(Path("/docs/report-split"))
    picker.change_button.click()
    assert picker.path() == Path("/elsewhere/report-split")
