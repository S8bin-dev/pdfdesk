"""Convert from PDF tools."""

from __future__ import annotations

import pikepdf
import pymupdf
import pytest

from pdfdesk import cli
from pdfdesk.core.convert_from import (SLIDE_MAX, SLIDE_MIN, _cell_value, pdf_to_excel,
                                       pdf_to_images, pdf_to_markdown, pdf_to_pdfa,
                                       pdf_to_powerpoint, pdf_to_word, slide_size)
from pdfdesk.core.errors import InputError, OptionError, ToolCancelled
from tests.helpers import page_texts, requires_program
from pdfdesk.core.pages import PageSpec
from pdfdesk.core.registry import get_tool
from pdfdesk.core.runner import run_tool

# ---- PDF to images ----------------------------------------------------------

A4 = (595, 842)


def image_size(path):
    pix = pymupdf.Pixmap(str(path))
    return pix.width, pix.height


def test_pdf_to_images_is_registered():
    spec = get_tool("pdf-to-images")
    assert (spec.name, spec.category) == ("PDF to Images", "Convert from PDF")
    assert spec.output_is_dir
    assert [(o.name, o.default) for o in spec.options] == [
        ("format", "png"), ("dpi", 150), ("pages", PageSpec("all"))]


def test_every_page_as_png(sample_pdf, tmp_path):
    outs = pdf_to_images(sample_pdf, tmp_path / "imgs")
    assert [p.name for p in outs] == ["sample-001.png", "sample-002.png", "sample-003.png"]
    assert all(p.read_bytes().startswith(b"\x89PNG") for p in outs)


def test_jpg_format(sample_pdf, tmp_path):
    outs = pdf_to_images(sample_pdf, tmp_path / "imgs", format="jpg")
    assert [p.suffix for p in outs] == [".jpg"] * 3
    assert all(p.read_bytes().startswith(b"\xff\xd8") for p in outs)


@pytest.mark.parametrize("dpi", [72, 150, 300])
def test_dpi_sets_pixel_size(sample_pdf, tmp_path, dpi):
    out = pdf_to_images(sample_pdf, tmp_path / "imgs", dpi=dpi, pages=PageSpec.parse("1"))[0]
    w, h = image_size(out)
    assert (w, h) == pytest.approx((A4[0] * dpi / 72, A4[1] * dpi / 72), abs=1)


def test_some_pages_named_by_page_number(sample_pdf, tmp_path):
    outs = pdf_to_images(sample_pdf, tmp_path / "imgs", pages=PageSpec.parse("3, 1"))
    assert [p.name for p in outs] == ["sample-003.png", "sample-001.png"]
    assert sorted(p.name for p in (tmp_path / "imgs").iterdir()) == ["sample-001.png", "sample-003.png"]


def test_page_is_actually_rendered(make_pdf, tmp_path):
    """Text on the page shows up as dark pixels; a blank page would be all white."""
    pdf = make_pdf("t.pdf", pages=1, text="XXXXXXXX")
    out = pdf_to_images(pdf, tmp_path / "imgs", dpi=72)[0]
    pix = pymupdf.Pixmap(str(out))
    assert any(sum(pix.pixel(x, 65)) < 200 for x in range(72, 200))


def test_page_past_the_end(sample_pdf, tmp_path):
    with pytest.raises(OptionError, match="Page 4 doesn't exist") as err:
        pdf_to_images(sample_pdf, tmp_path / "imgs", pages=PageSpec.parse("4"))
    assert err.value.option == "pages"
    assert not (tmp_path / "imgs").exists()


@pytest.mark.parametrize("raw", [{"dpi": "71"}, {"dpi": "601"}, {"format": "gif"}])
def test_bad_options_refused(sample_pdf, tmp_path, raw):
    with pytest.raises(OptionError):
        run_tool(get_tool("pdf-to-images"), [sample_pdf], tmp_path / "imgs", raw)


def test_dpi_label_in_messages(sample_pdf, tmp_path):
    with pytest.raises(OptionError, match="^DPI must be between 72 and 600"):
        run_tool(get_tool("pdf-to-images"), [sample_pdf], tmp_path / "imgs", {"dpi": "50"})


