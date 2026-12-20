"""GUI test setup.

Qt draws to an invisible "offscreen" screen by default, so GUI tests run without
a display and don't pop windows up. To watch them run on your real screen:

    QT_QPA_PLATFORM=xcb .venv/bin/pytest tests/gui -v

The variable must be set before pytest-qt creates the QApplication (on the
first test that uses `qtbot`); a conftest is imported before any test runs.
"""

import os
from collections.abc import Callable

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
