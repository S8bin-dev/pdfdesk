"""ToolPage: sections built from the spec, and when Run is allowed."""

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDropEvent  # noqa: E402

from pdfdesk.core.registry import all_tools, get_tool  # noqa: E402
from pdfdesk.gui.tool_page import ToolPage  # noqa: E402


@pytest.fixture
def page(qtbot):
    widget = ToolPage()
    qtbot.addWidget(widget)
    widget.resize(900, 800)
    widget.show()
    return widget


def open_tool(page, tool_id):
    page.set_tool(get_tool(tool_id))
    return page


def test_merge_page_has_files_and_output_but_no_options(page):
    open_tool(page, "merge")
    assert page.files is not None and page.files.spec.min == 2
    assert page.form is None
    assert page.output is not None
    assert not page.run_button.isEnabled()
    assert page.status.text() == "Add at least 2 PDF files."


def test_run_enabled_once_enough_files(page, make_pdf, tmp_path):
    open_tool(page, "merge")
    page.files.add_paths([make_pdf("a.pdf")])
    assert not page.run_button.isEnabled()
    page.files.add_paths([make_pdf("b.pdf")])
    assert page.run_button.isEnabled()
    assert page.status.text() == "Ready."
    assert page.output.path() == tmp_path / "a-merge.pdf"       # runner.default_output


def test_output_follows_the_first_file(page, make_pdf, tmp_path):
    open_tool(page, "merge")
    page.files.add_paths([make_pdf("a.pdf"), make_pdf("b.pdf")])
    page.files.list.setCurrentRow(1)
    page.files.move_selected(-1)
    assert page.output.path() == tmp_path / "b-merge.pdf"
    page.files.clear()
    assert page.output.path() is None


def test_a_chosen_output_is_kept(qtbot, page, make_pdf, tmp_path):
    open_tool(page, "merge")
    page.files.add_paths([make_pdf("a.pdf"), make_pdf("b.pdf")])
    page.output.edit.clear()
    qtbot.keyClicks(page.output.edit, str(tmp_path / "mine.pdf"))
    page.files.add_paths([make_pdf("c.pdf")])
    assert page.output.path() == tmp_path / "mine.pdf"


def test_blank_output_blocks_run(page, make_pdf):
    open_tool(page, "merge")
    page.files.add_paths([make_pdf("a.pdf"), make_pdf("b.pdf")])
    page.output.edit.clear()
    assert not page.run_button.isEnabled()
    assert page.status.text() == "Choose where to save the result."


def test_required_option_and_inline_errors_block_run(qtbot, page, sample_pdf):
    open_tool(page, "remove-pages")
    page.files.add_paths([sample_pdf])
    assert not page.run_button.isEnabled()
    assert page.status.text() == "Pages is required."

    pages = page.form.widgets["pages"].editor
    qtbot.keyClicks(pages, "5-2")
    assert not page.run_button.isEnabled()
    assert "'5-2' goes backwards" in page.run_button.toolTip()

    pages.clear()
    qtbot.keyClicks(pages, "2")
    assert page.run_button.isEnabled()


def test_folder_output_tools_suggest_a_folder(page, sample_pdf, tmp_path):
    open_tool(page, "pdf-to-images")
    page.files.add_paths([sample_pdf])
    assert page.output.path() == tmp_path / "sample-pdf-to-images"
    assert page.run_button.isEnabled()                         # defaults are valid


def test_dropping_anywhere_on_the_page_adds_files(page, make_pdf):
    open_tool(page, "merge")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(make_pdf(n))) for n in ("a.pdf", "b.pdf")])
    event = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, mime,
                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    page.dropEvent(event)
    assert event.isAccepted()
    assert [p.name for p in page.files.paths()] == ["a.pdf", "b.pdf"]


def test_reopening_the_same_tool_keeps_its_files(page, sample_pdf):
    open_tool(page, "rotate")
    page.files.add_paths([sample_pdf])
    open_tool(page, "rotate")
    assert page.files.paths() == [sample_pdf]

    open_tool(page, "split")
    assert page.files.paths() == []
    assert page.title.text() == "Split PDF"


@pytest.mark.parametrize("spec", all_tools(), ids=lambda s: s.id)
def test_every_registered_tool_gets_a_page(page, spec):
    page.set_tool(spec)
    assert page.title.text() == spec.name
    assert (page.form is None) == (not spec.options)
    assert not page.run_button.isEnabled()                     # no files yet
