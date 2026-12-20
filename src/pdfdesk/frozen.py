"""Running from the PyInstaller bundle (packaging/, decisions P3–P4).

PyInstaller's launcher points LD_LIBRARY_PATH at the bundle's own libraries
(its Qt, OpenSSL, libstdc++ …) and keeps the user's value in
LD_LIBRARY_PATH_ORIG. Programs we start (Ghostscript, LibreOffice, OCRmyPDF,
and xdg-open when Qt opens a result) would inherit it and load our copies
instead of the system's, which can crash them. The running process doesn't
care any more (the dynamic loader reads the variable once, at start), and a
worker process goes through the launcher again, so it's safe to put the
user's value back at startup.

No Qt here: the CLI uses it too.
"""

from __future__ import annotations

import sys
from collections.abc import MutableMapping

LIBRARY_PATH = "LD_LIBRARY_PATH"
SAVED_SUFFIX = "_ORIG"


def is_frozen() -> bool:
    """True inside the PyInstaller bundle."""
    return bool(getattr(sys, "frozen", False))


def restore_library_path(environ: MutableMapping[str, str]) -> None:
    """Give `environ` the LD_LIBRARY_PATH the user had before our launcher
    changed it (or none, if they had none)."""
    saved = environ.pop(LIBRARY_PATH + SAVED_SUFFIX, None)
    if saved is None:
        environ.pop(LIBRARY_PATH, None)
    else:
        environ[LIBRARY_PATH] = saved


def prepare_frozen_process() -> None:
    """Call first thing in the bundle's entry scripts. Does nothing when
    running from source."""
    if not is_frozen():
        return
    import multiprocessing
    import os

    # A "spawn" worker (gui/worker.py) is this same executable started with
    # multiprocessing's arguments: freeze_support() runs the tool and exits.
    multiprocessing.freeze_support()
    restore_library_path(os.environ)
