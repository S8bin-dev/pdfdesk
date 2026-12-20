"""Files that ship with the GUI (the app icon).

`importlib.resources` finds them in a source checkout, an installed wheel and
the PyInstaller bundle alike, so no code builds paths from `__file__`.
"""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path

ICON_NAME = "pdfdesk.svg"


def icon_path() -> Path:
    """The app icon (SVG) on disk."""
    return Path(str(files(__name__) / ICON_NAME))
