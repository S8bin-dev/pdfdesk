"""Running tools from the GUI, end to end: files in, click Run, check the output.

Dialogs never open: `dialogs` replaces `messages.show_error` and
`messages.confirm_overwrite` with recorders.
"""

import dataclasses

import pymupdf
import pytest

pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from pdfdesk.core.errors import InputError  # noqa: E402
from pdfdesk.core.registry import get_tool  # noqa: E402
from pdfdesk.gui import messages  # noqa: E402
from pdfdesk.gui.tool_page import ToolPage  # noqa: E402
from tests.helpers import page_rotations, page_texts  # noqa: E402


class Dialogs:
    def __init__(self):
        self.errors = []
        self.confirms = []
        self.replace = True            # answer to "Replace?"

    def show_error(self, parent, exc):
        self.errors.append(exc)

    def confirm_overwrite(self, parent, path, is_dir):
        self.confirms.append(path)
        return self.replace


@pytest.fixture
def dialogs(monkeypatch):
    recorder = Dialogs()
    monkeypatch.setattr(messages, "show_error", recorder.show_error)
    monkeypatch.setattr(messages, "confirm_overwrite", recorder.confirm_overwrite)
    return recorder


@pytest.fixture
def page(qtbot, dialogs):
    widget = ToolPage()
    qtbot.addWidget(widget)
    widget.show()
    return widget


def prepare(page, tool_id, files, **options):
    page.set_tool(get_tool(tool_id))
    page.files.add_paths(files)
    for name, value in options.items():
        page.form.widgets[name].set_raw_value(value)
    assert page.run_button.isEnabled(), page.problems()
    return page


def click_run(qtbot, page):
    qtbot.mouseClick(page.run_button, Qt.MouseButton.LeftButton)


# ---- every Phase 2 tool works from the GUI --------------------------------

def test_merge(qtbot, page, make_pdf, tmp_path, dialogs):
    a, b = make_pdf("a.pdf", pages=1, text="A"), make_pdf("b.pdf", pages=1, text="B")
    prepare(page, "merge", [a, b])
    page.files.list.setCurrentRow(1)
    page.files.move_selected(-1)                     # reorder: b first
    click_run(qtbot, page)
    assert dialogs.errors == []
    assert page_texts(tmp_path / "b-merge.pdf") == ["B", "A"]
    assert page.status.text().startswith("Saved b-merge.pdf (")


def test_split(qtbot, page, sample_pdf, tmp_path):
    prepare(page, "split", [sample_pdf], every=2)
    click_run(qtbot, page)
    folder = tmp_path / "sample-split"
    parts = sorted(folder.iterdir())
    assert [page_texts(p) for p in parts] == [["Page 1", "Page 2"], ["Page 3"]]
    assert page.status.text().startswith("Saved 2 files in sample-split/ (")


def test_remove_pages(qtbot, page, sample_pdf, tmp_path):
    prepare(page, "remove-pages", [sample_pdf], pages="2")
    click_run(qtbot, page)
    assert page_texts(tmp_path / "sample-remove-pages.pdf") == ["Page 1", "Page 3"]


def test_rotate(qtbot, page, sample_pdf, tmp_path):
    prepare(page, "rotate", [sample_pdf], angle=180, pages="2")
    click_run(qtbot, page)
    assert page_rotations(tmp_path / "sample-rotate.pdf") == [0, 180, 0]


def test_images_to_pdf(qtbot, page, make_image, tmp_path):
    images = [make_image("one.png"), make_image("two.jpg", color=(0, 0, 255))]
    prepare(page, "images-to-pdf", images, page_size="A4")
    click_run(qtbot, page)
    with pymupdf.open(tmp_path / "one-images-to-pdf.pdf") as doc:
        assert doc.page_count == 2
        rect = doc[0].rect           # A4, turned sideways for a landscape image
        assert (round(rect.width), round(rect.height)) == (842, 595)


def test_pdf_to_images(qtbot, page, sample_pdf, tmp_path):
    prepare(page, "pdf-to-images", [sample_pdf], format="jpg", pages="1-2")
    click_run(qtbot, page)
    out = sorted(p.suffix for p in (tmp_path / "sample-pdf-to-images").iterdir())
    assert out == [".jpg", ".jpg"]


