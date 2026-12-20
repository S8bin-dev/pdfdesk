"""Visual editors on tool pages (gui/visual): they fill in the tool's options."""

from __future__ import annotations

import json

import pymupdf
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage

from pdfdesk.core.edit import fill_form, form_fields
from pdfdesk.core.organize import organize
from pdfdesk.core.registry import all_tools, get_tool, load_tools
from pdfdesk.core.security import sign
from pdfdesk.gui.tool_page import ToolPage
from pdfdesk.gui.visual import VISUAL_EDITORS, sign_editor
from pdfdesk.gui.visual.form_editor import FormEditor
from pdfdesk.gui.visual.organize_editor import OrganizeEditor, order_text
from tests.helpers import page_rotations, page_texts


@pytest.fixture
def page(qtbot, dialogs):
    load_tools()
    widget = ToolPage(all_tools())
    qtbot.addWidget(widget)
    widget.resize(900, 800)
    widget.show()
    return widget


def open_tool(page, tool_id, paths=()):
    page.set_tool(get_tool(tool_id))
    if paths:
        page.load_files(paths)
    return page.editor


def option(page, name):
    return page.form.widgets[name].raw_value()


# ---- the hook ----------------------------------------------------------------------------

def test_editors_are_registered_for_real_tools():
    load_tools()
    ids = {spec.id for spec in all_tools()}
    assert set(VISUAL_EDITORS) <= ids


def test_tools_without_an_editor_have_none(page, sample_pdf):
    open_tool(page, "rotate", [sample_pdf])
    assert page.editor is None


def test_editor_sits_between_files_and_options(page):
    editor = open_tool(page, "organize")
    assert isinstance(editor, OrganizeEditor)
    column = page.body.layout()
    titles = [column.itemAt(i).widget().findChild(type(page.status), "sectionHeader").text()
              for i in range(column.count()) if column.itemAt(i).widget() is not None]
    assert titles == ["Files", "Pages", "Options", "Save to"]


# ---- organize ------------------------------------------------------------------------------

@pytest.mark.parametrize("items, text", [
    ([(0, 0), (1, 0), (2, 0)], "1-3"),
    ([(2, 0), (1, 0), (0, 0)], "3-1"),
    ([(0, 0), (2, 0), (1, 90), (3, 90)], "1, 3, 2@90, 4@90"),
    ([(0, 90), (1, 90), (4, 0)], "1-2@90, 5"),
    ([(0, 0), (0, 0)], "1, 1"),
    ([], ""),
])
def test_order_text(items, text):
    assert order_text(items) == text


def test_organize_editor_shows_the_pages(page, sample_pdf):
    editor = open_tool(page, "organize", [sample_pdf])
    assert editor.pages.count() == 3
    assert [editor.pages.item(i).text() for i in range(3)] == ["1", "2", "3"]
    assert not editor.pages.item(0).icon().isNull()
    assert option(page, "order") == "1-3"
    assert page.run_button.isEnabled()


def test_organize_editor_writes_the_order(page, sample_pdf, tmp_path):
    editor = open_tool(page, "organize", [sample_pdf])
    moved = editor.pages.takeItem(2)                      # what a drag does
    editor.pages.insertItem(0, moved)
    assert option(page, "order") == "3, 1-2"
    editor.pages.item(1).setSelected(True)
    editor.turn(90)
    assert editor.pages.item(1).text() == "1  ↻90°"
    assert option(page, "order") == "3, 1@90, 2"
    editor.pages.clearSelection()
    editor.pages.item(2).setSelected(True)
    editor.remove_selected()
    assert option(page, "order") == "3, 1@90"
    out = organize(sample_pdf, tmp_path / "out.pdf", order=option(page, "order"))
    assert page_texts(out) == ["Page 3", "Page 1"] and page_rotations(out) == [0, 90]


def test_organize_editor_turn_left_and_start_over(page, sample_pdf):
    editor = open_tool(page, "organize", [sample_pdf])
    editor.pages.item(0).setSelected(True)
    editor.left_button.click()
    assert option(page, "order") == "1@270, 2-3"
    editor.reset_button.click()
    assert option(page, "order") == "1-3" and editor.pages.count() == 3


def test_organize_editor_keeps_at_least_one_page(page, sample_pdf):
    editor = open_tool(page, "organize", [sample_pdf])
    editor.pages.selectAll()
    assert not editor.remove_button.isEnabled()
    editor.remove_selected()
    assert editor.pages.count() == 3


