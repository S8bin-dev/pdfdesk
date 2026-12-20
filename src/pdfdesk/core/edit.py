"""Edit tools: rotate, … (one decorated function each)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Annotated, Literal

import pymupdf

from pdfdesk.core.errors import OptionError
from pdfdesk.core.files import open_pdf, safe_output
from pdfdesk.core.options import Number, Option, Text
from pdfdesk.core.pages import ALL, PageSpec
from pdfdesk.core.progress import ProgressFn, noop_progress
from pdfdesk.core.registry import tool

MM = 72 / 25.4                  # points per millimetre


def _resolve(pages: PageSpec, page_count: int, option: str = "pages") -> list[int]:
    """0-based indexes, with errors pinned to the option's field."""
    try:
        return pages.resolve(page_count)
    except OptionError as exc:
        raise OptionError(exc.message, option=option, hint=exc.hint) from None


# Coordinates: tools work in the page as the reader sees it (`page.rect`, after
# /Rotate), then map to PDF space with `page.derotation_matrix` and draw with
# the page's rotation, so text lands in the right corner and reads upright.


@tool(name="Rotate PDF", category="Edit", inputs="pdf", output="pdf")
def rotate(src: Path, output: Path, *,
           angle: Annotated[int, Number(min=90, max=270, step=90,
                                        help="Degrees clockwise: 90, 180 or 270")] = 90,
           pages: Annotated[PageSpec, Option(help="Pages to rotate, e.g. 1-3, 5")] = ALL,
           progress: ProgressFn | None = None) -> Path:
    """Rotate pages clockwise by 90, 180 or 270 degrees."""
    progress = progress or noop_progress
    with open_pdf(src) as doc, safe_output(output) as tmp:
        try:
            chosen = pages.resolve(doc.page_count)
        except OptionError as exc:
            raise OptionError(exc.message, option="pages", hint=exc.hint) from None
        n = len(chosen)
        for i, index in enumerate(chosen):
            page = doc[index]
            page.set_rotation((page.rotation + angle) % 360)   # adds to any existing rotation
            progress(i + 1, n, f"Rotated page {index + 1} ({i + 1} of {n})")
        doc.save(tmp, garbage=3, deflate=True)
    return output


# ---- page numbers -----------------------------------------------------------------

Position = Literal["bottom-center", "bottom-right", "bottom-left",
                   "top-center", "top-right", "top-left"]
NUMBER_MARGIN = 10 * MM         # from the page edge to the number


def _number_point(rect: pymupdf.Rect, position: str, width: float,
                  font_size: float) -> pymupdf.Point:
    """Baseline start of the text in visible page coordinates."""
    vertical, horizontal = position.split("-")
    x = {"left": NUMBER_MARGIN, "center": (rect.width - width) / 2,
         "right": rect.width - NUMBER_MARGIN - width}[horizontal]
    y = NUMBER_MARGIN + font_size if vertical == "top" else rect.height - NUMBER_MARGIN
    return pymupdf.Point(x, y)


@tool(name="Add Page Numbers", category="Edit", inputs="pdf", output="pdf")
def add_page_numbers(
        src: Path, output: Path, *,
        position: Annotated[Position, Option(help="Where on the page")] = "bottom-center",
        text: Annotated[str, Text(
            placeholder="Page {n} of {total}",
            help="{n} = the number, {total} = the last number")] = "{n}",
        first_number: Annotated[int, Number(min=0, max=100_000,
                                            help="The number on the first numbered page")] = 1,
        pages: Annotated[PageSpec, Option(help="Pages that get a number, e.g. 2- to skip "
                                               "a cover")] = ALL,
        font_size: Annotated[int, Number(min=6, max=72, label="Font size")] = 11,
        progress: ProgressFn | None = None) -> Path:
    """Number the pages, in any corner, with your own wording."""
    progress = progress or noop_progress
    if not text.strip():
        raise OptionError("Enter the text to print, e.g. {n}.", option="text")
    with open_pdf(src) as doc, safe_output(output) as tmp:
        chosen = sorted(_resolve(pages, doc.page_count))
        total = first_number + len(chosen) - 1
        for i, index in enumerate(chosen):
            page = doc[index]
            label = text.replace("{n}", str(first_number + i)).replace("{total}", str(total))
            width = pymupdf.get_text_length(label, fontname="helv", fontsize=font_size)
            point = _number_point(page.rect, position, width, font_size)
            page.insert_text(point * page.derotation_matrix, label, fontname="helv",
                             fontsize=font_size, rotate=page.rotation, color=(0, 0, 0))
            progress(i + 1, len(chosen), f"Numbered page {index + 1}")
        doc.save(tmp, garbage=3, deflate=True)
    return output


# ---- watermark ------------------------------------------------------------------

WATERMARK_COLORS = {"gray": (0.5, 0.5, 0.5), "red": (0.8, 0.1, 0.1),
                    "blue": (0.1, 0.3, 0.8), "black": (0, 0, 0)}


def _room_along(rect: pymupdf.Rect, angle: float) -> float:
    """The longest centred line at `angle` that stays inside 90% of `rect`."""
    cos, sin = abs(math.cos(math.radians(angle))), abs(math.sin(math.radians(angle)))
    limits = [0.9 * rect.width / cos if cos > 1e-6 else math.inf,
              0.9 * rect.height / sin if sin > 1e-6 else math.inf]
    return min(limits)


