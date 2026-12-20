"""Edit tools."""

from __future__ import annotations

import math

import pymupdf
import pytest

from pdfdesk import cli
from pdfdesk.core.edit import MM, add_page_numbers, crop, rotate, watermark
from pdfdesk.core.errors import OptionError, ToolCancelled
from pdfdesk.core.pages import PageSpec
from pdfdesk.core.registry import get_tool
from pdfdesk.core.runner import run_tool
from tests.helpers import page_rotations, page_texts

# ---- rotate -----------------------------------------------------------------


def test_rotate_is_registered():
    spec = get_tool("rotate")
    assert (spec.name, spec.category) == ("Rotate PDF", "Edit")
    assert [o.name for o in spec.options] == ["angle", "pages"]


def test_rotate_all_pages_by_default(sample_pdf, tmp_path):
    out = rotate(sample_pdf, tmp_path / "out.pdf")
    assert page_rotations(out) == [90, 90, 90]
    assert page_texts(out) == ["Page 1", "Page 2", "Page 3"]
    assert page_rotations(sample_pdf) == [0, 0, 0]          # input untouched


@pytest.mark.parametrize("angle", [90, 180, 270])
def test_rotate_each_angle(sample_pdf, tmp_path, angle):
    out = rotate(sample_pdf, tmp_path / "out.pdf", angle=angle)
    assert page_rotations(out) == [angle] * 3


def test_rotate_some_pages(sample_pdf, tmp_path):
    out = rotate(sample_pdf, tmp_path / "out.pdf", angle=180, pages=PageSpec.parse("1, 3"))
    assert page_rotations(out) == [180, 0, 180]


def test_rotate_adds_to_existing_rotation(sample_pdf, tmp_path):
    once = rotate(sample_pdf, tmp_path / "once.pdf", angle=270)
    twice = rotate(once, tmp_path / "twice.pdf", angle=180)
    assert page_rotations(twice) == [90, 90, 90]


def test_rotate_page_past_the_end(sample_pdf, tmp_path):
    with pytest.raises(OptionError, match="Page 5 doesn't exist") as err:
        rotate(sample_pdf, tmp_path / "out.pdf", pages=PageSpec.parse("5"))
    assert err.value.option == "pages"
    assert not (tmp_path / "out.pdf").exists()


@pytest.mark.parametrize("angle", ["45", "0", "360"])
def test_rotate_refuses_other_angles(sample_pdf, tmp_path, angle):
    with pytest.raises(OptionError):
        run_tool(get_tool("rotate"), [sample_pdf], tmp_path / "out.pdf", {"angle": angle})


def test_rotate_cancelled_leaves_no_output(sample_pdf, tmp_path, cancel_after):
    before = sorted(tmp_path.iterdir())
    with pytest.raises(ToolCancelled):
        rotate(sample_pdf, tmp_path / "out.pdf", progress=cancel_after(2))
    assert sorted(tmp_path.iterdir()) == before


def test_rotate_from_the_cli(sample_pdf):
    assert cli.main(["rotate", str(sample_pdf), "--angle", "90", "--pages", "2-3"]) == 0
    assert page_rotations(sample_pdf.with_name("sample-rotate.pdf")) == [0, 90, 90]


# ---- helpers: words as the reader sees them ------------------------------------

def visible_words(path, index):
    """[(text, Rect in visible page coordinates)] for page `index`."""
    with pymupdf.open(path) as doc:
        page = doc[index]
        return [(w[4], pymupdf.Rect(w[:4]) * page.rotation_matrix)
                for w in page.get_text("words")]


def find_word(path, index, text):
    matches = [rect for word, rect in visible_words(path, index) if word == text]
    assert matches, f"{text!r} not on page {index + 1}: {visible_words(path, index)}"
    return matches[0]


def visible_line_angle(path, index, contains):
    """Counter-clockwise angle (degrees) of the text line containing `contains`."""
    with pymupdf.open(path) as doc:
        page = doc[index]
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                if contains in "".join(s["text"] for s in line["spans"]):
                    m = page.rotation_matrix
                    v = pymupdf.Point(line["dir"]) * pymupdf.Matrix(m.a, m.b, m.c, m.d, 0, 0)
                    return round(math.degrees(math.atan2(-v.y, v.x))) % 360
    raise AssertionError(f"{contains!r} not found on page {index + 1}")