def test_cancelled_leaves_no_output(sample_pdf, tmp_path, cancel_after):
    before = sorted(tmp_path.iterdir())
    with pytest.raises(ToolCancelled):
        pdf_to_images(sample_pdf, tmp_path / "imgs", progress=cancel_after(2))
    assert sorted(tmp_path.iterdir()) == before


def test_reports_progress(sample_pdf, tmp_path, progress_log):
    pdf_to_images(sample_pdf, tmp_path / "imgs", progress=progress_log)
    progress_log.assert_sane()
    assert [(d, t) for d, t, _ in progress_log.calls] == [(1, 3), (2, 3), (3, 3)]


def test_from_the_cli(sample_pdf):
    assert cli.main(["pdf-to-images", str(sample_pdf), "--format", "jpg",
                     "--dpi", "100", "--pages", "2-"]) == 0
    folder = sample_pdf.with_name("sample-pdf-to-images")
    assert sorted(p.name for p in folder.iterdir()) == ["sample-002.jpg", "sample-003.jpg"]


# ---- a report with a heading and a ruled table ----------------------------------

TABLE = [["Fruit", "Count", "Price"], ["Apples", "12", "1,234.50"], ["Pears", "7", "0.99"],
         ["Plums", "007", "n/a"]]


def ruled_table(page, rows, top=150):
    """Draw `rows` (lists of strings) as a ruled table, 110 × 22 pt cells."""
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            cell = pymupdf.Rect(72 + c * 110, top + r * 22, 182 + c * 110, top + 22 + r * 22)
            page.draw_rect(cell, color=(0, 0, 0), width=0.8)
            page.insert_text((cell.x0 + 5, cell.y1 - 7), text, fontsize=10)


@pytest.fixture
def report_pdf(tmp_path):
    """Page 1: a title, a sentence and a ruled 4×3 table. Page 2: one line of text."""
    path = tmp_path / "report.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 72), "Annual Report", fontsize=24)
        page.insert_text((72, 110), "Numbers for the year.", fontsize=11)
        ruled_table(page, TABLE)
        doc.new_page().insert_text((72, 72), "Closing words.", fontsize=11)
        doc.save(path)
    return path


# ---- PDF → Markdown -----------------------------------------------------------------

def test_pdf_to_markdown(report_pdf, tmp_path, progress_log, capsys):
    out = pdf_to_markdown(report_pdf, tmp_path / "report.md", progress=progress_log)
    progress_log.assert_sane()
    text = out.read_text(encoding="utf-8")
    assert "Annual Report" in text and "Closing words." in text
    assert "|Fruit|Count|Price|" in text.replace(" ", "")      # a Markdown table
    assert text.index("Annual Report") < text.index("Closing words.")


def test_pdf_to_markdown_some_pages(report_pdf, tmp_path):
    text = pdf_to_markdown(report_pdf, tmp_path / "out.md",
                           pages=PageSpec.parse("2")).read_text()
    assert "Closing words." in text and "Annual Report" not in text


def test_pdf_to_markdown_from_the_cli(report_pdf):
    assert cli.main(["pdf-to-markdown", str(report_pdf)]) == 0
    assert "Annual Report" in report_pdf.with_name("report-pdf-to-markdown.md").read_text()


def test_pdf_to_markdown_cancelled_leaves_no_output(report_pdf, tmp_path, cancel_after):
    before = sorted(tmp_path.iterdir())
    with pytest.raises(ToolCancelled):
        pdf_to_markdown(report_pdf, tmp_path / "out.md", progress=cancel_after(1))
    assert sorted(tmp_path.iterdir()) == before


# ---- PDF → PDF/A ----------------------------------------------------------------------

gs = requires_program("gs")


@gs
@pytest.mark.parametrize("version", ["1b", "2b", "3b"])
def test_pdf_to_pdfa(report_pdf, tmp_path, version):
    out = pdf_to_pdfa(report_pdf, tmp_path / "archive.pdf", standard=version)
    with pikepdf.open(out) as pdf:
        meta = pdf.open_metadata()
        assert meta.get("pdfaid:part") == version[0]
        assert meta.get("pdfaid:conformance") == "B"
        intents = pdf.Root.OutputIntents
        assert len(intents) == 1 and "/DestOutputProfile" in intents[0]
    assert "Annual Report" in page_texts(out)[0]


