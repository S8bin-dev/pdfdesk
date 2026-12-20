"""FileList: adding, filtering, reordering and dropping files."""

from pathlib import Path

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDropEvent  # noqa: E402
from PySide6.QtWidgets import QFileDialog  # noqa: E402

from pdfdesk.core.registry import FileSpec  # noqa: E402
from pdfdesk.gui.widgets.file_list import FileList, local_paths  # noqa: E402


@pytest.fixture
def make_list(qtbot):
    def _make(spec="pdf{2,}"):
        widget = FileList(FileSpec.parse(spec))
        qtbot.addWidget(widget)
        widget.show()
        return widget
    return _make


@pytest.fixture
def pdfs(make_pdf):
    return [make_pdf(f"{name}.pdf") for name in ("a", "b", "c")]


def names(widget):
    return [p.name for p in widget.paths()]


def drop(widget, paths):
    """Send the drop event a file manager would send."""
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    event = QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime,
                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    widget.list.dropEvent(event)
    return event


def test_add_paths_keeps_order_and_signals(qtbot, make_list, pdfs):
    widget = make_list()
    with qtbot.waitSignal(widget.files_changed, timeout=1000):
        widget.add_paths(pdfs)
    assert names(widget) == ["a.pdf", "b.pdf", "c.pdf"]
    assert widget.list.item(0).toolTip() == str(pdfs[0])
    assert widget.note.isHidden()


def test_wrong_kind_folder_missing_and_duplicate_are_skipped(make_list, pdfs, tmp_path):
    widget = make_list()
    notes = tmp_path / "notes.txt"
    notes.write_text("hi")
    widget.add_paths([pdfs[0], notes, tmp_path, tmp_path / "gone.pdf", pdfs[0]])
    assert names(widget) == ["a.pdf"]
    assert not widget.note.isHidden()
    for reason in ("notes.txt (not a PDF file)", "(a folder)", "gone.pdf (not found)",
                   "a.pdf (already in the list)"):
        assert reason in widget.note.text()


def test_extension_check_ignores_case(make_list, make_pdf):
    widget = make_list()
    widget.add_paths([make_pdf("UPPER.PDF")])
    assert names(widget) == ["UPPER.PDF"]


def test_single_file_list_replaces(make_list, pdfs):
    widget = make_list("pdf")
    widget.add_paths([pdfs[0]])
    widget.add_paths([pdfs[1]])
    assert names(widget) == ["b.pdf"]
    assert widget.up_button.isHidden() and widget.down_button.isHidden()


def test_maximum_count_is_respected(make_list, pdfs):
    widget = make_list("pdf{1,2}")
    widget.add_paths(pdfs)
    assert names(widget) == ["a.pdf", "b.pdf"]
    assert "c.pdf (at most 2 files)" in widget.note.text()


def test_count_ok_follows_the_spec(make_list, pdfs):
    widget = make_list("pdf{2,}")
    assert not widget.count_ok()
    widget.add_paths(pdfs[:1])
    assert not widget.count_ok()
    widget.add_paths(pdfs[1:2])
    assert widget.count_ok()


def test_move_remove_and_clear(qtbot, make_list, pdfs):
    widget = make_list()
    widget.add_paths(pdfs)

    widget.list.setCurrentRow(2)
    qtbot.mouseClick(widget.up_button, Qt.MouseButton.LeftButton)
    assert names(widget) == ["a.pdf", "c.pdf", "b.pdf"]

    widget.list.setCurrentRow(0)
    assert not widget.up_button.isEnabled()
    qtbot.mouseClick(widget.down_button, Qt.MouseButton.LeftButton)
    assert names(widget) == ["c.pdf", "a.pdf", "b.pdf"]

    widget.list.setCurrentRow(1)
    qtbot.mouseClick(widget.remove_button, Qt.MouseButton.LeftButton)
    assert names(widget) == ["c.pdf", "b.pdf"]

    with qtbot.waitSignal(widget.files_changed, timeout=1000):
        qtbot.mouseClick(widget.clear_button, Qt.MouseButton.LeftButton)
    assert widget.paths() == []


def test_dropping_files_adds_them(qtbot, make_list, pdfs):
    widget = make_list()
    with qtbot.waitSignal(widget.files_changed, timeout=1000):
        event = drop(widget, pdfs[:2])
    assert event.isAccepted()
    assert names(widget) == ["a.pdf", "b.pdf"]


def test_add_files_dialog(qtbot, make_list, pdfs, monkeypatch):
    seen = {}

    def fake_dialog(parent, caption, folder, filter_):
        seen["filter"] = filter_
        return [str(p) for p in pdfs[:2]], filter_

    monkeypatch.setattr(QFileDialog, "getOpenFileNames", staticmethod(fake_dialog))
    widget = make_list()
    qtbot.mouseClick(widget.add_button, Qt.MouseButton.LeftButton)
    assert names(widget) == ["a.pdf", "b.pdf"]
    assert seen["filter"] == "PDF files (*.pdf *.PDF)"


def test_image_list_accepts_images_only(make_list, make_image, pdfs):
    widget = make_list("image+")
    widget.add_paths([make_image("photo.jpg"), pdfs[0]])
    assert names(widget) == ["photo.jpg"]
    assert "a.pdf (not an image file)" in widget.note.text()


def test_local_paths_ignores_web_links():
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile("/tmp/a.pdf"), QUrl("https://example.com/b.pdf")])
    assert local_paths(mime) == [Path("/tmp/a.pdf")]