# ---- add page numbers --------------------------------------------------------------

def test_page_numbers_is_registered():
    spec = get_tool("add-page-numbers")
    assert (spec.name, spec.category) == ("Add Page Numbers", "Edit")
    assert [o.name for o in spec.options] == ["position", "text", "first_number", "pages",
                                              "font_size"]


def test_page_numbers_default_bottom_centre(sample_pdf, tmp_path, progress_log):
    out = add_page_numbers(sample_pdf, tmp_path / "out.pdf", progress=progress_log)
    progress_log.assert_sane()
    for i in range(3):
        # The sample's own "Page 1" also has a word "1": take the lowest one.
        rect = max((r for w, r in visible_words(out, i) if w == str(i + 1)), key=lambda r: r.y1)
        assert rect.y1 > 842 - 15 * MM                       # near the bottom
        assert abs((rect.x0 + rect.x1) / 2 - 595 / 2) < 3     # centred
    assert page_texts(sample_pdf) == ["Page 1", "Page 2", "Page 3"]   # input untouched


@pytest.mark.parametrize("position, top, side", [
    ("top-left", True, "left"), ("top-right", True, "right"), ("top-center", True, "center"),
    ("bottom-left", False, "left"), ("bottom-right", False, "right"),
])
def test_page_numbers_positions(sample_pdf, tmp_path, position, top, side):
    out = add_page_numbers(sample_pdf, tmp_path / "out.pdf", position=position, text="#{n}")
    rect = find_word(out, 0, "#1")
    assert (rect.y1 < 100) is top
    centre = (rect.x0 + rect.x1) / 2
    assert {"left": centre < 100, "right": centre > 495,
            "center": abs(centre - 297.5) < 3}[side]


def test_page_numbers_wording_and_skipped_cover(sample_pdf, tmp_path):
    out = add_page_numbers(sample_pdf, tmp_path / "out.pdf", text="Page {n} of {total}",
                           pages=PageSpec.parse("2-"))
    assert page_texts(out) == ["Page 1", "Page 2\nPage 1 of 2", "Page 3\nPage 2 of 2"]


def test_page_numbers_first_number(sample_pdf, tmp_path):
    out = add_page_numbers(sample_pdf, tmp_path / "out.pdf", first_number=10, text="- {n} -")
    assert [t.splitlines()[-1] for t in page_texts(out)] == ["- 10 -", "- 11 -", "- 12 -"]


@pytest.mark.parametrize("rotation", [90, 180, 270])
def test_page_numbers_on_rotated_pages(sample_pdf, tmp_path, rotation):
    turned = rotate(sample_pdf, tmp_path / "turned.pdf", angle=rotation)
    out = add_page_numbers(turned, tmp_path / "out.pdf", text="No. {n}")
    with pymupdf.open(out) as doc:
        width, height = doc[0].rect.width, doc[0].rect.height       # as the reader sees it
    rect = find_word(out, 0, "No.")
    assert rect.y1 > height - 15 * MM                         # still at the visible bottom
    assert visible_line_angle(out, 0, "No. 1") == 0           # and reads left to right
    assert 0 < rect.x0 < width


def test_page_numbers_bad_options(sample_pdf, tmp_path):
    with pytest.raises(OptionError, match="Enter the text") as err:
        add_page_numbers(sample_pdf, tmp_path / "out.pdf", text="  ")
    assert err.value.option == "text"
    with pytest.raises(OptionError, match="Page 7 doesn't exist") as err:
        add_page_numbers(sample_pdf, tmp_path / "out.pdf", pages=PageSpec.parse("7"))
    assert err.value.option == "pages"
    assert not (tmp_path / "out.pdf").exists()