@gs
def test_pdf_to_pdfa_cancelled_leaves_no_output(report_pdf, tmp_path, cancel_after):
    before = sorted(tmp_path.iterdir())
    with pytest.raises(ToolCancelled):
        pdf_to_pdfa(report_pdf, tmp_path / "out.pdf", progress=cancel_after(2))
    assert sorted(tmp_path.iterdir()) == before


@gs
def test_pdf_to_pdfa_with_percent_in_the_name(report_pdf, tmp_path):
    out = pdf_to_pdfa(report_pdf, tmp_path / "archive %d 100%.pdf")
    assert "Annual Report" in page_texts(out)[0]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["archive %d 100%.pdf", "report.pdf"]


@gs
def test_pdf_to_pdfa_from_the_cli(report_pdf):
    assert cli.main(["pdf-to-pdfa", str(report_pdf)]) == 0
    assert report_pdf.with_name("report-pdf-to-pdfa.pdf").exists()


# ---- PDF → Excel -------------------------------------------------------------------------

def test_pdf_to_excel(report_pdf, tmp_path, progress_log):
    openpyxl = pytest.importorskip("openpyxl")
    out = pdf_to_excel(report_pdf, tmp_path / "tables.xlsx", progress=progress_log)
    progress_log.assert_sane()
    book = openpyxl.load_workbook(out)
    assert book.sheetnames == ["Page 1 table 1"]
    rows = [list(row) for row in book.active.iter_rows(values_only=True)]
    assert rows == [["Fruit", "Count", "Price"], ["Apples", 12, 1234.5], ["Pears", 7, 0.99],
                    ["Plums", "007", "n/a"]]          # "007" stays text: leading zeros matter


@pytest.mark.parametrize("text, value", [
    ("12", 12), ("-7", -7), ("0", 0), ("0.99", 0.99), ("1,234.50", 1234.5),
    ("1,234,567", 1234567), ("007", "007"),
    ("3,5", "3,5"), ("10,20", "10,20"), ("1,2,3", "1,2,3"), ("12,34.5", "12,34.5"),
    ("", None), (None, None), (" n/a ", "n/a"),
])
def test_excel_cell_values(text, value):
    # Only proper thousands groups count as numbers: "3,5" may be a decimal comma.
    assert _cell_value(text) == value
    assert type(_cell_value(text)) is type(value)


