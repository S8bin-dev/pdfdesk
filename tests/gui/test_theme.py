"""theme.py: the saved choice, the colour pairs, and restyling after a palette change."""

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtWidgets import QLabel, QWidget  # noqa: E402

from pdfdesk.core.registry import CATEGORIES  # noqa: E402
from pdfdesk.gui import theme  # noqa: E402
from tests.gui.conftest import DARK_COLORS, LIGHT_COLORS  # noqa: E402


# ---- the saved choice ----------------------------------------------------------

def test_default_is_system(qapp):
    assert theme.load_theme() == "system"


@pytest.mark.parametrize("choice", theme.THEMES)
def test_saved_choice_is_loaded_back(qapp, choice):
    theme.save_theme(choice)
    assert theme.load_theme() == choice


def test_settings_go_to_the_test_folder(qapp, settings_dir):
    theme.save_theme("dark")
    saved = list(settings_dir.rglob("*.conf"))
    assert len(saved) == 1
    assert "theme=dark" in saved[0].read_text()


def test_unknown_saved_value_falls_back_to_system(qapp):
    QSettings("PDFDesk", "PDFDesk").setValue(theme.SETTINGS_KEY, "purple")
    assert theme.load_theme() == "system"


def test_saving_an_unknown_theme_is_refused(qapp):
    with pytest.raises(ValueError, match="unknown theme 'purple'"):
        theme.save_theme("purple")


@pytest.mark.parametrize("choice, scheme", [
    ("system", Qt.ColorScheme.Unknown),
    ("light", Qt.ColorScheme.Light),
    ("dark", Qt.ColorScheme.Dark),
])
def test_apply_theme_asks_qt_for_the_scheme(qapp, color_schemes, choice, scheme):
    theme.apply_theme(choice)
    assert color_schemes == [scheme]


# ---- colours ----------------------------------------------------------------------

def _luminance(name: str) -> float:
    def channel(v: int) -> float:
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    c = QColor(name)
    return 0.2126 * channel(c.red()) + 0.7152 * channel(c.green()) + 0.0722 * channel(c.blue())


def contrast(a: str, b: str) -> float:
    """WCAG contrast ratio, 1 to 21; body text needs 4.5."""
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


BACKGROUNDS = ("Window", "Base", "AlternateBase")     # what our colours sit on


@pytest.mark.parametrize("name", theme.COLORS)
def test_every_colour_is_readable_on_its_background(name):
    light, dark = theme.COLORS[name]
    for role in BACKGROUNDS:
        assert contrast(light, LIGHT_COLORS[role]) >= 4.5, (name, light, role)
        assert contrast(dark, DARK_COLORS[role]) >= 4.5, (name, dark, role)


def test_every_category_has_its_own_colour():
    assert set(theme.CATEGORY_COLORS) <= set(CATEGORIES)
    assert set(theme.CATEGORY_COLORS.values()) <= set(theme.COLORS)
    assert len(set(theme.CATEGORY_COLORS.values())) == len(theme.CATEGORY_COLORS)


def test_color_picks_the_variant(qapp):
    assert theme.color("error", dark=False) == theme.COLORS["error"][0]
    assert theme.color("error", dark=True) == theme.COLORS["error"][1]


def test_unknown_category_is_neutral(qapp):
    assert theme.category_color("Intelligence", dark=True) == theme.COLORS["neutral"][1]
    assert theme.category_color("Edit", dark=False) == theme.COLORS["edit"][0]


def test_is_dark_follows_the_application_palette(qapp, light_palette, dark_palette):
    qapp.setPalette(light_palette)
    assert not theme.is_dark()
    qapp.setPalette(dark_palette)
    assert theme.is_dark()


def test_fill_replaces_names_with_colours():
    qss = "QLabel { color: $error; background: palette(base); }"
    assert theme.fill(qss, dark=True) == (
        f"QLabel {{ color: {theme.COLORS['error'][1]}; background: palette(base); }}")


def test_fill_rejects_an_unknown_name():
    with pytest.raises(KeyError, match="nope"):
        theme.fill("color: $nope;", dark=False)


# ---- restyling after a palette change ------------------------------------------

def test_refresh_styles_picks_the_dark_variant(qtbot, qapp, light_palette, dark_palette):
    qapp.setPalette(light_palette)
    label = QLabel("Error")
    qtbot.addWidget(label)
    theme.set_style(label, "color: $error;")
    assert label.styleSheet() == f"color: {theme.COLORS['error'][0]};"

    qapp.setPalette(dark_palette)
    theme.refresh_styles(label)
    assert label.styleSheet() == f"color: {theme.COLORS['error'][1]};"


def _background_of(widget: QWidget) -> str:
    image = widget.grab().toImage()
    return QColor(image.pixel(image.width() // 2, image.height() // 2)).name()


def test_palette_stylesheets_are_stale_until_refreshed(qtbot, qapp, light_palette,
                                                       dark_palette):
    """The reason refresh_styles exists: Qt resolves palette(...) once."""
    qapp.setPalette(light_palette)
    parent = QWidget()
    qtbot.addWidget(parent)
    parent.resize(100, 40)
    plain = QLabel(parent)                           # a plain setStyleSheet, no $names
    plain.setStyleSheet("background: palette(base);")
    plain.resize(100, 40)
    light_base = LIGHT_COLORS["Base"]
    assert _background_of(plain) == light_base

    qapp.setPalette(dark_palette)
    assert _background_of(plain) == light_base      # stale
    theme.refresh_styles(parent)
    assert _background_of(plain) == "#323232"
