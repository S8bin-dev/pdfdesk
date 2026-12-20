"""Convert from PDF tools: PDF → images, … (one decorated function each)."""

from __future__ import annotations

import io
import logging
import re
import tempfile
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal

from pdfdesk.core.errors import InputError, OptionError, ToolCancelled
from pdfdesk.core.external import check_written, gs_output, run_external
from pdfdesk.core.files import open_pdf, safe_output, safe_output_dir
from pdfdesk.core.options import Number, Option
from pdfdesk.core.pages import ALL, PageSpec
from pdfdesk.core.progress import ProgressFn, noop_progress
from pdfdesk.core.registry import tool


@tool(name="PDF to Images", category="Convert from PDF", inputs="pdf", output="image+")
def pdf_to_images(src: Path, output: Path, *,
                  format: Annotated[Literal["png", "jpg"], Option(
                      help="png = sharp, bigger files; jpg = smaller, for photos")] = "png",
                  dpi: Annotated[int, Number(min=72, max=600, label="DPI",
                                             help="Resolution: 150 for screens, 300 for print")] = 150,
                  pages: Annotated[PageSpec, Option(help="Pages to convert, e.g. 1-3, 5")] = ALL,
                  progress: ProgressFn | None = None) -> list[Path]:
    """Save each page as a PNG or JPG image."""
    progress = progress or noop_progress
    outputs: list[Path] = []
    with open_pdf(src) as doc:
        try:
            chosen = pages.resolve(doc.page_count)
        except OptionError as exc:
            raise OptionError(exc.message, option="pages", hint=exc.hint) from None
        width = max(3, len(str(doc.page_count)))
        n = len(chosen)
        with safe_output_dir(output) as tmp:
            for i, index in enumerate(chosen):
                name = f"{Path(src).stem}-{index + 1:0{width}d}.{format}"   # named by page number
                pix = doc[index].get_pixmap(dpi=dpi, alpha=False)
                pix.save(tmp / name)                                   # format from the suffix
                outputs.append(Path(output) / name)
                progress(i + 1, n, f"Page {index + 1} ({i + 1} of {n})")
    return outputs


def _resolve(pages: PageSpec, page_count: int) -> list[int]:
    try:
        return pages.resolve(page_count)
    except OptionError as exc:
        raise OptionError(exc.message, option="pages", hint=exc.hint) from None


# ---- PDF → Markdown (pymupdf4llm) ------------------------------------------------------

@tool(name="PDF to Markdown", category="Convert from PDF", inputs="pdf", output="markdown")
def pdf_to_markdown(src: Path, output: Path, *,
                    pages: Annotated[PageSpec, Option(help="Pages to convert, e.g. 1-3")] = ALL,
                    progress: ProgressFn | None = None) -> Path:
    """Turn a PDF's text, headings, lists and tables into Markdown (images are left out)."""
    import pymupdf4llm                     # slow to import; only this tool needs it

    progress = progress or noop_progress
    with open_pdf(src) as doc:
        chosen = sorted(_resolve(pages, doc.page_count))
        parts = []
        for i, index in enumerate(chosen):
            # One page at a time, so progress and Cancel work. No OCR: only the
            # text the PDF already has (scans need the OCR tool first).
            parts.append(pymupdf4llm.to_markdown(doc, pages=[index], use_ocr=False,
                                                 show_progress=False))
            progress(i + 1, len(chosen), f"Page {index + 1} ({i + 1} of {len(chosen)})")
    text = "\n\n".join(part.strip() for part in parts if part.strip()) + "\n"
    with safe_output(output) as tmp:
        tmp.write_text(text, encoding="utf-8")
    return output


# ---- PDF → PDF/A (Ghostscript) ------------------------------------------------------------

ICC_CANDIDATES = (
    "/usr/share/color/icc/ghostscript/srgb.icc",
    "/usr/share/color/icc/sRGB.icc",
    "/usr/share/color/icc/colord/sRGB.icc",
)

PDFA_DEF = """%!
% PDF/A definitions for Ghostscript: an sRGB output intent (PDF/A needs one).
/ICCProfile ({icc}) def
[/_objdef {{icc_PDFA}} /type /stream /OBJ pdfmark
[{{icc_PDFA}} <</N 3>> /PUT pdfmark
[{{icc_PDFA}} ICCProfile (r) file /PUT pdfmark
[/_objdef {{OutputIntent_PDFA}} /type /dict /OBJ pdfmark
[{{OutputIntent_PDFA}} <<
  /Type /OutputIntent
  /S /GTS_PDFA1
  /DestOutputProfile {{icc_PDFA}}
  /OutputConditionIdentifier (sRGB)
>> /PUT pdfmark
[{{Catalog}} <</OutputIntents [ {{OutputIntent_PDFA}} ]>> /PUT pdfmark
"""


