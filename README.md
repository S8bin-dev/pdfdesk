# PDFDesk

An offline PDF toolkit for the Linux desktop (built on Pop!_OS), with 29 tools
in one window. Merge, split, compress, convert, OCR, sign, redact and more.

**Everything runs on your computer.** PDFDesk never uploads a file, calls a web
API or downloads anything while it runs, so it works with Wi-Fi off.

Every tool works two ways: in the desktop app and from the `pdfdesk` command
line. Both are generated from the same list of tools.

## Tools

| Category | Tools |
|---|---|
| **Organize** | Merge PDF · Split PDF · Remove Pages · Organize Pages (drag thumbnails to reorder, turn or remove) |
| **Optimize** | Compress PDF · Repair PDF · OCR PDF (make scans searchable) |
| **Convert to PDF** | Images · Word · PowerPoint · Excel · HTML → PDF |
| **Convert from PDF** | PDF → Images · Word · PowerPoint · Excel · Markdown · PDF/A |
| **Edit** | Rotate · Add Page Numbers · Add Watermark · Crop · Edit PDF (place text, white-out, boxes) · Fill PDF Form |
| **Security** | Protect (password) · Unlock · Sign (draw or type a signature) · Redact · Compare PDFs |

**Redact really removes content.** The text, the vector graphics and the image
pixels under each box are deleted from the file, not just covered with black.
The tests check that redacted words can't be found in the extracted text, in any
decompressed stream or in the raw bytes. **Sign** stamps a picture of your
signature. It is not a cryptographic (certificate) signature.

## Programs some tools need

Most tools need nothing beyond PDFDesk itself. A few hand the work to a
standard Linux program. Install those with apt:

| Program | Used by | Install |
|---|---|---|
| Ghostscript | Compress, PDF → PDF/A | `sudo apt install ghostscript` |
| LibreOffice | Word / PowerPoint / Excel → PDF | `sudo apt install libreoffice` |
| OCRmyPDF + Tesseract | OCR PDF | `sudo apt install ocrmypdf tesseract-ocr` |

If a program is missing, only the tools that need it stop working. They tell
you the exact command to install it. OCR is in English by default. For other
languages, add their Tesseract data, for example
`sudo apt install tesseract-ocr-fra` for French.

## Install the app (app menu launcher)

This installs PDFDesk for your user only, with no `sudo`. It builds a
self-contained copy of the app (Python, Qt and every library inside), then adds
**PDFDesk** to the app menu with its icon:

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[build]"            # PyInstaller (needs internet once)
.venv/bin/python scripts/build_bundle.py       # → dist/pdfdesk/
.venv/bin/python scripts/check_bundle.py --offline   # optional: run every tool with no network
.venv/bin/python scripts/install_desktop.py    # → app menu + ~/.local/bin/pdfdesk
```

The installer puts the app in `~/.local/lib/pdfdesk/` and the launcher in
`~/.local/share/applications/pdfdesk.desktop`. It also links the command line
to `~/.local/bin/pdfdesk`. Once it is installed, the repository and its `.venv`
are not needed to run PDFDesk.

To remove it: `.venv/bin/python scripts/install_desktop.py --uninstall`

## Run from source

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pdfdesk-gui                         # the desktop app
.venv/bin/pdfdesk list                        # every tool on the command line
.venv/bin/pdfdesk compress big.pdf --level extreme -o small.pdf
.venv/bin/pdfdesk merge a.pdf b.pdf c.pdf -o all.pdf
.venv/bin/pdfdesk redact contract.pdf --search "Jane Doe" -o redacted.pdf
```

`pdfdesk TOOL --help` shows a tool's options. Without `-o`, the output is
saved next to the input with a suffix (`report-compress.pdf`), and an existing
file is never overwritten unless you pass `--force`.

## Tests

```bash
.venv/bin/pytest            # the whole suite (GUI tests run offscreen)
.venv/bin/pytest tests/test_security.py -v
```

The tests build their own sample PDFs, so no sample files are stored in the
repository. Tests for tools whose program isn't installed are skipped.

## How it's built

- `src/pdfdesk/core/`: every tool is a plain Python function registered with
  `@tool(...)`, with no Qt imports. PyMuPDF does the rendering, editing and
  redaction, and pypdf/pikepdf handle structure, encryption and repair.
- `src/pdfdesk/gui/`: PySide6. Tool pages are built from each tool's
  registry entry. Tools run in a separate process, so the window stays
  responsive and Cancel works.
- Design notes and decisions: `docs/`. The roadmap is `PLAN.md`.

## Licence

AGPL-3.0-or-later (full text in [`LICENSE`](LICENSE)). PyMuPDF and
Ghostscript are AGPL, and PDFDesk uses the same licence.
