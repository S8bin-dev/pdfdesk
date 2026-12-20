"""GUI test setup.

Qt draws to an invisible "offscreen" screen by default, so GUI tests run without
a display and don't pop windows up. To watch them run on your real screen:

    QT_QPA_PLATFORM=xcb .venv/bin/pytest tests/gui -v

The variable must be set before pytest-qt creates the QApplication (on the
first test that uses `qtbot`); a conftest is imported before any test runs.
"""

import dataclasses
import functools
import os
from collections.abc import Callable
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from pdfdesk.core.registry import FileSpec, ToolSpec  # noqa: E402
from tests.gui.fake_tools import FileEvent, returns_output, waits_for  # noqa: E402


def _fake_tool(tool_id: str, name: str, category: str, description: str = "Does things.",
               inputs: str = "pdf", output: str = "pdf") -> ToolSpec:
    """A ToolSpec that isn't registered: GUI tests stay stable as real tools are added.
    Its function must be importable (it runs in a worker process): see fake_tools.py."""
    return ToolSpec(id=tool_id, name=name, category=category, description=description,
                    inputs=FileSpec.parse(inputs), output=FileSpec.parse(output),
                    options=(), func=returns_output)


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


@pytest.fixture(autouse=True)
def settings_dir(tmp_path_factory):
    """For every GUI test: QSettings live in a fresh folder, never in ~/.config,
    so tests start from defaults and never change the user's saved theme."""
    from PySide6.QtCore import QSettings

    folder = tmp_path_factory.mktemp("settings")
    for fmt in (QSettings.Format.NativeFormat, QSettings.Format.IniFormat):
        QSettings.setPath(fmt, QSettings.Scope.UserScope, str(folder))
    return folder


@pytest.fixture(autouse=True)
def color_schemes(monkeypatch):
    """For every GUI test: record the colour schemes asked for instead of asking
    Qt, so a run on the real display (QT_QPA_PLATFORM=xcb) never flips the
    desktop's theme. (Offscreen ignores the request anyway.)"""
    from pdfdesk.gui import theme

    asked = []
    monkeypatch.setattr(theme, "_set_color_scheme", asked.append)
    return asked


# Fusion's palettes on X11 (measured with QT_QPA_PLATFORM=xcb, Qt 6.12).
LIGHT_COLORS = {"Window": "#efefef", "Base": "#ffffff", "AlternateBase": "#f7f7f7",
                "Button": "#efefef", "WindowText": "#000000", "Text": "#000000",
                "ButtonText": "#000000"}
DARK_COLORS = {"Window": "#323232", "Base": "#323232", "AlternateBase": "#2f2f2f",
               "Button": "#3c3c3c", "WindowText": "#cccccc", "Text": "#cccccc",
               "ButtonText": "#cccccc"}


def _palette_fixture(qapp, colors):
    """A palette like Fusion's light or dark one, for the test to set with
    `qapp.setPalette(...)`; the original is restored afterwards. Offscreen can't
    switch schemes, and the real display starts in the desktop's scheme, so tests
    that care set the palette themselves."""
    from PySide6.QtGui import QColor, QPalette

    original = QPalette(qapp.palette())
    palette = QPalette(original)
    for role, value in colors.items():
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(value))
    yield palette
    qapp.setPalette(original)


@pytest.fixture
def light_palette(qapp):
    yield from _palette_fixture(qapp, LIGHT_COLORS)


@pytest.fixture
def dark_palette(qapp):
    yield from _palette_fixture(qapp, DARK_COLORS)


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
    """A fake tool (`fake_tools.waits_for`) that keeps reporting "Half way"
    (1 of 2) until `release.set()`, then finishes. Like a real tool it reports
    progress regularly, so Cancel stops it at any time. `spec` is unregistered;
    id "slow", name "Slow". The release file lives outside the test's tmp_path."""

    def __init__(self, folder: Path) -> None:
        self.release = FileEvent(folder / "release")
        self.spec = dataclasses.replace(_fake_tool("slow", "Slow", "Edit"),
                                        func=functools.partial(waits_for, self.release.path))


@pytest.fixture
def slow_tool(tmp_path_factory):
    tool = SlowTool(tmp_path_factory.mktemp("slow-tool"))
    yield tool
    tool.release.set()                      # never leave a worker process hanging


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
