"""Helpers for checking tool output. Import with `from tests.helpers import …`."""

from __future__ import annotations

import shutil
from pathlib import Path

import pymupdf
import pytest

from pdfdesk.core.errors import ToolCancelled


def page_texts(path: Path) -> list[str]:
    """The text of each page, stripped: how tests check page order."""
    with pymupdf.open(path) as doc:
        return [page.get_text().strip() for page in doc]


def page_rotations(path: Path) -> list[int]:
    with pymupdf.open(path) as doc:
        return [page.rotation for page in doc]


def requires_program(name: str) -> pytest.MarkDecorator:
    """Skip a test when an external program (gs, qpdf, …) isn't installed."""
    return pytest.mark.skipif(shutil.which(name) is None, reason=f"{name} is not installed")


class ProgressRecorder:
    """A progress callback that remembers every call."""

    def __init__(self) -> None:
        self.calls: list[tuple[int, int, str]] = []

    def __call__(self, done: int, total: int, message: str = "") -> None:
        self.calls.append((done, total, message))

    def assert_sane(self) -> None:
        """Called at least once, 0 ≤ done ≤ total, done never goes back, ends at total."""
        assert self.calls, "progress was never called"
        determinate = [(d, t) for d, t, _ in self.calls if t > 0]
        for done, total in determinate:
            assert 0 <= done <= total, f"progress {done}/{total} out of range"
        dones = [d for d, _ in determinate]
        assert dones == sorted(dones), f"progress went backwards: {dones}"
        if determinate:
            last_done, last_total = determinate[-1]
            assert last_done == last_total, f"progress ended at {last_done}/{last_total}"


class CancelAfter:
    """A progress callback that raises ToolCancelled on call number `n` (1-based)."""

    def __init__(self, n: int) -> None:
        self.n = n
        self.count = 0

    def __call__(self, done: int, total: int, message: str = "") -> None:
        self.count += 1
        if self.count >= self.n:
            raise ToolCancelled()
