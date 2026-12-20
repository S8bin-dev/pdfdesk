"""Convert from PDF tools: PDF → images, … (one decorated function each)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from pdfdesk.core.errors import OptionError
from pdfdesk.core.files import open_pdf, safe_output_dir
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