def test_organize_editor_without_a_file_or_with_a_locked_one(page, make_pdf):
    editor = open_tool(page, "organize")
    assert editor.pages.isHidden() and "Add a PDF" in editor.message.text()
    page.load_files([make_pdf("locked.pdf", password="pw")])
    assert editor.pages.isHidden() and "locked" in editor.message.text()
    page.files.clear()
    assert "Add a PDF" in editor.message.text() and option(page, "order") is None


# ---- fill form ----------------------------------------------------------------------------

@pytest.fixture
def form_pdf(tmp_path):
    path = tmp_path / "form.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        for kind, name, rect, extra in [
            (pymupdf.PDF_WIDGET_TYPE_TEXT, "Name", (72, 72, 300, 92), {}),
            (pymupdf.PDF_WIDGET_TYPE_CHECKBOX, "Agree", (72, 110, 90, 128), {}),
            (pymupdf.PDF_WIDGET_TYPE_COMBOBOX, "Country", (72, 140, 300, 160),
             {"choice_values": ["Nepal", "USA"]}),
            (pymupdf.PDF_WIDGET_TYPE_TEXT, "Ref", (72, 180, 300, 200),
             {"field_value": "A-1", "field_flags": pymupdf.PDF_FIELD_IS_READ_ONLY}),
        ]:
            widget = pymupdf.Widget()
            widget.field_type, widget.field_name, widget.rect = kind, name, pymupdf.Rect(rect)
            for key, value in extra.items():
                setattr(widget, key, value)
            page.add_widget(widget)
        doc.save(path)
    return path


def test_form_editor_lists_the_fields(page, form_pdf):
    editor = open_tool(page, "fill-form", [form_pdf])
    assert isinstance(editor, FormEditor)
    assert list(editor.inputs) == ["Name", "Agree", "Country"]     # Ref is read-only
    assert editor.layout_.rowCount() == 4
    assert option(page, "values") is None                         # nothing changed yet


def test_form_editor_writes_only_changed_fields(page, form_pdf, tmp_path):
    editor = open_tool(page, "fill-form", [form_pdf])
    editor.inputs["Name"].setText("Jane Doe")
    editor.inputs["Agree"].setChecked(True)
    assert option(page, "values") == "Name = Jane Doe\nAgree = yes"
    editor.inputs["Country"].setCurrentText("USA")
    editor.inputs["Agree"].setChecked(False)                      # back to how it was
    assert option(page, "values") == "Name = Jane Doe\nCountry = USA"
    out = fill_form(form_pdf, tmp_path / "out.pdf", values=option(page, "values"))
    values = {f.name: f.value for f in form_fields(out)}
    assert values["Name"] == "Jane Doe" and values["Country"] == "USA"


def test_form_editor_line_breaks(page, form_pdf):
    editor = open_tool(page, "fill-form", [form_pdf])
    editor.inputs["Name"].setText("A\\nB")
    assert option(page, "values") == "Name = A\\nB"


def test_form_editor_messages(page, form_pdf, sample_pdf):
    editor = open_tool(page, "fill-form")
    assert "Add a PDF form" in editor.message.text()
    page.load_files([sample_pdf])
    assert editor.message.text() == "This PDF has no form fields." and not editor.inputs
    page.load_files([form_pdf])
    assert "Change the fields" in editor.message.text() and len(editor.inputs) == 3


# ---- sign ------------------------------------------------------------------------------------

@pytest.fixture
def signatures(tmp_path, monkeypatch):
    """Made signatures go to a test folder, not the real temp folder."""
    folder = tmp_path / "signatures"
    folder.mkdir()
    monkeypatch.setattr(sign_editor, "signature_dir", lambda: folder)
    return folder


def draw_scribble(pad):
    pad.add_stroke([QPointF(30 + 6 * i, 80 + (15 if i % 2 else -15)) for i in range(40)])
    pad.add_stroke([QPointF(40, 110), QPointF(260, 105)])


def ink_pixels(image):
    return sum(1 for y in range(0, image.height(), 3) for x in range(0, image.width(), 3)
               if image.pixelColor(x, y).alpha() > 128)


def test_sign_editor_draw_and_use(page, sample_pdf, signatures, tmp_path):
    editor = open_tool(page, "sign", [sample_pdf])
    assert not editor.use_button.isEnabled()                  # nothing drawn yet
    draw_scribble(editor.pad)
    assert editor.use_button.isEnabled()
    path = editor.use_signature()
    assert path.parent == signatures and option(page, "signature") == str(path)
    image = QImage(str(path))
    assert image.hasAlphaChannel() and image.pixelColor(0, 0).alpha() == 0   # transparent
    assert ink_pixels(image) > 50
    assert image.width() > image.height()                     # cropped to the ink
    assert page.run_button.isEnabled()
    out = sign(sample_pdf, tmp_path / "out.pdf", signature=path)
    with pymupdf.open(out) as doc:
        assert len(doc[2].get_images()) == 1


