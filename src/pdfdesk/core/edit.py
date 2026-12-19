"""Edit tools: rotate, … (one decorated function each)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from pdfdesk.core.errors import OptionError
from pdfdesk.core.files import open_pdf, safe_output
from pdfdesk.core.options import Number, Option
from pdfdesk.core.pages import ALL, PageSpec
from pdfdesk.core.progress import ProgressFn, noop_progress
from pdfdesk.core.registry import tool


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