def test_ctrl_enter_runs(qtbot, page, sample_pdf, tmp_path):
    prepare(page, "rotate", [sample_pdf])
    page.activateWindow()
    qtbot.waitActive(page)
    qtbot.keyClick(page.run_button, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    assert (tmp_path / "sample-rotate.pdf").exists()


# ---- after a run -----------------------------------------------------------

def test_next_suggestion_avoids_the_file_just_written(qtbot, page, sample_pdf, tmp_path):
    prepare(page, "rotate", [sample_pdf])
    click_run(qtbot, page)
    assert page.output.path() == tmp_path / "sample-rotate (2).pdf"
    assert page.status.text().startswith("Saved sample-rotate.pdf")   # result stays visible


def test_existing_output_asks_first(qtbot, page, sample_pdf, tmp_path, dialogs):
    target = tmp_path / "mine.pdf"
    prepare(page, "rotate", [sample_pdf])
    page.output.edit.clear()
    qtbot.keyClicks(page.output.edit, str(target))      # user-chosen: kept after a run
    click_run(qtbot, page)
    assert page_rotations(target) == [90, 90, 90]
    assert dialogs.confirms == []                       # didn't exist yet: no question

    page.form.widgets["angle"].set_raw_value(270)
    dialogs.replace = False
    click_run(qtbot, page)
    assert dialogs.confirms == [target]
    assert page_rotations(target) == [90, 90, 90]       # "No": untouched

    dialogs.replace = True
    click_run(qtbot, page)
    assert page_rotations(target) == [270, 270, 270]    # "Yes": replaced


# ---- errors ----------------------------------------------------------------

def test_user_error_is_shown_and_marks_the_option(qtbot, page, sample_pdf, tmp_path, dialogs):
    prepare(page, "remove-pages", [sample_pdf], pages="9")    # valid syntax, no page 9
    click_run(qtbot, page)
    assert len(dialogs.errors) == 1
    message = dialogs.errors[0].message
    assert "Page 9" in message
    assert page.form.error_labels["pages"].text() == message
    assert not (tmp_path / "sample-remove-pages.pdf").exists()
    assert QApplication.overrideCursor() is None              # busy cursor restored
    assert not page.status.text().startswith("Saved")


def test_bug_in_a_tool_is_shown_not_crashed(qtbot, page, sample_pdf, make_tool, dialogs):
    def boom(src, output, *, progress=None):
        raise RuntimeError("kaboom")

    spec = dataclasses.replace(make_tool("boom", "Boom", "Edit"), func=boom)
    page.set_tool(spec)
    page.files.add_paths([sample_pdf])
    click_run(qtbot, page)
    assert [type(e) for e in dialogs.errors] == [RuntimeError]
    assert QApplication.overrideCursor() is None
    assert page.run_button.isEnabled()                         # can try again


# ---- the dialogs themselves -------------------------------------------------

def test_error_box_for_user_errors(qtbot):
    box = messages.error_box(None, InputError("x.pdf isn't a PDF.", hint="Pick another file."))
    qtbot.addWidget(box)
    assert box.icon() == QMessageBox.Icon.Warning
    assert box.text() == "x.pdf isn't a PDF."
    assert box.informativeText() == "Pick another file."
    assert box.detailedText() == ""


def test_error_box_for_bugs_has_the_traceback(qtbot):
    try:
        raise ValueError("bad state")
    except ValueError as exc:
        box = messages.error_box(None, exc)
    qtbot.addWidget(box)
    assert box.icon() == QMessageBox.Icon.Critical
    assert box.informativeText() == "ValueError: bad state"
    assert "Traceback" in box.detailedText()


@pytest.mark.parametrize("answer, expected", [
    (QMessageBox.StandardButton.Yes, True),
    (QMessageBox.StandardButton.No, False),
], ids=["yes", "no"])
def test_confirm_overwrite(monkeypatch, tmp_path, answer, expected):
    asked = {}

    def fake_question(parent, title, text, buttons, default):
        asked.update(text=text, default=default)
        return answer

    monkeypatch.setattr(QMessageBox, "question", staticmethod(fake_question))
    assert messages.confirm_overwrite(None, tmp_path / "out.pdf", False) is expected
    assert "out.pdf" in asked["text"]
    assert asked["default"] == QMessageBox.StandardButton.No          # safe default
