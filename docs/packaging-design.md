# Packaging design (Phase 8)

How PDFDesk becomes an app you open from the Pop!_OS app menu, with no
terminal, no repository and no network. The build half of Phase 8. The GitHub
half (push, GitHub app, PR review) is separate and not covered here.

```bash
.venv/bin/pip install -e ".[build]"                   # PyInstaller (internet once, at build time)
.venv/bin/python scripts/build_bundle.py              # → dist/pdfdesk/  (~650 MB)
.venv/bin/python scripts/check_bundle.py --offline    # all 29 tools, no network
.venv/bin/python scripts/install_desktop.py           # app menu + ~/.local/bin/pdfdesk
.venv/bin/python scripts/install_desktop.py --uninstall
```

| File | Role |
|---|---|
| `packaging/pdfdesk.spec` | PyInstaller recipe: one folder, two programs |
| `packaging/gui_entry.py`, `cli_entry.py` | the programs' entry scripts |
| `src/pdfdesk/frozen.py` | what changes when running from the bundle (no Qt) |
| `src/pdfdesk/gui/resources/pdfdesk.svg` | the app icon (hand-written SVG) |
| `scripts/build_bundle.py` | runs PyInstaller with the spec |
| `scripts/check_bundle.py` | runs every tool through the bundled CLI |
| `scripts/install_desktop.py` | user-level install / uninstall |

## Decisions

- **P1 PyInstaller, not Flatpak.** flatpak-builder isn't installed. A Flatpak
  also needs a runtime download, and its sandbox can't run the system's
  Ghostscript, LibreOffice or OCRmyPDF without `flatpak-spawn --host`. A
  PyInstaller folder runs them directly, like the source version does. (Your
  choice when we planned Phase 8.)
- **P2 One folder (onedir), not one file.** A onefile build unpacks ~650 MB to
  /tmp on every start (slow), and so would every tool run, because each run
  starts a new worker process. One folder starts at once.
- **P3 Two programs, one folder.** `pdfdesk-gui` (windowed) and `pdfdesk` (CLI)
  come from one Analysis and share every library, so the CLI costs a few kB
  and not another 650 MB. Each EXE keeps all of PyInstaller's runtime hooks,
  plus only its own entry script.
- **P4 `freeze_support()` first thing.** The GUI runs tools in a "spawn"
  process (engine decision on worker processes). In a frozen app, that process is
  the same executable started with multiprocessing's arguments. Without this
  call it would open a second window instead of running the tool.
- **P5 Undo the launcher's LD_LIBRARY_PATH at startup.** PyInstaller points
  LD_LIBRARY_PATH at the bundle's `_internal/` (checked: it does). Programs we
  start (gs, soffice, ocrmypdf, and xdg-open when Qt opens a result) would
  inherit it and load our Qt/OpenSSL/libstdc++ instead of the system's.
  `pdfdesk.frozen` puts back the user's own value (`LD_LIBRARY_PATH_ORIG`, or
  none) once, at startup. That is safe because the loader read the variable
  when the process started, and a new worker goes through the launcher again.
  This is broader than patching only `run_external` (the plan's first idea)
  because it also covers the programs Qt starts. Checked with a fake `gs` that
  wrote down its environment: the frozen parent had the bundle path, and the
  child had none.
- **P6 python-pptx and python-docx are shipped as .py files.** They find their
  templates as `<module folder>/../templates`. Inside PyInstaller's archive the
  module folder doesn't exist on disk, so `..` fails. `check_bundle.py` caught
  this: PDF → PowerPoint crashed. `module_collection_mode` puts those two
  packages on disk.
- **P7 Exclude unused Qt.** The app imports only QtCore, QtGui, QtWidgets and
  QtDBus. PyInstaller already follows imports, so the exclude list (WebEngine,
  QML/Quick, 3D, Multimedia, Charts, Pdf …) is a safety net against a library
  pulling one in. The folder is ~650 MB, mostly OpenCV (from pdf2docx), PySide6,
  PyMuPDF (with its layout models) and onnxruntime.
- **P8 Install per user, under `~/.local`, with no sudo.** The app goes to
  `~/.local/lib/pdfdesk/` as a copy, so the launcher survives the repository or
  `.venv` moving. The launcher goes to `~/.local/share/applications/pdfdesk.desktop`,
  the icon to `hicolor/scalable/apps/pdfdesk.svg`, and the CLI is linked as
  `~/.local/bin/pdfdesk` (already on PATH). The new copy is made next to the old
  one and swapped in, so a failed copy leaves the old version working.
- **P9 The installer never removes what it didn't make.** It only replaces or
  removes `~/.local/lib/pdfdesk` if that folder looks like a PDFDesk build. It
  only removes `~/.local/bin/pdfdesk` if that is our link, and it leaves an
  existing file of that name alone.
- **P10 Launcher details.** `Icon=pdfdesk` (themed icon name, not a path).
  `StartupWMClass=PDFDesk` matches the window's X11 class, which was read with
  xprop from the running bundle, and `setDesktopFileName("pdfdesk")` covers
  Wayland. That way the dock groups the window under the launcher.
  `Categories=Office;` uses one main category, so the menu doesn't list it twice.
  `Version=1.4` is the newest version Pop!_OS 22.04's `desktop-file-validate`
  knows. The file validates clean (tested).
- **P11 The icon is hand-written SVG.** It's text, so no binary file is
  committed, and it scales to any size. It shows a page with a folded corner on
  a desk, in the app's own red (`#ce2c31`). It ships as package data and is
  found with `importlib.resources`, so the same code works from source, from an
  installed wheel and from the bundle.
- **P12 "Every tool works offline" is a script.** `check_bundle.py --offline`
  re-runs itself in `unshare -rn`, a user and network namespace with no network
  devices (no sudo needed). It confirms that the network is unreachable, then
  runs every registered tool through the bundled CLI on samples it builds. A
  tool passes on exit 0 plus new non-empty files, every new PDF opening, and an
  extra check for Redact (the secret is gone from the text and the bytes),
  OCR, Protect and Unlock. A registered tool without a case fails, so new tools
  can't be forgotten (`tests/test_bundle.py` asserts this too). Result: 29/29,
  from `dist/` and from the installed copy.
- **P13 Bundle tests skip without a bundle.** `tests/test_bundle.py` runs the
  frozen CLI (merge, compress via Ghostscript, a clean error) only when
  `dist/pdfdesk/pdfdesk` exists, so a normal test run doesn't need a 20 s build.
  A stale bundle can make them misleading: rebuild after changing the code.
- **P14 No "Open With" for PDFs yet.** Opening a PDF *with* PDFDesk needs a
  design choice (which tool?). It's listed in PLAN.md as a later idea.

## Limits

- The bundle is built for this machine's kind of system (glibc 2.35, x86-64)
  and uses the system's Ghostscript, LibreOffice and Tesseract. It isn't a
  portable download for other distributions.
- The GUI's worker path in the bundle (P4) is checked by using the app (run a
  tool from the window), not by an automated test. The CLI path has no worker
  process.
- After changing the code: rebuild, then reinstall (`build_bundle.py`, then
  `install_desktop.py`). The installed app doesn't follow the repository.
