"""The engine (`pdfdesk.core`) must never import Qt or the GUI (CLAUDE.md rule).

Checked in a fresh Python process: in the test process PySide6 may already be
loaded by the GUI tests, which would hide a stray import.
"""

import subprocess
import sys

CHECK = """
import pkgutil, importlib, sys
import pdfdesk.core
from pdfdesk.core.registry import load_tools

for mod in pkgutil.iter_modules(pdfdesk.core.__path__, "pdfdesk.core."):
    importlib.import_module(mod.name)
load_tools()
import pdfdesk.cli   # the CLI must stay Qt-free too, so it starts fast

bad = sorted(m for m in sys.modules if m.split(".")[0] == "PySide6" or m.startswith("pdfdesk.gui"))
print("\\n".join(bad))
"""


def test_core_and_cli_do_not_import_qt_or_gui():
    result = subprocess.run([sys.executable, "-c", CHECK], capture_output=True, text=True,
                            timeout=60)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "", f"Qt/GUI modules imported:\n{result.stdout}"