def test_pdf_to_excel_keeps_text_that_looks_like_a_formula(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    path = tmp_path / "sums.pdf"
    with pymupdf.open() as doc:
        ruled_table(doc.new_page(), [["Item", "Amount"], ["= Total", "3,5"],
                                     ["=SUM(A1:A9)", "12"]])
        doc.save(path)
    out = pdf_to_excel(path, tmp_path / "sums.xlsx")
    sheet = openpyxl.load_workbook(out).active
    assert [[c.value for c in row] for row in sheet.iter_rows()] == [
        ["Item", "Amount"], ["= Total", "3,5"], ["=SUM(A1:A9)", 12]]
    assert all(c.data_type != "f" for row in sheet.iter_rows() for c in row)


def test_pdf_to_excel_without_tables(sample_pdf, tmp_path):
    with pytest.raises(InputError, match="No tables were found"):
        pdf_to_excel(sample_pdf, tmp_path / "out.xlsx")
    assert not (tmp_path / "out.xlsx").exists()


def test_pdf_to_excel_output_name(report_pdf):
    assert cli.main(["pdf-to-excel", str(report_pdf)]) == 0
    assert report_pdf.with_name("report-pdf-to-excel.xlsx").exists()


# ---- PDF → PowerPoint ----------------------------------------------------------------------

def test_pdf_to_powerpoint(report_pdf, tmp_path, progress_log):
    pptx = pytest.importorskip("pptx")
    out = pdf_to_powerpoint(report_pdf, tmp_path / "deck.pptx", dpi=72, progress=progress_log)
    progress_log.assert_sane()
    deck = pptx.Presentation(out)
    assert len(deck.slides) == 2
    assert abs(deck.slide_width / deck.slide_height - 595 / 842) < 0.01   # A4 portrait
    first = deck.slides[0]
    assert len(first.shapes) == 1 and first.shapes[0].shape_type == 13   # a picture
    assert "Annual Report" in first.notes_slide.notes_text_frame.text
    assert deck.slides[1].notes_slide.notes_text_frame.text == "Closing words."


def test_pdf_to_powerpoint_some_pages(report_pdf, tmp_path):
    pptx = pytest.importorskip("pptx")
    out = pdf_to_powerpoint(report_pdf, tmp_path / "deck.pptx", pages=PageSpec.parse("2"))
    assert len(pptx.Presentation(out).slides) == 1


@pytest.mark.parametrize("points", [(595, 842), (5000, 2500), (36, 90), (6000, 30)])
def test_slide_size_stays_within_powerpoint_limits(points):
    # PowerPoint refuses slides outside 1–56 inches; the shape is kept when it can be.
    width, height = slide_size(points[0] * 12700, points[1] * 12700)
    assert SLIDE_MIN <= width <= SLIDE_MAX and SLIDE_MIN <= height <= SLIDE_MAX
    if max(points) / min(points) <= 56:
        assert abs(width / height - points[0] / points[1]) < 0.001


def test_pdf_to_powerpoint_poster_page(tmp_path):
    pptx = pytest.importorskip("pptx")
    path = tmp_path / "poster.pdf"
    with pymupdf.open() as doc:
        doc.new_page(width=5000, height=2500).insert_text((72, 72), "Poster")
        doc.save(path)
    deck = pptx.Presentation(pdf_to_powerpoint(path, tmp_path / "poster.pptx", dpi=72))
    assert deck.slide_width == SLIDE_MAX and deck.slide_height == SLIDE_MAX // 2


# ---- PDF → Word ------------------------------------------------------------------------------

def _docx_text(path):
    docx = pytest.importorskip("docx")
    document = docx.Document(path)
    cells = [cell.text for table in document.tables for row in table.rows for cell in row.cells]
    return " ".join([p.text for p in document.paragraphs] + cells)


def test_pdf_to_word(report_pdf, tmp_path, progress_log, capsys):
    out = pdf_to_word(report_pdf, tmp_path / "report.docx", progress=progress_log)
    progress_log.assert_sane()
    text = _docx_text(out)
    assert "Annual Report" in text and "Closing words." in text and "Apples" in text
    captured = capsys.readouterr()
    assert "[INFO]" not in captured.out + captured.err             # pdf2docx kept quiet


def test_pdf_to_word_some_pages(report_pdf, tmp_path):
    text = _docx_text(pdf_to_word(report_pdf, tmp_path / "out.docx", pages=PageSpec.parse("2")))
    assert "Closing words." in text and "Annual Report" not in text


def test_pdf_to_word_cancelled_leaves_no_output(report_pdf, tmp_path, cancel_after):
    before = sorted(tmp_path.iterdir())
    with pytest.raises(ToolCancelled):
        pdf_to_word(report_pdf, tmp_path / "out.docx", progress=cancel_after(2))
    assert sorted(tmp_path.iterdir()) == before


def test_pdf_to_word_reports_its_own_failures(report_pdf, tmp_path, monkeypatch):
    pdf2docx = pytest.importorskip("pdf2docx")

    def broken(self, *args, **kwargs):
        raise ValueError("odd page structure")
    monkeypatch.setattr(pdf2docx.Converter, "convert", broken)
    with pytest.raises(InputError, match="couldn't convert report.pdf: odd page structure"):
        pdf_to_word(report_pdf, tmp_path / "out.docx")
    assert not (tmp_path / "out.docx").exists()


def test_pdf_to_word_restores_logging(report_pdf, tmp_path):
    import logging
    root = logging.getLogger()
    before = root.level, list(root.handlers)
    pdf_to_word(report_pdf, tmp_path / "out.docx")
    assert (root.level, list(root.handlers)) == before


def test_pdf_to_word_from_the_cli(report_pdf):
    assert cli.main(["pdf-to-word", str(report_pdf)]) == 0
    assert "Annual Report" in _docx_text(report_pdf.with_name("report-pdf-to-word.docx"))


def test_new_conversions_are_registered():
    expected = {"pdf-to-markdown": "markdown", "pdf-to-pdfa": "pdf", "pdf-to-excel": "xlsx",
                "pdf-to-powerpoint": "pptx", "pdf-to-word": "docx"}
    for tool_id, kind in expected.items():
        spec = get_tool(tool_id)
        assert (spec.category, spec.output.kind) == ("Convert from PDF", kind)
