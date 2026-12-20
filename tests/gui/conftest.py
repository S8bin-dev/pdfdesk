"""GUI test setup.

Qt draws to an invisible "offscreen" screen by default, so GUI tests run without
a display and don't pop windows up. To watch them run on your real screen:

    QT_QPA_PLATFORM=xcb .venv/bin/pytest tests/gui -v

The variable must be set before pytest-qt creates the QApplication (on the
first test that uses `qtbot`); a conftest is imported before any test runs.
"""

import dataclasses
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from pdfdesk.core.registry import FileSpec, ToolSpec  # noqa: E402


def _fake_tool(tool_id: str, name: str, category: str, description: str = "Does things.",
               inputs: str = "pdf", output: str = "pdf") -> ToolSpec:
    """A ToolSpec that isn't registered: GUI tests stay stable as real tools are added."""
    return ToolSpec(id=tool_id, name=name, category=category, description=description,
                    inputs=FileSpec.parse(inputs), output=FileSpec.parse(output),
                    options=(), func=lambda src, output, *, progress=None: output)


@pytest.fixture
def make_tool() -> Callable[..., ToolSpec]:
    """make_tool("merge", "Merge PDF", "Organize", "Combine PDFs.", inputs="pdf{2,}", output="pdf")"""
    return _fake_tool


class Desktop:
    """Records what would have been opened on the real desktop."""

    def __init__(self) -> None:
        self.opened = []               # paths given to QDesktopServices.openUrl
        self.shown = []                # file URIs given to the file manager's ShowItems
        self.show_items_works = True   # False: ShowItems "fails", so the fallback runs

    def open_url(self, url):
        self.opened.append(Path(url.toLocalFile()))
        return True

    def show_items(self, uri, fallback):
        self.shown.append(uri)
        if not self.show_items_works:
            fallback()


@pytest.fixture(autouse=True)
def desktop_calls(monkeypatch):
    """For every GUI test: never launch apps or file managers on the real desktop."""
    from PySide6.QtGui import QDesktopServices

    from pdfdesk.gui import desktop

    recorder = Desktop()
    monkeypatch.setattr(QDesktopServices, "openUrl", staticmethod(recorder.open_url))
    monkeypatch.setattr(desktop, "_show_items", recorder.show_items)
    return recorder


class Dialogs:
    """Records the `messages` dialogs instead of opening them; answers as set."""

    def __init__(self) -> None:
        self.errors = []
        self.confirms = []             # paths asked about in "Replace?"
        self.stops = []                # tool names asked about in "Stop?"
        self.replace = True            # answer to "Replace?"
        self.stop = True               # answer to "Stop?"

    def show_error(self, parent, exc):
        self.errors.append(exc)

    def confirm_overwrite(self, parent, path, is_dir):
        self.confirms.append(path)
        return self.replace

    def confirm_stop(self, parent, tool_name):
        self.stops.append(tool_name)
        return self.stop


@pytest.fixture
def dialogs(monkeypatch):
    from pdfdesk.gui import messages

    recorder = Dialogs()
    for name in ("show_error", "confirm_overwrite", "confirm_stop"):
        monkeypatch.setattr(messages, name, getattr(recorder, name))
    return recorder


class SlowTool:
    """A fake tool that keeps reporting "Half way" (1 of 2) every 10 ms until
    `release` is set, then finishes. Like a real tool it reports progress
    regularly, so Cancel stops it at any time. `spec` is unregistered; id
    "slow", name "Slow"."""

    def __init__(self) -> None:
        self.release = threading.Event()
        self.spec = dataclasses.replace(_fake_tool("slow", "Slow", "Edit"), func=self._run)

    def _run(self, src, output, *, progress):
        deadline = time.monotonic() + 10
        while not self.release.wait(0.01):
            progress(1, 2, "Half way")      # raises ToolCancelled once cancelled
            assert time.monotonic() < deadline, "slow tool was never released"
        progress(2, 2, "Done")
        output.write_bytes(b"%PDF-1.7\n")
        return output


@pytest.fixture
def slow_tool():
    tool = SlowTool()
    yield tool
    tool.release.set()                      # never leave a worker thread hanging


@pytest.fixture
def fake_tools() -> list[ToolSpec]:
    """Five tools in four categories, in registry order (category, then name)."""
    return [
        _fake_tool("merge", "Merge PDF", "Organize", "Combine several PDFs into one.",
                   inputs="pdf{2,}"),
        _fake_tool("split", "Split PDF", "Organize", "Split a PDF into several files."),
        _fake_tool("pdf-to-images", "PDF to Images", "Convert from PDF",
                   "Save each page as an image."),
        _fake_tool("rotate", "Rotate PDF", "Edit", "Rotate pages clockwise."),
        _fake_tool("protect", "Protect PDF", "Security", "Add a password to a PDF."),
    ]
