"""style.py: Fusion with a palette-coloured ✕ for the line edits' clear button."""

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtCore import QSize  # noqa: E402
from PySide6.QtGui import QPalette  # noqa: E402
from PySide6.QtWidgets import QStyle  # noqa: E402

from pdfdesk.gui.style import PdfDeskStyle  # noqa: E402

CLEAR = QStyle.StandardPixmap.SP_LineEditClearButton


def _ink(icon) -> set[str]:
    """The colours (alpha ignored) of the strongest pixels in a 32 px rendering
    of `icon`. Placeholder text is semi-transparent, so nothing is fully opaque."""
    image = icon.pixmap(QSize(32, 32)).toImage()
    pixels = [image.pixelColor(x, y) for x in range(image.width()) for y in range(image.height())]
    strongest = max(c.alpha() for c in pixels)
    assert strongest > 0, "nothing was drawn"
    return {c.name() for c in pixels if c.alpha() == strongest}


def test_style_is_fusion_underneath(qapp):
    assert PdfDeskStyle().baseStyle().name().lower() == "fusion"


def test_clear_icon_is_drawn_in_the_palette_colour(qapp, light_palette, dark_palette):
    style = PdfDeskStyle()
    icon = style.standardIcon(CLEAR)
    for palette in (light_palette, dark_palette):
        qapp.setPalette(palette)
        expected = palette.color(QPalette.ColorRole.PlaceholderText).name()
        assert _ink(icon) == {expected}      # same icon object, new colour: drawn on demand


def test_other_icons_come_from_fusion(qapp):
    icon = PdfDeskStyle().standardIcon(QStyle.StandardPixmap.SP_DialogOkButton)
    assert icon.cacheKey() != PdfDeskStyle().standardIcon(CLEAR).cacheKey()
