"""The app icon: ships with the package and Qt can draw it."""

import xml.etree.ElementTree as ET

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtGui import QColor, QImage  # noqa: E402

from pdfdesk.gui.app import app_icon  # noqa: E402
from pdfdesk.gui.resources import ICON_NAME, icon_path  # noqa: E402

SVG_NS = "{http://www.w3.org/2000/svg}"


def test_icon_file_is_found_and_is_svg():
    path = icon_path()
    assert path.name == ICON_NAME
    assert path.is_file()
    root = ET.parse(path).getroot()             # well-formed XML
    assert root.tag == f"{SVG_NS}svg"
    assert root.get("viewBox") == "0 0 128 128"  # square, as icon themes expect


def test_icon_draws(qapp):
    icon = app_icon()
    assert not icon.isNull()
    image: QImage = icon.pixmap(128, 128).toImage()
    assert image.width() == 128
    # Background red near a corner, the white page in the middle.
    assert image.pixelColor(12, 64) == QColor("#ce2c31")
    assert image.pixelColor(40, 40) == QColor("#ffffff")
    # Outside the rounded corner stays transparent.
    assert image.pixelColor(0, 0).alpha() == 0
