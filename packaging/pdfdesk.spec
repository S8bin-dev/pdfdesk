# PyInstaller spec: one folder, dist/pdfdesk/, with two programs that share
# every library: `pdfdesk-gui` (the window) and `pdfdesk` (the command line).
# Build with:  .venv/bin/python scripts/build_bundle.py
# Decisions P1–P6 in docs/packaging-design.md.

import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

HERE = SPECPATH                             # packaging/  (set by PyInstaller)
SRC = os.path.join(HERE, "..", "src")
ENTRIES = {"gui_entry", "cli_entry"}

# load_tools() imports the tool modules by name, which PyInstaller can't see.
hidden = collect_submodules("pdfdesk")

datas = [(os.path.join(SRC, "pdfdesk", "gui", "resources", "pdfdesk.svg"),
          "pdfdesk/gui/resources")]
datas += collect_data_files("pymupdf", excludes=["mupdf-devel/**"])  # layout models (.onnx)
datas += collect_data_files("pymupdf4llm")
datas += collect_data_files("docx")          # python-docx's blank document (PDF → Word)
datas += collect_data_files("pptx")          # python-pptx's blank deck (PDF → PowerPoint)

# The app uses QtCore, QtGui, QtWidgets and QtDBus only. PyInstaller follows
# imports, so most of Qt stays out by itself; these are big and never wanted.
excludes = [
    "tkinter",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel", "PySide6.QtWebView", "PySide6.QtWebSockets",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuick3D", "PySide6.QtQuickWidgets",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.QtMultimedia",
    "PySide6.QtCharts", "PySide6.QtGraphs", "PySide6.QtDataVisualization",
    "PySide6.QtPdf", "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtLocation",
]

a = Analysis(
    [os.path.join(HERE, "gui_entry.py"), os.path.join(HERE, "cli_entry.py")],
    pathex=[SRC],
    hiddenimports=hidden,
    datas=datas,
    excludes=excludes,
    # python-pptx and python-docx find their templates as <module folder>/../templates.
    # Inside the archive those module folders don't exist on disk, so ".." fails
    # (PDF → PowerPoint crashed). As plain .py files the folders are real.
    module_collection_mode={"pptx": "py", "docx": "py"},
    noarchive=False,
)
pyz = PYZ(a.pure)


def scripts_for(entry):
    """PyInstaller's runtime hooks (multiprocessing, PySide6 …) plus one entry script."""
    return [s for s in a.scripts if s[0] not in ENTRIES or s[0] == entry]


gui = EXE(
    pyz,
    scripts_for("gui_entry"),
    exclude_binaries=True,
    name="pdfdesk-gui",
    console=False,
    strip=False,
    upx=False,
)
cli = EXE(
    pyz,
    scripts_for("cli_entry"),
    exclude_binaries=True,
    name="pdfdesk",
    console=True,
    strip=False,
    upx=False,
)
coll = COLLECT(
    gui,
    cli,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="pdfdesk",
)