def test_page_numbers_cancelled_leaves_no_output(sample_pdf, tmp_path, cancel_after):
    before = sorted(tmp_path.iterdir())
    with pytest.raises(ToolCancelled):
        add_page_numbers(sample_pdf, tmp_path / "out.pdf", progress=cancel_after(2))
    assert sorted(tmp_path.iterdir()) == before


def test_page_numbers_from_the_cli(sample_pdf):
    assert cli.main(["add-page-numbers", str(sample_pdf), "--position", "top-right",
                     "--text", "p{n}"]) == 0
    texts = page_texts(sample_pdf.with_name("sample-add-page-numbers.pdf"))
    assert [f"p{i}" in t.splitlines() for i, t in enumerate(texts, 1)] == [True] * 3


# ---- watermark ------------------------------------------------------------------------

def test_watermark_is_registered():
    spec = get_tool("watermark")
    assert (spec.name, spec.category) == ("Add Watermark", "Edit")


def test_watermark_stamps_every_page_at_45_degrees(sample_pdf, tmp_path, progress_log):
    out = watermark(sample_pdf, tmp_path / "out.pdf", progress=progress_log)
    progress_log.assert_sane()
    for i in range(3):
        assert "CONFIDENTIAL" in page_texts(out)[i]
        assert visible_line_angle(out, i, "CONFIDENTIAL") == 45
        assert f"Page {i + 1}" in page_texts(out)[i]               # content kept


def test_watermark_is_see_through(sample_pdf, tmp_path):
    out = watermark(sample_pdf, tmp_path / "out.pdf", opacity=0.3)
    with pymupdf.open(out) as doc:
        states = [doc.xref_object(xref) for xref in range(1, doc.xref_length())
                  if "/ExtGState" in doc.xref_object(xref) or "/ca" in doc.xref_object(xref)]
    assert any("/ca .3" in s or "/ca 0.3" in s for s in states), states


def test_watermark_some_pages_angle_and_text(sample_pdf, tmp_path):
    out = watermark(sample_pdf, tmp_path / "out.pdf", text="DRAFT", angle=0,
                    pages=PageSpec.parse("2"))
    texts = page_texts(out)
    assert "DRAFT" not in texts[0] and "DRAFT" in texts[1] and "DRAFT" not in texts[2]
    assert visible_line_angle(out, 1, "DRAFT") == 0
    rect = find_word(out, 1, "DRAFT")
    assert abs((rect.x0 + rect.x1) / 2 - 297.5) < 3 and abs((rect.y0 + rect.y1) / 2 - 421) < 30


def test_watermark_long_text_shrinks_to_fit(sample_pdf, tmp_path):
    text = "THIS IS A VERY LONG WATERMARK THAT WOULD NEVER FIT AT SIXTY FOUR POINTS"
    out = watermark(sample_pdf, tmp_path / "out.pdf", text=text, angle=0)
    words = [rect for _, rect in visible_words(out, 0)]
    assert all(r.x0 >= 0 and r.x1 <= 595 for r in words)
    assert text in page_texts(out)[0].replace("\n", " ")


@pytest.mark.parametrize("rotation", [90, 270])
def test_watermark_on_rotated_pages(sample_pdf, tmp_path, rotation):
    turned = rotate(sample_pdf, tmp_path / "turned.pdf", angle=rotation)
    out = watermark(turned, tmp_path / "out.pdf", angle=30)
    assert visible_line_angle(out, 0, "CONFIDENTIAL") == 30


def test_watermark_needs_text(sample_pdf, tmp_path):
    with pytest.raises(OptionError, match="Enter the watermark text"):
        watermark(sample_pdf, tmp_path / "out.pdf", text="")


def test_watermark_from_the_cli(sample_pdf):
    assert cli.main(["watermark", str(sample_pdf), "--text", "COPY", "--color", "red",
                     "--opacity", "0.5"]) == 0
    assert "COPY" in page_texts(sample_pdf.with_name("sample-watermark.pdf"))[0]


# ---- crop ------------------------------------------------------------------------------

def page_size_mm(path, index=0):
    with pymupdf.open(path) as doc:
        rect = doc[index].rect
    return round(rect.width / MM), round(rect.height / MM)


