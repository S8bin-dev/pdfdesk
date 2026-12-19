"""Shared fixtures. No binary samples are committed: everything is made here with PyMuPDF."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pymupdf
import pytest

from pdfdesk.core import registry
from tests.helpers import CancelAfter, ProgressRecorder

# Register the real tools now, before any test swaps in an empty registry with
# `clean_registry`: a module is imported only once, so if its first import
# happened inside such a test its tools would never reach the real registry.
registry.load_tools()


@pytest.fixture
def make_pdf(tmp_path: Path) -> Callable[..., Path]:
    """make_pdf("a.pdf", pages=3, text="Page {n}", size=(595, 842), password=None) -> Path"""

    def _make(name: str = "sample.pdf", pages: int = 3, *, text: str = "Page {n}",
              size: tuple[float, float] = (595, 842), password: str | None = None) -> Path:
        path = tmp_path / name
        with pymupdf.open() as doc:
            for n in range(1, pages + 1):
                page = doc.new_page(width=size[0], height=size[1])
                page.insert_text((72, 72), text.format(n=n), fontsize=24)
            if password is None:
                doc.save(path)
            else:
                doc.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256,
                         user_pw=password, owner_pw=password)
        return path

    return _make


@pytest.fixture
def sample_pdf(make_pdf: Callable[..., Path]) -> Path:
    """3 pages reading "Page 1", "Page 2", "Page 3"."""
    return make_pdf()


@pytest.fixture
def make_image(tmp_path: Path) -> Callable[..., Path]:
    """make_image("image.png", size=(120, 80), color=(255, 0, 0)) -> Path; format from suffix."""

    def _make(name: str = "image.png", size: tuple[int, int] = (120, 80),
              color: tuple[int, int, int] = (255, 0, 0)) -> Path:
        path = tmp_path / name
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, *size), False)
        pix.set_rect(pix.irect, color)
        pix.save(path)
        return path

    return _make


@pytest.fixture
def progress_log() -> ProgressRecorder:
    return ProgressRecorder()


@pytest.fixture
def cancel_after() -> Callable[[int], CancelAfter]:
    """cancel_after(2) → a progress callback that raises ToolCancelled on its 2nd call."""
    return CancelAfter


@pytest.fixture
def clean_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty registry for the test; the real one is restored afterwards."""
    monkeypatch.setattr(registry, "_REGISTRY", {})
