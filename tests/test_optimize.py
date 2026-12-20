"""Optimize tools."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

import pikepdf
import pymupdf
import pytest

from pdfdesk import cli
from pdfdesk.core.errors import InputError, OptionError, PasswordRequired, ToolCancelled
from pdfdesk.core.optimize import compress, ocr, repair
from pdfdesk.core.registry import get_tool
from pdfdesk.core.runner import run_tool
from tests.helpers import page_texts, requires_program


def photo_pdf(folder: Path, name: str = "photo.pdf", pages: int = 2) -> Path:
    """Pages with a big photo-like image (smooth colour blobs: small noise scaled up,
    about 300 dpi on the page) and a caption. Pure noise would be a bad stand-in:
    JPEG can't shrink it, so the compression levels wouldn't order by size."""
    path = folder / name
    with pymupdf.open() as doc:
        for n in range(1, pages + 1):
            page = doc.new_page()
            seed = pymupdf.Pixmap(pymupdf.csRGB, 40, 48, os.urandom(40 * 48 * 3), False)
            pix = pymupdf.Pixmap(seed, 2000, 2400, None)          # scaled up: smooth blobs
            page.insert_image(pymupdf.Rect(50, 100, 545, 700), pixmap=pix)
            page.insert_text((72, 72), f"Photo {n}", fontsize=20)
        doc.save(path, deflate=True)
    return path


# ---- compress --------------------------------------------------------------

gs = requires_program("gs")


def test_compress_is_registered():
    spec = get_tool("compress")
    assert (spec.name, spec.category) == ("Compress PDF", "Optimize")
    assert [(o.name, o.choices, o.default) for o in spec.options] == [
        ("level", ("low", "recommended", "extreme"), "recommended")]


@gs
def test_compress_writes_the_output(sample_pdf, tmp_path, progress_log):
    out = compress(sample_pdf, tmp_path / "out.pdf", progress=progress_log)
    assert page_texts(out) == ["Page 1", "Page 2", "Page 3"]
    progress_log.assert_sane()


@gs
def test_compress_makes_images_smaller(tmp_path):
    src = photo_pdf(tmp_path)
    sizes = {}
    for level in ("low", "recommended", "extreme"):
        out = compress(src, tmp_path / f"{level}.pdf", level=level)
        sizes[level] = out.stat().st_size
        assert page_texts(out) == ["Photo 1", "Photo 2"]
    original = src.stat().st_size
    assert sizes["extreme"] < sizes["recommended"] < sizes["low"] < original
    assert sizes["recommended"] < original / 4


@gs
def test_compress_never_makes_a_file_bigger(make_pdf, tmp_path):
    src = make_pdf("tiny.pdf", pages=1)
    out = compress(src, tmp_path / "out.pdf", level="low")
    assert out.stat().st_size <= src.stat().st_size


def test_compress_refuses_a_locked_pdf(make_pdf, tmp_path):
    src = make_pdf("locked.pdf", password="secret")
    with pytest.raises(PasswordRequired):
        compress(src, tmp_path / "out.pdf")
    assert not (tmp_path / "out.pdf").exists()


@gs
def test_compress_cancelled_leaves_no_output(tmp_path, cancel_after):
    src = photo_pdf(tmp_path)
    before = sorted(tmp_path.iterdir())
    with pytest.raises(ToolCancelled):
        compress(src, tmp_path / "out.pdf", progress=cancel_after(2))   # cancel while gs runs
    assert sorted(tmp_path.iterdir()) == before


@gs
def test_compress_through_the_runner(sample_pdf, tmp_path):
    result = run_tool(get_tool("compress"), [sample_pdf], tmp_path / "out.pdf",
                      {"level": "extreme"})
    assert result.outputs == [tmp_path / "out.pdf"]


@gs
@pytest.mark.parametrize("name", ["report 100%.pdf", "x%d.pdf", "%s%%.pdf"])
def test_compress_with_percent_in_the_name(tmp_path, name):
    # Ghostscript reads "%d" in an output name as a page pattern: it must be escaped.
    src = photo_pdf(tmp_path, pages=1)
    folder = tmp_path / "out"
    folder.mkdir()
    out = compress(src, folder / name)
    assert [p.name for p in folder.iterdir()] == [name]       # nothing else left behind
    assert page_texts(out) == ["Photo 1"]


@gs
def test_compress_from_the_cli(sample_pdf):
    assert cli.main(["compress", str(sample_pdf), "--level", "extreme"]) == 0
    assert sample_pdf.with_name("sample-compress.pdf").exists()


# ---- repair ----------------------------------------------------------------


def test_repair_is_registered():
    spec = get_tool("repair")
    assert (spec.name, spec.category) == ("Repair PDF", "Optimize")


def test_repair_writes_the_output(sample_pdf, tmp_path, progress_log):
    out = repair(sample_pdf, tmp_path / "out.pdf", progress=progress_log)
    assert page_texts(out) == ["Page 1", "Page 2", "Page 3"]
    progress_log.assert_sane()


def _damaged(sample_pdf, how):
    data = sample_pdf.read_bytes()
    if how == "bad-offset":
        data = re.sub(rb"startxref\s+\d+", b"startxref\n999999", data)
    elif how == "truncated":
        data = data[: data.rfind(b"xref")]          # no xref table, no trailer
    elif how == "garbage-tail":
        data = data + b"\x00garbage" * 500
    path = sample_pdf.with_name(f"{how}.pdf")
    path.write_bytes(data)
    return path


@pytest.mark.parametrize("how", ["bad-offset", "truncated", "garbage-tail"])
def test_repair_fixes_a_damaged_file(sample_pdf, tmp_path, how):
    src = _damaged(sample_pdf, how)
    with pymupdf.open(src) as doc:
        assert doc.is_repaired or how == "garbage-tail"     # MuPDF had to guess
    out = repair(src, tmp_path / "fixed.pdf")
    with pymupdf.open(out) as doc:
        assert not doc.is_repaired                          # clean now
    with pikepdf.open(out) as pdf:
        assert len(pdf.pages) == 3
    assert page_texts(out) == ["Page 1", "Page 2", "Page 3"]


def test_repair_falls_back_to_mupdf(sample_pdf, tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise pikepdf.PdfError("qpdf gave up")
    monkeypatch.setattr(pikepdf, "open", fail)
    out = repair(_damaged(sample_pdf, "truncated"), tmp_path / "fixed.pdf")
    assert page_texts(out) == ["Page 1", "Page 2", "Page 3"]


def test_repair_gives_up_on_hopeless_files(tmp_path):
    src = tmp_path / "junk.pdf"
    src.write_bytes(b"%PDF-1.7\n" + b"nothing useful here\n" * 50)
    with pytest.raises(InputError, match="too badly damaged"):
        repair(src, tmp_path / "out.pdf")
    assert not (tmp_path / "out.pdf").exists()


def test_repair_asks_for_unlock_first(make_pdf, tmp_path):
    with pytest.raises(PasswordRequired, match="protected with a password"):
        repair(make_pdf("locked.pdf", password="pw"), tmp_path / "out.pdf")


def test_repair_keeps_permission_restrictions(sample_pdf, tmp_path):
    # Opens without a password but forbids printing: Repair must not lift that.
    src = tmp_path / "restricted.pdf"
    with pikepdf.open(sample_pdf) as pdf:
        pdf.save(src, encryption=pikepdf.Encryption(
            owner="owner-secret", user="", allow=pikepdf.Permissions(print_highres=False,
                                                                     print_lowres=False)))
    out = repair(src, tmp_path / "out.pdf")
    with pikepdf.open(out) as pdf:
        assert pdf.is_encrypted
        assert not pdf.allow.print_highres and not pdf.allow.print_lowres
    assert page_texts(out) == ["Page 1", "Page 2", "Page 3"]


def test_repair_cancelled_leaves_no_output(sample_pdf, tmp_path, cancel_after):
    before = sorted(tmp_path.iterdir())
    with pytest.raises(ToolCancelled):
        repair(sample_pdf, tmp_path / "out.pdf", progress=cancel_after(1))
    assert sorted(tmp_path.iterdir()) == before


def test_repair_through_the_runner(sample_pdf, tmp_path):
    result = run_tool(get_tool("repair"), [sample_pdf], tmp_path / "out.pdf")
    assert result.outputs == [tmp_path / "out.pdf"]


def test_repair_from_the_cli(sample_pdf):
    assert cli.main(["repair", str(sample_pdf)]) == 0
    assert sample_pdf.with_name("sample-repair.pdf").exists()


# ---- OCR ------------------------------------------------------------------------------

ocrmypdf = pytest.mark.skipif(
    not (shutil.which("ocrmypdf") and shutil.which("tesseract")),
    reason="ocrmypdf and tesseract are not installed")


def scanned_pdf(folder: Path, lines=("Hello OCR world", "Second line here"),
                name: str = "scan.pdf") -> Path:
    """A page that is only a picture of text (as a scanner makes): no text layer."""
    with pymupdf.open() as source:
        page = source.new_page()
        for i, line in enumerate(lines):
            page.insert_text((72, 120 + 50 * i), line, fontsize=28)
        pix = page.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
    path = folder / name
    with pymupdf.open() as doc:
        page = doc.new_page()                              # A4, like the source page
        page.insert_image(page.rect, pixmap=pix)
        doc.save(path)
    assert page_texts(path) == [""]                       # really no text yet
    return path


@ocrmypdf
def test_ocr_makes_a_scan_searchable(tmp_path, progress_log):
    out = ocr(scanned_pdf(tmp_path), tmp_path / "out.pdf", progress=progress_log)
    progress_log.assert_sane()
    text = " ".join(page_texts(out)[0].split())
    assert "Hello OCR world" in text and "Second line here" in text


@ocrmypdf
def test_ocr_skips_pages_that_have_text(sample_pdf, tmp_path):
    out = ocr(sample_pdf, tmp_path / "out.pdf")
    assert page_texts(out) == ["Page 1", "Page 2", "Page 3"]


@ocrmypdf
def test_ocr_force_and_deskew(tmp_path):
    out = ocr(scanned_pdf(tmp_path), tmp_path / "out.pdf", mode="force", deskew=True)
    assert "Hello OCR world" in " ".join(page_texts(out)[0].split())


@ocrmypdf
def test_ocr_missing_language(tmp_path):
    with pytest.raises(OptionError, match="no 'xyz' language installed") as err:
        ocr(scanned_pdf(tmp_path), tmp_path / "out.pdf", language="eng+xyz")
    assert err.value.option == "language"
    assert err.value.hint == "Install it with: sudo apt install tesseract-ocr-xyz"


@ocrmypdf
def test_ocr_deskew_with_redo_is_refused(tmp_path):
    with pytest.raises(OptionError, match="Straightening can't be combined") as err:
        ocr(scanned_pdf(tmp_path), tmp_path / "out.pdf", mode="redo", deskew=True)
    assert err.value.option == "deskew"


@ocrmypdf
def test_ocr_cancelled_leaves_no_output(tmp_path, cancel_after):
    src = scanned_pdf(tmp_path)
    before = sorted(tmp_path.iterdir())
    with pytest.raises(ToolCancelled):
        ocr(src, tmp_path / "out.pdf", progress=cancel_after(2))
    assert sorted(tmp_path.iterdir()) == before


@ocrmypdf
def test_ocr_from_the_cli(tmp_path):
    src = scanned_pdf(tmp_path)
    assert cli.main(["ocr", str(src), "--language", "eng"]) == 0
    assert "Hello" in page_texts(tmp_path / "scan-ocr.pdf")[0]


def test_ocr_is_registered():
    spec = get_tool("ocr")
    assert (spec.name, spec.category) == ("OCR PDF", "Optimize")
    assert [o.name for o in spec.options] == ["language", "mode", "deskew", "rotate_pages"]
