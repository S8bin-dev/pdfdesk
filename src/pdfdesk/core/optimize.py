"""Optimize tools: compress, repair, OCR (one decorated function each)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Annotated, Literal

import pikepdf
import pymupdf

from pdfdesk.core.errors import InputError, OptionError, PasswordRequired
from pdfdesk.core.external import check_written, gs_output, run_external
from pdfdesk.core.files import open_pdf, safe_output
from pdfdesk.core.options import Option, Text
from pdfdesk.core.progress import ProgressFn, noop_progress
from pdfdesk.core.registry import tool

# Ghostscript presets: images are downsampled to 300, 150 or 72 dpi.
COMPRESS_PRESETS = {"low": "/printer", "recommended": "/ebook", "extreme": "/screen"}
GS_TIMEOUT = 900          # seconds; a few hundred scanned pages fit comfortably


@tool(name="Compress PDF", category="Optimize", inputs="pdf", output="pdf")
def compress(src: Path, output: Path, *,
             level: Annotated[Literal["low", "recommended", "extreme"], Option(
                 help="low = print quality (300 dpi images), recommended = 150 dpi, "
                      "extreme = smallest (72 dpi)")] = "recommended",
             progress: ProgressFn | None = None) -> Path:
    """Make a PDF smaller by recompressing and downsizing its images (Ghostscript)."""
    progress = progress or noop_progress
    with open_pdf(src) as doc:                     # clear errors for bad or locked files
        pages = doc.page_count
    progress(0, 1, f"Compressing {pages} pages…")
    with safe_output(output) as tmp:
        run_external(["gs", "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=pdfwrite",
                      "-dCompatibilityLevel=1.5", f"-dPDFSETTINGS={COMPRESS_PRESETS[level]}",
                      "-dDetectDuplicateImages=true", "-dCompressFonts=true",
                      gs_output(tmp), str(src)],
                     timeout=GS_TIMEOUT, progress=progress, message="Compressing…")
        check_written(tmp, "gs")
        if tmp.stat().st_size >= Path(src).stat().st_size:
            shutil.copyfile(src, tmp)              # already as small as it gets: keep it
        progress(1, 1, "Compressed")
    return output


@tool(name="Repair PDF", category="Optimize", inputs="pdf", output="pdf")
def repair(src: Path, output: Path, *, progress: ProgressFn | None = None) -> Path:
    """Rebuild a damaged PDF's structure so other programs can open it again."""
    progress = progress or noop_progress
    progress(0, 2, "Reading and rebuilding…")
    with safe_output(output) as tmp:
        try:
            # qpdf (inside pikepdf) rebuilds a broken cross-reference table on open.
            with pikepdf.open(src) as pdf:
                progress(1, 2, f"Rebuilt {len(pdf.pages)} pages; saving…")
                # A permissions-only PDF opens without a password: keep its restrictions
                # (encryption=True copies them); removing them is Unlock's job.
                pdf.save(tmp, object_stream_mode=pikepdf.ObjectStreamMode.generate,
                         fix_metadata_version=True, encryption=pdf.is_encrypted)
        except pikepdf.PasswordError:
            raise PasswordRequired(f"{Path(src).name} is protected with a password.") from None
        except pikepdf.PdfError as first:
            _repair_with_mupdf(Path(src), tmp, first, progress)
        progress(2, 2, "Repaired")
    return output


def _repair_with_mupdf(src: Path, tmp: Path, cause: Exception, progress: ProgressFn) -> None:
    """Second chance: MuPDF repairs on open too, with different heuristics."""
    try:
        doc = pymupdf.open(src, filetype="pdf")
    except Exception:
        raise InputError(f"{src.name} is too badly damaged to repair.",
                         hint="Nothing readable was found in it.") from cause
    with doc:
        if doc.page_count == 0:
            raise InputError(f"{src.name} is too badly damaged to repair.",
                             hint="No pages could be recovered.") from cause
        progress(1, 2, f"Rebuilt {doc.page_count} pages; saving…")
        doc.save(tmp, garbage=4, deflate=True, clean=True)


# ---- OCR (OCRmyPDF + Tesseract) ---------------------------------------------------------

OCR_MODES = {"skip-text": "--skip-text", "redo": "--redo-ocr", "force": "--force-ocr"}
OCR_SECONDS_PER_PAGE = 60


def ocr_languages() -> list[str]:
    """Tesseract's installed languages ("eng", "deu", …), without "osd"."""
    result = run_external(["tesseract", "--list-langs"], timeout=30)
    lines = (result.stdout or result.stderr).splitlines()
    return [line.strip() for line in lines[1:] if line.strip() and line.strip() != "osd"]


@tool(name="OCR PDF", category="Optimize", inputs="pdf", output="pdf")
def ocr(src: Path, output: Path, *,
        language: Annotated[str, Text(
            placeholder="eng",
            help="Tesseract language code(s), e.g. eng, deu, eng+fra")] = "eng",
        mode: Annotated[Literal["skip-text", "redo", "force"], Option(
            help="skip-text = leave pages that have text; redo = replace an old OCR "
                 "layer; force = OCR every page as an image")] = "skip-text",
        deskew: Annotated[bool, Option(help="Straighten crooked scans")] = False,
        rotate_pages: Annotated[bool, Option(help="Turn sideways pages upright")] = False,
        progress: ProgressFn | None = None) -> Path:
    """Make scanned pages searchable and copyable by recognising their text."""
    progress = progress or noop_progress
    wanted = [code.strip() for code in language.split("+") if code.strip()]
    if not wanted:
        raise OptionError("Enter a language code, e.g. eng.", option="language")
    installed = ocr_languages()
    missing = [code for code in wanted if code not in installed]
    if missing:
        raise OptionError(
            f"Tesseract has no '{missing[0]}' language installed "
            f"(installed: {', '.join(installed) or 'none'}).", option="language",
            hint=f"Install it with: sudo apt install tesseract-ocr-{missing[0]}")
    if deskew and mode == "redo":
        raise OptionError("Straightening can't be combined with redo; use force instead.",
                          option="deskew")
    with open_pdf(src) as doc:                     # clear errors for bad or locked files
        pages = doc.page_count
    progress(0, 1, f"Recognising text on {pages} pages…")
    command = ["ocrmypdf", "--quiet", OCR_MODES[mode], "-l", "+".join(wanted),
               "--output-type", "pdf"]
    if deskew:
        command.append("--deskew")
    if rotate_pages:
        command.append("--rotate-pages")
    with safe_output(output) as tmp:
        run_external([*command, str(src), str(tmp)],
                     timeout=120 + OCR_SECONDS_PER_PAGE * pages, progress=progress,
                     message="Recognising text…")
        progress(1, 1, "Done")
    return output
