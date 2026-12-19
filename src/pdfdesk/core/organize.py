"""Organize tools: merge, split, rotate, reorder, … (one decorated function each)."""

from __future__ import annotations

from pathlib import Path

import pymupdf

from pdfdesk.core.files import open_pdf, safe_output
from pdfdesk.core.progress import ProgressFn, noop_progress
from pdfdesk.core.registry import tool


@tool(name="Merge PDF", category="Organize", inputs="pdf{2,}", output="pdf")
def merge(srcs: list[Path], output: Path, *, progress: ProgressFn | None = None) -> Path:
    """Combine several PDFs into one, in the order given."""
    progress = progress or noop_progress
    n = len(srcs)
    with pymupdf.open() as merged, safe_output(output) as tmp:
        for i, src in enumerate(srcs):
            with open_pdf(src) as doc:
                merged.insert_pdf(doc)
            progress(i + 1, n, f"Added {src.name} ({i + 1} of {n})")
        # garbage=3 drops duplicate objects (fonts, images shared between inputs)
        merged.save(tmp, garbage=3, deflate=True)
    return output
