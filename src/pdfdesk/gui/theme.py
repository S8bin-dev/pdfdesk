"""Light / dark theme: the user's choice, our own colours, and live restyling.

The choice ("system", "light" or "dark") is saved with QSettings and applied
with `QStyleHints.setColorScheme`; Fusion then switches its whole palette.
"system" follows the desktop, including when it changes while PDFDesk runs.
(The `offscreen` platform used by tests ignores the request.)

Two things don't follow a palette change by themselves, so this module handles them:

* Stylesheets resolve `palette(...)` once. `refresh_styles(root)` re-applies every
  stylesheet under `root`; the main window calls it whenever its palette changes.
* Our own fixed colours (category accents, error and success text) have a light
  and a dark variant, each at least 4.5:1 against the backgrounds it sits on.
  Write them in a stylesheet as `$name` (e.g. `color: $error;`) and set it with
  `set_style(widget, qss)`; the variant is picked when the stylesheet is applied.
"""

from __future__ import annotations

from string import Template

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QGuiApplication, QPalette
from PySide6.QtWidgets import QWidget

THEMES = ("system", "light", "dark")
THEME_LABELS = {"system": "System", "light": "Light", "dark": "Dark"}
DEFAULT_THEME = "system"
SETTINGS_KEY = "appearance/theme"

_SCHEMES = {
    "system": Qt.ColorScheme.Unknown,       # Unknown = follow the desktop
    "light": Qt.ColorScheme.Light,
    "dark": Qt.ColorScheme.Dark,
}

# name → (on light, on dark). Radix "step 11" text colours; four light ones
# darkened slightly to reach 4.5:1 on Fusion's light window (#efefef).
COLORS: dict[str, tuple[str, str]] = {
    "organize": ("#ce2c31", "#ff9592"),
    "optimize": ("#1f7a52", "#3dd68c"),
    "convert_to": ("#b94700", "#ff801f"),
    "convert_from": ("#0c6cc1", "#70b8ff"),
    "edit": ("#8145b5", "#d19dff"),
    "security": ("#007969", "#0bd8b6"),
    "neutral": ("#60646c", "#b0b4ba"),
    "error": ("#ce2c31", "#ff9592"),
    "success": ("#1f7a52", "#3dd68c"),
}

# Category → colour name; a category not listed here gets "neutral".
CATEGORY_COLORS: dict[str, str] = {
    "Organize": "organize",
    "Optimize": "optimize",
    "Convert to PDF": "convert_to",
    "Convert from PDF": "convert_from",
    "Edit": "edit",
    "Security": "security",
}

_TEMPLATE_PROPERTY = "pdfdeskStyle"     # where set_style keeps a widget's template


# ---- the user's choice --------------------------------------------------------

def _settings() -> QSettings:
    # Explicit names, so it's the same file whether or not a QApplication set them.
    return QSettings("PDFDesk", "PDFDesk")


def load_theme() -> str:
    """The saved choice; "system" if none was saved or the value is unknown."""
    value = _settings().value(SETTINGS_KEY, DEFAULT_THEME)
    return value if value in THEMES else DEFAULT_THEME


def save_theme(theme: str) -> None:
    if theme not in THEMES:
        raise ValueError(f"unknown theme {theme!r}; expected one of {THEMES}")
    _settings().setValue(SETTINGS_KEY, theme)


def _set_color_scheme(scheme: Qt.ColorScheme) -> None:
    """The one call into Qt; tests replace it to see what was asked for."""
    QGuiApplication.styleHints().setColorScheme(scheme)


def apply_theme(theme: str) -> None:
    """Ask Qt for `theme`'s colour scheme. The palette change that follows
    reaches every window (see `refresh_styles`)."""
    _set_color_scheme(_SCHEMES[theme])


# ---- colours ------------------------------------------------------------------

def is_dark(palette: QPalette | None = None) -> bool:
    """True when the window background is dark (the application palette by default)."""
    palette = palette or QGuiApplication.palette()
    return palette.color(QPalette.ColorRole.Window).lightness() < 128


def color(name: str, dark: bool | None = None) -> str:
    """The variant of colour `name` for the current (or the given) brightness."""
    light_variant, dark_variant = COLORS[name]
    return dark_variant if (is_dark() if dark is None else dark) else light_variant


def category_color(category: str, dark: bool | None = None) -> str:
    return color(CATEGORY_COLORS.get(category, "neutral"), dark)


def fill(qss: str, dark: bool | None = None) -> str:
    """`qss` with every `$name` replaced by that colour's current variant."""
    dark = is_dark() if dark is None else dark
    return Template(qss).substitute({name: color(name, dark) for name in COLORS})


def set_style(widget: QWidget, qss: str) -> None:
    """Give `widget` the stylesheet `qss`, whose `$name`s are our colours.
    `refresh_styles` fills it in again after a theme change."""
    widget.setProperty(_TEMPLATE_PROPERTY, qss)
    widget.setStyleSheet(fill(qss))


def refresh_styles(root: QWidget) -> None:
    """Re-apply every stylesheet under `root` (included), so `palette(...)`
    and `$name` colours match the current palette."""
    dark = is_dark()
    for widget in (root, *root.findChildren(QWidget)):
        template = widget.property(_TEMPLATE_PROPERTY)
        if template:
            widget.setStyleSheet(fill(template, dark))
        elif widget.styleSheet():
            widget.setStyleSheet(widget.styleSheet())     # same text: Qt re-resolves it
