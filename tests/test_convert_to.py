"""Convert to PDF tools."""

from __future__ import annotations

import pymupdf
import pytest

from pdfdesk import cli
from pdfdesk.core.convert_to import MM, images_to_pdf
from pdfdesk.core.errors import InputError, OptionError, ToolCancelled
from pdfdesk.core.registry import get_tool
from pdfdesk.core.runner import run_tool

# ---- images to PDF ----------------------------------------------------------

RED, GREEN, BLUE = (255, 0, 0), (0, 255, 0), (0, 0, 255)


def page_sizes(path):
    with pymupdf.open(path) as doc:
        return [(round(p.rect.width, 1), round(p.rect.height, 1)) for p in doc]


def near(colour, target, tol=8):
    """JPEG is lossy: pure green may come back as (0, 255, 1)."""
    return all(abs(a - b) <= tol for a, b in zip(colour, target))


def assert_colours(path, expected):
    got = centre_colours(path)
    assert len(got) == len(expected) and all(map(near, got, expected)), got


def centre_colours(path):
    """The colour in the middle of each page: shows which image is where."""
    with pymupdf.open(path) as doc:
        out = []
        for page in doc:
            pix = page.get_pixmap(dpi=36)
            out.append(pix.pixel(pix.width // 2, pix.height // 2))
        return out


@pytest.fixture
def rgb(make_image):
    """red.png 120x80, green.jpg 80x120, blue.png 50x50 pixels (no DPI stored → read as 96 dpi)."""
    return (make_image("red.png", size=(120, 80), color=RED),
            make_image("green.jpg", size=(80, 120), color=GREEN),
            make_image("blue.png", size=(50, 50), color=BLUE))


def test_images_to_pdf_is_registered():
    spec = get_tool("images-to-pdf")
    assert (spec.name, spec.category) == ("Images to PDF", "Convert to PDF")
    assert spec.inputs.kind == "image" and spec.inputs.multiple
    assert [(o.name, o.default) for o in spec.options] == [("page_size", "fit"), ("margin", 0)]
    assert spec.options[0].choices == ("fit", "A4", "Letter")


def test_one_page_per_image_in_order(rgb, tmp_path):
    red, green, blue = rgb
    out = images_to_pdf([blue, red, green], tmp_path / "out.pdf")
    assert_colours(out, [BLUE, RED, GREEN])


def test_fit_makes_pages_the_size_of_the_images(rgb, tmp_path):
    out = images_to_pdf(list(rgb), tmp_path / "out.pdf")
    assert page_sizes(out) == [(90, 60), (60, 90), (37.5, 37.5)]   # pixels × 72/96


def test_fit_with_margin_grows_the_page(rgb, tmp_path):
    plain = images_to_pdf([rgb[0]], tmp_path / "plain.pdf")
    padded = images_to_pdf([rgb[0]], tmp_path / "padded.pdf", margin=10)
    (w, h), (pw, ph) = page_sizes(plain)[0], page_sizes(padded)[0]
    assert (pw - w, ph - h) == pytest.approx((20 * MM, 20 * MM), abs=0.1)


def test_a4_portrait_and_landscape(rgb, tmp_path):
    red, green, _ = rgb
    out = images_to_pdf([red, green], tmp_path / "out.pdf", page_size="A4")
    assert page_sizes(out) == [(842, 595), (595, 842)]      # wide image → landscape
    assert_colours(out, [RED, GREEN])


def test_letter_with_margin_keeps_image_inside(rgb, tmp_path):
    out = images_to_pdf([rgb[2]], tmp_path / "out.pdf", page_size="Letter", margin=20)
    assert page_sizes(out) == [(612, 792)]
    with pymupdf.open(out) as doc:
        pix = doc[0].get_pixmap(dpi=72)
        assert pix.pixel(5, 5) == (255, 255, 255)           # corner is margin, not image
        assert pix.pixel(306, 396) == BLUE


@pytest.mark.parametrize("raw", [{"page_size": "A3"}, {"margin": "51"}, {"margin": "-1"}])
def test_bad_options_refused(rgb, tmp_path, raw):
    with pytest.raises(OptionError):
        run_tool(get_tool("images-to-pdf"), [rgb[0]], tmp_path / "out.pdf", raw)


def test_fake_image_is_an_input_error(rgb, tmp_path):
    fake = tmp_path / "fake.png"
    fake.write_text("not an image")
    with pytest.raises(InputError, match="fake.png"):
        images_to_pdf([rgb[0], fake], tmp_path / "out.pdf")
    assert not (tmp_path / "out.pdf").exists()


def test_pdf_input_refused_by_runner(rgb, sample_pdf, tmp_path):
    with pytest.raises(InputError):
        run_tool(get_tool("images-to-pdf"), [rgb[0], sample_pdf], tmp_path / "out.pdf")


def test_cancelled_leaves_no_output(rgb, tmp_path, cancel_after):
    before = sorted(tmp_path.iterdir())
    with pytest.raises(ToolCancelled):
        images_to_pdf(list(rgb), tmp_path / "out.pdf", progress=cancel_after(2))
    assert sorted(tmp_path.iterdir()) == before


def test_reports_progress(rgb, tmp_path, progress_log):
    images_to_pdf(list(rgb), tmp_path / "out.pdf", progress=progress_log)
    progress_log.assert_sane()
    assert len(progress_log.calls) == 3


def test_from_the_cli(rgb, tmp_path):
    out = tmp_path / "album.pdf"
    assert cli.main(["images-to-pdf", *map(str, rgb), "-o", str(out),
                     "--page-size", "A4", "--margin", "15"]) == 0
    assert_colours(out, [RED, GREEN, BLUE])
