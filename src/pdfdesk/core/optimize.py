"""Optimize tools: compress, repair, OCR (one decorated function each)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Annotated, Literal

import pikepdf
import pymupdf

from pdfdesk.core.errors import InputError, PasswordRequired
from pdfdesk.core.external import run_external
from pdfdesk.core.files import open_pdf, safe_output
from pdfdesk.core.options import Option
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
                      f"-sOutputFile={tmp}", str(src)],
                     timeout=GS_TIMEOUT, progress=progress, message="Compressing…")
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
                pdf.save(tmp, object_stream_mode=pikepdf.ObjectStreamMode.generate,
                         fix_metadata_version=True)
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
