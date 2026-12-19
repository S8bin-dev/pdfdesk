"""Convert to PDF tools: images → PDF, … (one decorated function each)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

import pymupdf

from pdfdesk.core.errors import InputError
from pdfdesk.core.files import safe_output
from pdfdesk.core.options import Number, Option
from pdfdesk.core.progress import ProgressFn, noop_progress
from pdfdesk.core.registry import tool

MM = 72 / 25.4                                  # points per millimetre
PAPER = {"A4": pymupdf.paper_size("a4"), "Letter": pymupdf.paper_size("letter")}


def _image_as_pdf(path: Path) -> pymupdf.Document:
    """A one-page PDF holding the image, sized from its resolution."""
    try:
        with pymupdf.open(path) as img:
            if img.page_count < 1:
                raise ValueError("no image")
            return pymupdf.open("pdf", img.convert_to_pdf(0, 1))
    except Exception as exc:
        raise InputError(f"Can't read {path.name}: it isn't a valid image or it is damaged.") from exc


@tool(name="Images to PDF", category="Convert to PDF", inputs="image+", output="pdf")
def images_to_pdf(srcs: list[Path], output: Path, *,
                  page_size: Annotated[Literal["fit", "A4", "Letter"], Option(
                      help="fit = each page is the size of its image")] = "fit",
                  margin: Annotated[float, Number(min=0, max=50, step=1,
                                                  help="White border in mm")] = 0,
                  progress: ProgressFn | None = None) -> Path:
    """Turn images into a PDF, one image per page, in the order given."""
    progress = progress or noop_progress
    pad = margin * MM
    n = len(srcs)
    with pymupdf.open() as out, safe_output(output) as tmp:
        for i, src in enumerate(srcs):
            with _image_as_pdf(Path(src)) as img:
                w, h = img[0].rect.width, img[0].rect.height
                if page_size == "fit":
                    pw, ph = w + 2 * pad, h + 2 * pad
                else:
                    pw, ph = PAPER[page_size]
                    if w > h:                    # landscape image → landscape page
                        pw, ph = ph, pw
                page = out.new_page(width=pw, height=ph)
                box = pymupdf.Rect(pad, pad, pw - pad, ph - pad)
                page.show_pdf_page(box, img, 0, keep_proportion=True)   # centred, not stretched
            progress(i + 1, n, f"Added {Path(src).name} ({i + 1} of {n})")
        out.save(tmp, garbage=3, deflate=True)
    return output