@tool(name="Add Watermark", category="Edit", inputs="pdf", output="pdf")
def watermark(src: Path, output: Path, *,
              text: Annotated[str, Text(help="The words to stamp across each page")
                              ] = "CONFIDENTIAL",
              font_size: Annotated[int, Number(min=8, max=300, label="Font size",
                                               help="Shrunk if it wouldn't fit")] = 64,
              angle: Annotated[int, Number(min=0, max=359,
                                           help="Degrees, counter-clockwise")] = 45,
              opacity: Annotated[float, Number(min=0.05, max=1.0, step=0.05,
                                               help="0.05 = faint, 1 = solid")] = 0.25,
              color: Literal["gray", "red", "blue", "black"] = "gray",
              pages: Annotated[PageSpec, Option(help="Pages to stamp, e.g. 1-3")] = ALL,
              progress: ProgressFn | None = None) -> Path:
    """Stamp see-through text, such as DRAFT or CONFIDENTIAL, across the pages."""
    progress = progress or noop_progress
    if not text.strip():
        raise OptionError("Enter the watermark text.", option="text")
    font = pymupdf.Font("helv")
    with open_pdf(src) as doc, safe_output(output) as tmp:
        chosen = sorted(_resolve(pages, doc.page_count))
        for i, index in enumerate(chosen):
            page = doc[index]
            rect = page.rect
            size = min(font_size, font_size * _room_along(rect, angle)
                       / font.text_length(text, font_size))
            width = font.text_length(text, size)
            centre = pymupdf.Point(rect.width / 2, rect.height / 2) * page.derotation_matrix
            writer = pymupdf.TextWriter(page.rect, opacity=opacity,
                                        color=WATERMARK_COLORS[color])
            writer.append(centre + (-width / 2, size * 0.35), text, font=font, fontsize=size)
            writer.write_text(page, morph=(centre, pymupdf.Matrix(angle + page.rotation)))
            progress(i + 1, len(chosen), f"Stamped page {index + 1}")
        doc.save(tmp, garbage=3, deflate=True)
    return output


# ---- crop ---------------------------------------------------------------------------

AUTO_CROP_DPI = 50
WHITE_ENOUGH = 245              # 0–255 grey level that counts as blank paper


def _content_box(page: pymupdf.Page) -> pymupdf.Rect | None:
    """The visible area that isn't blank, from a low-resolution greyscale render."""
    scale = AUTO_CROP_DPI / 72
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY,
                          alpha=False)
    to_white = bytes(255 if v >= WHITE_ENOUGH else v for v in range(256))
    rows = [pix.samples[y * pix.stride: y * pix.stride + pix.width].translate(to_white)
            for y in range(pix.height)]
    inked = [y for y, row in enumerate(rows) if row.count(255) != len(row)]
    if not inked:
        return None
    left = min(len(rows[y]) - len(rows[y].lstrip(b"\xff")) for y in inked)
    right = max(len(rows[y].rstrip(b"\xff")) for y in inked)
    return pymupdf.Rect(left, inked[0], right, inked[-1] + 1) / scale


@tool(name="Crop PDF", category="Edit", inputs="pdf", output="pdf")
def crop(src: Path, output: Path, *,
         top: Annotated[float, Number(min=0, max=1000, help="Millimetres to cut")] = 0.0,
         bottom: Annotated[float, Number(min=0, max=1000, help="Millimetres to cut")] = 0.0,
         left: Annotated[float, Number(min=0, max=1000, help="Millimetres to cut")] = 0.0,
         right: Annotated[float, Number(min=0, max=1000, help="Millimetres to cut")] = 0.0,
         auto: Annotated[bool, Option(
             label="Trim blank margins",
             help="Cut away empty space around the content; the four values are then "
                  "space to keep around it")] = False,
         pages: Annotated[PageSpec, Option(help="Pages to crop, e.g. 1-3")] = ALL,
         progress: ProgressFn | None = None) -> Path:
    """Cut away page margins, by measure or by trimming blank space automatically."""
    progress = progress or noop_progress
    with open_pdf(src) as doc, safe_output(output) as tmp:
        chosen = sorted(_resolve(pages, doc.page_count))
        for i, index in enumerate(chosen):
            page = doc[index]
            visible = page.rect
            if auto:
                content = _content_box(page)
                if content is None:                      # a blank page: leave it alone
                    progress(i + 1, len(chosen), f"Page {index + 1} is blank")
                    continue
                box = pymupdf.Rect(content.x0 - left * MM, content.y0 - top * MM,
                                   content.x1 + right * MM, content.y1 + bottom * MM)
                box &= visible                           # padding can't grow the page
            else:
                box = pymupdf.Rect(left * MM, top * MM, visible.width - right * MM,
                                   visible.height - bottom * MM)
            if box.width < 1 or box.height < 1:
                raise OptionError(f"That cuts away all of page {index + 1} "
                                  f"({visible.width / MM:.0f} × {visible.height / MM:.0f} mm).",
                                  hint="Use smaller margins.")
            # Visible coordinates → unrotated, relative to the current crop box.
            unrotated = (box * page.derotation_matrix).normalize()
            dx, dy = page.cropbox.x0, page.cropbox.y0
            absolute = pymupdf.Rect(unrotated.x0 + dx, unrotated.y0 + dy,
                                    unrotated.x1 + dx, unrotated.y1 + dy)
            # Rounding can overshoot a hair. Clamp to the current crop box: it is in the
            # same top-left coordinates (page.mediabox is not, when it doesn't start at 0,0).
            page.set_cropbox(absolute & page.cropbox)
            progress(i + 1, len(chosen), f"Cropped page {index + 1}")
        doc.save(tmp, garbage=3, deflate=True)
    return output