def test_sign_editor_clear(page, signatures):
    editor = open_tool(page, "sign")
    draw_scribble(editor.pad)
    editor.pad.clear()
    assert editor.pad.is_empty() and not editor.use_button.isEnabled()
    assert editor.use_signature() is None and option(page, "signature") is None


def test_sign_editor_typed_name(page, signatures):
    editor = open_tool(page, "sign")
    editor.tabs.setCurrentIndex(1)
    assert not editor.use_button.isEnabled()
    editor.name.setText("Jane Doe")
    path = editor.use_signature()
    image = QImage(str(path))
    assert ink_pixels(image) > 50 and image.width() > 2 * image.height()
    assert "Using your signature" in editor.saved.text()


# ---- page preview + redact -------------------------------------------------------------------

def drag(view, top_left_mm, bottom_right_mm, qtbot=None):
    """Drag on the preview from one point to another (mm), as the mouse would."""
    canvas = view.canvas
    start = canvas.to_px(QPointF(*top_left_mm)).toPoint()
    end = canvas.to_px(QPointF(*bottom_right_mm)).toPoint()
    if qtbot is not None:
        qtbot.mousePress(canvas, Qt.MouseButton.LeftButton, pos=start)
        qtbot.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=end)
    else:
        canvas.finish(QPointF(start), QPointF(end))


def test_page_view_maps_pixels_and_millimetres(page, sample_pdf):
    view = open_tool(page, "redact", [sample_pdf]).view
    assert view.page_count == 3 and view.position.text() == "Page 1 of 3"
    width_mm, height_mm = view.page_size_mm()
    assert (round(width_mm), round(height_mm)) == (210, 297)
    corner = view.canvas.to_px(QPointF(210, 297)) - view.canvas.to_px(QPointF(0, 0))
    assert abs(corner.x() - view.canvas.pixmap.width()) < 1
    back = view.canvas.to_mm(view.canvas.to_px(QPointF(33.3, 44.4)))
    assert abs(back.x() - 33.3) < 0.01 and abs(back.y() - 44.4) < 0.01


def areas_of(page):
    """[(page number, [x0, y0, x1, y1])] from the areas option."""
    lines = (option(page, "areas") or "").splitlines()
    return [(int(n), [float(v) for v in box.split(",")])
            for n, box in (line.split(":") for line in lines)]


def close_to(numbers, expected, tolerance=0.5):          # a screen pixel is ~0.4 mm
    return all(abs(a - b) <= tolerance for a, b in zip(numbers, expected))


def test_redact_editor_drag_adds_an_area(qtbot, page, sample_pdf):
    editor = open_tool(page, "redact", [sample_pdf])
    drag(editor.view, (10, 20), (60, 40), qtbot)
    [(number, box)] = areas_of(page)
    assert number == 1 and close_to(box, [10, 20, 60, 40])
    editor.view.next_button.click()
    drag(editor.view, (60, 40), (10, 20))                 # any direction
    assert [n for n, _ in areas_of(page)] == [1, 2]
    assert close_to(areas_of(page)[1][1], [10, 20, 60, 40])
    assert [o.page for o in editor.view.canvas.overlays] == [1]   # only this page's boxes
    editor.undo_button.click()
    assert [n for n, _ in areas_of(page)] == [1]
    editor.clear_button.click()
    assert option(page, "areas") is None and not editor.undo_button.isEnabled()


def test_redact_editor_a_click_is_not_a_box(qtbot, page, sample_pdf):
    editor = open_tool(page, "redact", [sample_pdf])
    drag(editor.view, (10, 20), (10.2, 20.2), qtbot)
    assert option(page, "areas") is None


def test_redact_editor_shows_typed_areas_and_search_hits(page, sample_pdf):
    editor = open_tool(page, "redact", [sample_pdf])
    page.form.widgets["areas"].set_raw_value("1: 5,5,50,15")
    page.form.widgets["search"].set_raw_value("Page")
    overlays = editor.view.canvas.overlays
    assert [(o.filled, o.color.name()) for o in overlays] == [(True, "#000000"),
                                                             (False, "#e5484d")]
    assert editor.hits_on_page == 1
    page.form.widgets["regex"].set_raw_value(True)
    page.form.widgets["search"].set_raw_value("(unclosed")  # half-typed pattern: no crash
    assert len(editor.view.canvas.overlays) == 1