def _srgb_profile(work: Path) -> Path:
    """An sRGB ICC profile: the system's, or one made by Pillow."""
    for candidate in ICC_CANDIDATES:
        if Path(candidate).is_file():
            return Path(candidate)
    from PIL import ImageCms
    path = work / "srgb.icc"
    path.write_bytes(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    return path


@tool(name="PDF to PDF/A", category="Convert from PDF", inputs="pdf", output="pdf",
      id="pdf-to-pdfa")
def pdf_to_pdfa(src: Path, output: Path, *,
                standard: Annotated[Literal["1b", "2b", "3b"], Option(
                    label="PDF/A version",
                    help="2b suits most archives; 1b for very old requirements")] = "2b",
                progress: ProgressFn | None = None) -> Path:
    """Make an archival PDF/A copy: fonts embedded, colours defined (Ghostscript)."""
    progress = progress or noop_progress
    with open_pdf(src) as doc:
        pages = doc.page_count
    progress(0, 1, f"Converting {pages} pages to PDF/A-{standard}…")
    with tempfile.TemporaryDirectory(prefix="pdfdesk-pdfa-") as work, \
            safe_output(output) as tmp:
        icc = _srgb_profile(Path(work))
        definitions = Path(work) / "PDFA_def.ps"
        definitions.write_text(PDFA_DEF.format(icc=str(icc).replace("(", r"\(")
                                               .replace(")", r"\)")))
        run_external(["gs", "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER",
                      f"--permit-file-read={icc}", f"-dPDFA={standard[0]}",
                      "-dPDFACompatibilityPolicy=1", "-sColorConversionStrategy=RGB",
                      "-sDEVICE=pdfwrite", gs_output(tmp), str(definitions), str(src)],
                     timeout=900, progress=progress, message="Converting to PDF/A…")
        check_written(tmp, "gs")
        progress(1, 1, "Converted")
    return output


# ---- PDF → Excel (PyMuPDF's table finder + openpyxl) ---------------------------------

# A plain number, optionally with proper thousands groups: 12, -7, 0.99, 1,234.50.
# "3,5" (a decimal comma) or "10,20" stay text: guessing would corrupt them.
_NUMBER = re.compile(r"-?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?")


def _cell_value(text: str | None) -> str | int | float | None:
    """Table cell text → a number when it plainly is one ("1,234.50" → 1234.5).
    Leading zeros ("007") stay text: they matter in codes and IDs."""
    if text is None:
        return None
    text = text.strip()
    if _NUMBER.fullmatch(text):
        plain = text.replace(",", "")
        digits = plain.lstrip("-").split(".")[0]
        if not (len(digits) > 1 and digits.startswith("0")):
            return float(plain) if "." in plain else int(plain)
    return text or None


@tool(name="PDF to Excel", category="Convert from PDF", inputs="pdf", output="xlsx")
def pdf_to_excel(src: Path, output: Path, *,
                 pages: Annotated[PageSpec, Option(help="Pages to search for tables")] = ALL,
                 progress: ProgressFn | None = None) -> Path:
    """Copy the tables in a PDF into an Excel workbook, one sheet per table."""
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter

    progress = progress or noop_progress
    book = Workbook()
    book.remove(book.active)
    with open_pdf(src) as doc:
        chosen = sorted(_resolve(pages, doc.page_count))
        for i, index in enumerate(chosen):
            for t, table in enumerate(doc[index].find_tables().tables, start=1):
                sheet = book.create_sheet(f"Page {index + 1} table {t}")
                widths: dict[int, int] = {}
                for row in table.extract():
                    values = [_cell_value(cell) for cell in row]
                    sheet.append(values)
                    for cell in sheet[sheet.max_row]:
                        # openpyxl makes any "=…" string a formula: text from a PDF
                        # must stay text (and never run as a formula in Excel).
                        if isinstance(cell.value, str) and cell.value.startswith("="):
                            cell.data_type = "s"
                    for c, value in enumerate(values, start=1):
                        widths[c] = max(widths.get(c, 0), len(str(value or "")))
                for c, width in widths.items():
                    sheet.column_dimensions[get_column_letter(c)].width = min(60, width + 2)
            progress(i + 1, len(chosen), f"Page {index + 1} ({i + 1} of {len(chosen)})")
    if not book.sheetnames:
        raise InputError("No tables were found in the chosen pages.",
                         hint="Tables need ruled lines or clear columns; for a scan, "
                              "run OCR PDF first.")
    with safe_output(output) as tmp:
        book.save(tmp)
    return output


# ---- PDF → PowerPoint (python-pptx) ------------------------------------------------------

EMU_PER_POINT = 12700
SLIDE_MIN, SLIDE_MAX = 914_400, 51_206_400        # PowerPoint allows 1 to 56 inches


def slide_size(width: float, height: float) -> tuple[int, int]:
    """(width, height) in EMU, scaled (shape kept) into PowerPoint's limits; a shape
    too extreme for both limits is clamped, so PowerPoint can still open the file."""
    scale = 1.0
    if max(width, height) > SLIDE_MAX:
        scale = SLIDE_MAX / max(width, height)
    elif min(width, height) < SLIDE_MIN:
        scale = SLIDE_MIN / min(width, height)
    return tuple(round(min(SLIDE_MAX, max(SLIDE_MIN, v * scale))) for v in (width, height))


@tool(name="PDF to PowerPoint", category="Convert from PDF", inputs="pdf", output="pptx")
def pdf_to_powerpoint(src: Path, output: Path, *,
                      dpi: Annotated[int, Number(min=72, max=300, label="DPI",
                                                 help="Picture sharpness of each slide")] = 150,
                      pages: Annotated[PageSpec, Option(help="Pages to convert, e.g. 1-3")
                                       ] = ALL,
                      progress: ProgressFn | None = None) -> Path:
    """Make a slide deck with one page per slide (as a picture; the text goes in the notes)."""
    from pptx import Presentation
    from pptx.util import Emu

    progress = progress or noop_progress
    deck = Presentation()
    with open_pdf(src) as doc:
        chosen = _resolve(pages, doc.page_count)
        first = doc[chosen[0]].rect
        width, height = slide_size(first.width * EMU_PER_POINT, first.height * EMU_PER_POINT)
        deck.slide_width, deck.slide_height = Emu(width), Emu(height)
        blank = deck.slide_layouts[6]
        for i, index in enumerate(chosen):
            page = doc[index]
            slide = deck.slides.add_slide(blank)
            picture = io.BytesIO(page.get_pixmap(dpi=dpi, alpha=False).tobytes("png"))
            # Fit the page into the slide, centred (pages of other sizes keep their shape).
            scale = min(deck.slide_width / (page.rect.width * EMU_PER_POINT),
                        deck.slide_height / (page.rect.height * EMU_PER_POINT))
            width = round(page.rect.width * EMU_PER_POINT * scale)
            height = round(page.rect.height * EMU_PER_POINT * scale)
            slide.shapes.add_picture(picture, (deck.slide_width - width) // 2,
                                     (deck.slide_height - height) // 2, width, height)
            text = page.get_text().strip()
            if text:
                slide.notes_slide.notes_text_frame.text = text
            progress(i + 1, len(chosen), f"Slide {i + 1} of {len(chosen)}")
    with safe_output(output) as tmp:
        deck.save(tmp)
    return output


# ---- PDF → Word (pdf2docx) -------------------------------------------------------------

class _StopConversion(BaseException):
    """Raised inside pdf2docx's logging to stop it; a BaseException so pdf2docx's
    per-page `except Exception` doesn't swallow it."""


class _Pdf2DocxProgress(logging.Handler):
    """pdf2docx reports "(i/n) Page p" twice per page (parse, then build): turn
    that into progress calls, and the progress callback's Cancel into a stop."""

    def __init__(self, progress: ProgressFn) -> None:
        super().__init__(logging.INFO)
        self.progress = progress
        self.phase = 0
        self.cancelled: ToolCancelled | None = None

    def emit(self, record: logging.LogRecord) -> None:
        message = record.getMessage()
        if "Parsing pages" in message:
            self.phase = 0
        elif "Creating pages" in message:
            self.phase = 1
        match = re.match(r"\((\d+)/(\d+)\) Page (\d+)", message)
        if not match:
            return
        done, total = int(match[1]), int(match[2])
        try:
            self.progress(self.phase * total + done - 1, 2 * total,
                          f"{'Reading' if self.phase == 0 else 'Writing'} page {match[3]}")
        except ToolCancelled as exc:
            self.cancelled = exc
            raise _StopConversion from None


@contextmanager
def _pdf2docx_logging(handler: logging.Handler) -> Iterator[None]:
    """pdf2docx logs through the root logger: route it to `handler` only, for now."""
    root = logging.getLogger()
    saved = root.level, root.handlers[:]
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    try:
        yield
    finally:
        root.handlers = saved[1]
        root.setLevel(saved[0])


@tool(name="PDF to Word", category="Convert from PDF", inputs="pdf", output="docx")
def pdf_to_word(src: Path, output: Path, *,
                pages: Annotated[PageSpec, Option(help="Pages to convert, e.g. 1-3")] = ALL,
                progress: ProgressFn | None = None) -> Path:
    """Turn a PDF into an editable Word document (text, tables and pictures)."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FutureWarning)     # pdf2docx still imports `fitz`
        from pdf2docx import Converter

    progress = progress or noop_progress
    with open_pdf(src) as doc:                             # clear errors for bad or locked files
        chosen = sorted(_resolve(pages, doc.page_count))
    handler = _Pdf2DocxProgress(progress)
    with safe_output(output) as tmp:
        converter = Converter(str(src))
        try:
            with _pdf2docx_logging(handler):
                converter.convert(str(tmp), pages=chosen)
        except _StopConversion:
            raise handler.cancelled from None
        except Exception as exc:          # pdf2docx's own failures on unusual PDFs
            raise InputError(f"PDF to Word couldn't convert {Path(src).name}: {exc}",
                             hint="Try fewer pages, or PDF to Markdown for the text.") from exc
        finally:
            converter.close()
        steps = 2 * len(chosen)                       # read + write, per page
        progress(steps, steps, "Converted")
    return output