def test_crop_when_the_mediabox_does_not_start_at_zero(tmp_path):
    # MediaBox [100 100 712 892]: PyMuPDF's cropbox and mediabox then use different
    # coordinates, and clamping one to the other used to cut 100 pt off the top too.
    src = tmp_path / "offset.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page(width=612, height=792)
        page.set_mediabox(pymupdf.Rect(100, 100, 712, 892))
        page.insert_text((200, 400), "Middle", fontsize=12)      # visible coordinates
        doc.save(src)
    assert page_texts(src) == ["Middle"]
    assert page_size_mm(src) == (216, 279)
    out = crop(src, tmp_path / "out.pdf", left=10)
    assert page_size_mm(out) == (206, 279)                       # only the left 10 mm went
    assert page_texts(out) == ["Middle"]


def test_crop_is_registered():
    spec = get_tool("crop")
    assert (spec.name, spec.category) == ("Crop PDF", "Edit")


def test_crop_margins(sample_pdf, tmp_path, progress_log):
    out = crop(sample_pdf, tmp_path / "out.pdf", top=10, bottom=20, left=5, right=15,
               progress=progress_log)
    progress_log.assert_sane()
    assert page_size_mm(sample_pdf) == (210, 297)
    assert page_size_mm(out) == (190, 267)
    assert page_texts(out) == ["Page 1", "Page 2", "Page 3"]     # the text was inside
    rect = find_word(out, 0, "Page")
    assert abs(rect.x0 - (72 - 5 * MM)) < 1                       # moved by the left cut


def test_crop_auto_trims_to_the_content(sample_pdf, tmp_path):
    out = crop(sample_pdf, tmp_path / "out.pdf", auto=True)
    width, height = page_size_mm(out)
    assert width < 40 and height < 15                              # just "Page 1"
    assert page_texts(out) == ["Page 1", "Page 2", "Page 3"]


def test_crop_auto_keeps_padding(sample_pdf, tmp_path):
    tight = page_size_mm(crop(sample_pdf, tmp_path / "tight.pdf", auto=True))
    padded = page_size_mm(crop(sample_pdf, tmp_path / "padded.pdf", auto=True,
                               top=5, bottom=5, left=5, right=5))
    assert padded == (tight[0] + 10, tight[1] + 10)


def test_crop_auto_leaves_blank_pages(tmp_path):
    path = tmp_path / "blank.pdf"
    with pymupdf.open() as doc:
        doc.new_page()
        doc.save(path)
    out = crop(path, tmp_path / "out.pdf", auto=True)
    assert page_size_mm(out) == (210, 297)


def test_crop_some_pages(sample_pdf, tmp_path):
    out = crop(sample_pdf, tmp_path / "out.pdf", top=50, pages=PageSpec.parse("2"))
    assert [page_size_mm(out, i) for i in range(3)] == [(210, 297), (210, 247), (210, 297)]


def test_crop_rotated_page_uses_what_the_reader_sees(sample_pdf, tmp_path):
    turned = rotate(sample_pdf, tmp_path / "turned.pdf", angle=90)
    assert page_size_mm(turned) == (297, 210)
    out = crop(turned, tmp_path / "out.pdf", top=30)              # the visible top
    assert page_size_mm(out) == (297, 180)


def test_crop_twice_adds_up(sample_pdf, tmp_path):
    once = crop(sample_pdf, tmp_path / "once.pdf", left=10, top=10)
    twice = crop(once, tmp_path / "twice.pdf", left=10, top=10)
    assert page_size_mm(twice) == (190, 277)
    assert abs(find_word(twice, 0, "Page").x0 - (72 - 20 * MM)) < 1


def test_crop_too_much(sample_pdf, tmp_path):
    with pytest.raises(OptionError, match="cuts away all of page 1"):
        crop(sample_pdf, tmp_path / "out.pdf", left=150, right=100)
    assert not (tmp_path / "out.pdf").exists()


def test_crop_from_the_cli(sample_pdf):
    assert cli.main(["crop", str(sample_pdf), "--auto"]) == 0
    assert page_size_mm(sample_pdf.with_name("sample-crop.pdf"))[0] < 40