@pytest.mark.parametrize("rotation", [0, 90])
def test_redact_a_box_drawn_on_the_preview(page, sample_pdf, tmp_path, rotation):
    from pdfdesk.core.edit import rotate
    from pdfdesk.core.security import redact
    src = rotate(sample_pdf, tmp_path / "turned.pdf", angle=rotation) if rotation else sample_pdf
    editor = open_tool(page, "redact", [src])
    with pymupdf.open(src) as doc:
        seen = doc[0].search_for("Page")[0] * doc[0].rotation_matrix
    mm = [v / (72 / 25.4) for v in seen]
    drag(editor.view, (mm[0] - 1, mm[1] - 1), (mm[2] + 1, mm[3] + 1))
    out = redact(src, tmp_path / "out.pdf", areas=option(page, "areas"))
    assert "Page" not in page_texts(out)[0] and "1" in page_texts(out)[0]
    assert page_texts(out)[1] == "Page 2"


def test_redact_editor_with_a_locked_file(page, make_pdf):
    editor = open_tool(page, "redact", [make_pdf("locked.pdf", password="pw")])
    assert editor.view.canvas.isHidden() and "locked" in editor.view.message.text()


# ---- edit PDF --------------------------------------------------------------------------------

def test_edit_editor_click_places_text(qtbot, page, sample_pdf, tmp_path):
    from pdfdesk.core.edit import edit_pdf
    editor = open_tool(page, "edit-pdf", [sample_pdf])
    editor.text.setText("Approved")
    drag(editor.view, (40, 120), (40, 120), qtbot)            # a click
    items = json.loads(option(page, "edits"))
    assert len(items) == 1 and items[0]["type"] == "text" and items[0]["page"] == 1
    assert close_to([items[0]["x"], items[0]["y"]], [40, 120])
    assert [o.page for o in editor.view.canvas.overlays] == [0]        # drawn on the preview
    out = edit_pdf(sample_pdf, tmp_path / "out.pdf", edits=option(page, "edits"))
    with pymupdf.open(out) as doc:
        [hit] = doc[0].search_for("Approved")
    assert abs(hit.x0 / (72 / 25.4) - 40) < 1.5 and abs(hit.y0 / (72 / 25.4) - 120) < 3


def test_edit_editor_drag_draws_whiteout_and_boxes(page, sample_pdf):
    editor = open_tool(page, "edit-pdf", [sample_pdf])
    editor.mode.setCurrentText("White-out")
    assert editor.text.isHidden()
    drag(editor.view, (10, 10), (100, 40))
    editor.mode.setCurrentText("Box")
    editor.view.next_button.click()
    drag(editor.view, (20, 30), (50, 60))
    items = json.loads(option(page, "edits"))
    assert [(i["type"], i["page"]) for i in items] == [("whiteout", 1), ("rect", 2)]
    assert close_to([items[0][k] for k in ("x", "y", "w", "h")], [10, 10, 90, 30])
    assert [o.filled for o in editor.view.canvas.overlays] == [False]   # the box on page 2
    editor.undo_button.click()
    assert [i["type"] for i in json.loads(option(page, "edits"))] == ["whiteout"]
    editor.clear_button.click()
    assert option(page, "edits") is None and not editor.undo_button.isEnabled()


def test_edit_editor_needs_text_and_valid_json(page, sample_pdf):
    editor = open_tool(page, "edit-pdf", [sample_pdf])
    drag(editor.view, (40, 120), (40, 120))
    assert option(page, "edits") is None and "Type the text" in editor.hint.text()
    page.form.widgets["edits"].set_raw_value("[{ half typed")
    editor.text.setText("Hi")
    drag(editor.view, (40, 120), (40, 120))
    assert option(page, "edits") == "[{ half typed"           # not overwritten
    assert "isn't a valid JSON list" in editor.hint.text()


def test_edit_editor_shows_typed_items(page, sample_pdf):
    editor = open_tool(page, "edit-pdf", [sample_pdf])
    page.form.widgets["edits"].set_raw_value(
        '{"page": "1-2", "type": "rect", "x": 5, "y": 5, "w": 20, "h": 10}')
    assert len(editor.view.canvas.overlays) == 1
    editor.view.next_button.click()
    assert len(editor.view.canvas.overlays) == 1
