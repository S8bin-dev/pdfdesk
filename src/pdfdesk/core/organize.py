"""Organize tools: merge, split, rotate, reorder, … (one decorated function each)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import pymupdf

from pdfdesk.core.errors import OptionError
from pdfdesk.core.files import open_pdf, safe_output, safe_output_dir
from pdfdesk.core.options import Number, Text
from pdfdesk.core.pages import PageSpec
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


def _split_groups(ranges: str, every: int, page_count: int) -> list[list[int]]:
    """0-based page indexes for each output file."""
    if not ranges.strip():
        return [list(range(start, min(start + every, page_count)))
                for start in range(0, page_count, every)]
    groups = []
    for part in ranges.split(","):
        if not part.strip():
            continue                                  # "1-3, , 4-" → skip the empty group
        try:
            groups.append(PageSpec.parse(part).resolve(page_count))
        except OptionError as exc:
            raise OptionError(exc.message, option="ranges", hint=exc.hint) from None
    if not groups:
        raise OptionError("Enter at least one range, e.g. 1-3, 4-6, 7-.", option="ranges")
    return groups


@tool(name="Split PDF", category="Organize", inputs="pdf", output="pdf+")
def split(src: Path, output: Path, *,
          every: Annotated[int, Number(min=1, help="Start a new file every N pages")] = 1,
          ranges: Annotated[str, Text(
              placeholder="1-3, 4-6, 7-",
              help="Each comma-separated range becomes its own file; overrides 'every'")] = "",
          progress: ProgressFn | None = None) -> list[Path]:
    """Split a PDF into several files, every N pages or by page ranges."""
    progress = progress or noop_progress
    outputs: list[Path] = []
    with open_pdf(src) as doc:
        groups = _split_groups(ranges, every, doc.page_count)
        n = len(groups)
        width = max(3, len(str(n)))
        with safe_output_dir(output) as tmp:
            for i, pages in enumerate(groups):
                name = f"{Path(src).stem}-{i + 1:0{width}d}.pdf"
                with pymupdf.open() as part:
                    for page in pages:                # keeps the user's order within a group
                        part.insert_pdf(doc, from_page=page, to_page=page)
                    part.save(tmp / name, garbage=3, deflate=True)
                outputs.append(Path(output) / name)
                progress(i + 1, n, f"Saved part {i + 1} of {n}")
    return outputs
