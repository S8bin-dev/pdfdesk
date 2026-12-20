"""Convert to PDF tools: images → PDF, … (one decorated function each)."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Annotated, Literal

import pymupdf

from pdfdesk.core.errors import InputError
from pdfdesk.core.external import run_external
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


# ---- Office documents (LibreOffice, headless) ------------------------------------

OFFICE_TIMEOUT = 600            # seconds; big spreadsheets can be slow


def office_to_pdf(src: Path, output: Path, progress: ProgressFn, what: str) -> Path:
    """Convert with `soffice --headless --convert-to pdf`.

    Each run gets its own throwaway LibreOffice profile, so it neither clashes
    with a LibreOffice window the user has open nor leaves a locked profile behind.
    """
    src = Path(src)
    progress(0, 1, f"Converting the {what} with LibreOffice…")
    with tempfile.TemporaryDirectory(prefix="pdfdesk-lo-") as work, \
            safe_output(output) as tmp:
        work = Path(work)
        profile = (work / "profile").as_uri()
        run_external(["soffice", f"-env:UserInstallation={profile}", "--headless",
                      "--norestore", "--nolockcheck", "--convert-to", "pdf",
                      "--outdir", work / "out", src],
                     timeout=OFFICE_TIMEOUT, progress=progress,
                     message=f"Converting the {what} with LibreOffice…")
        result = work / "out" / f"{src.stem}.pdf"
        if not result.is_file() or result.stat().st_size == 0:
            raise InputError(f"LibreOffice couldn't convert {src.name}.",
                             hint=f"Check that it opens in LibreOffice; it may be damaged "
                                  f"or not really a {what}.")
        shutil.copyfile(result, tmp)
        progress(1, 1, "Converted")
    return output


@tool(name="Word to PDF", category="Convert to PDF", inputs="word", output="pdf")
def word_to_pdf(src: Path, output: Path, *, progress: ProgressFn | None = None) -> Path:
    """Turn a Word or LibreOffice Writer document into a PDF."""
    return office_to_pdf(src, output, progress or noop_progress, "document")


@tool(name="PowerPoint to PDF", category="Convert to PDF", inputs="powerpoint", output="pdf")
def powerpoint_to_pdf(src: Path, output: Path, *, progress: ProgressFn | None = None) -> Path:
    """Turn a PowerPoint or Impress presentation into a PDF, one slide per page."""
    return office_to_pdf(src, output, progress or noop_progress, "presentation")


@tool(name="Excel to PDF", category="Convert to PDF", inputs="excel", output="pdf")
def excel_to_pdf(src: Path, output: Path, *, progress: ProgressFn | None = None) -> Path:
    """Turn an Excel or Calc spreadsheet into a PDF."""
    return office_to_pdf(src, output, progress or noop_progress, "spreadsheet")


# ---- HTML (PyMuPDF's Story: HTML + CSS, no browser, no Qt) -----------------------

HTML_CSS = "body { font-family: sans-serif; font-size: 11pt; line-height: 1.35; }"
MAX_HTML_PAGES = 5000


@tool(name="HTML to PDF", category="Convert to PDF", inputs="html", output="pdf")
def html_to_pdf(src: Path, output: Path, *,
                paper: Literal["A4", "Letter"] = "A4",
                margin: Annotated[float, Number(min=0, max=60,
                                                help="Space around the text, in mm")] = 15.0,
                progress: ProgressFn | None = None) -> Path:
    """Lay out a saved web page or HTML file as a PDF (images next to it are included)."""
    progress = progress or noop_progress
    src = Path(src)
    html = src.read_bytes().decode("utf-8", errors="replace")
    mediabox = pymupdf.Rect(0, 0, *PAPER[paper])
    where = mediabox + (margin * MM, margin * MM, -margin * MM, -margin * MM)
    try:
        story = pymupdf.Story(html=html, user_css=HTML_CSS, archive=str(src.parent))
    except Exception as exc:              # MuPDF's HTML parser is lenient; this is rare
        raise InputError(f"Can't read {src.name} as HTML.") from exc
    with safe_output(output) as tmp:
        writer = pymupdf.DocumentWriter(str(tmp))
        try:
            more, pages = True, 0
            while more:
                device = writer.begin_page(mediabox)
                more, _ = story.place(where)
                story.draw(device)
                writer.end_page()
                pages += 1
                progress(0, 0, f"Laid out {pages} page{'s' if pages > 1 else ''}")
                if pages >= MAX_HTML_PAGES:
                    raise InputError(f"{src.name} would need more than {MAX_HTML_PAGES} pages.")
        finally:
            writer.close()
        progress(1, 1, f"{pages} page{'s' if pages > 1 else ''}")
    return output
