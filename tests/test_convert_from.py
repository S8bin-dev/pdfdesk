"""Convert from PDF tools."""

from __future__ import annotations

import pymupdf
import pytest

from pdfdesk import cli
from pdfdesk.core.convert_from import pdf_to_images
from pdfdesk.core.errors import OptionError, ToolCancelled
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
