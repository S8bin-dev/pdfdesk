"""Optimize tools: compress, repair, OCR (one decorated function each)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Annotated, Literal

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
