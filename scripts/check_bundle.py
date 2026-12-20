"""Run every PDFDesk tool through the bundled command line (dist/pdfdesk/pdfdesk).

    .venv/bin/python scripts/check_bundle.py              # with the network as it is
    .venv/bin/python scripts/check_bundle.py --offline    # with no network at all
    .venv/bin/python scripts/check_bundle.py --bundle ~/.local/lib/pdfdesk

Phase 8's "every tool works with Wi-Fi off", as a script. --offline re-runs
this script inside `unshare -rn`: a private network namespace that has no
network devices but loopback, so nothing can reach the internet. It needs no
sudo (an unprivileged user namespace).

Each tool runs in its own empty folder, without -o, so it saves next to its
input. It passes when the program exits 0, leaves new non-empty files, every
new PDF opens, and its extra check (if any) holds. A tool whose program isn't
installed (Ghostscript, LibreOffice, OCRmyPDF) is skipped. A registered tool
with no case here fails, so a new tool can't be forgotten.

Samples are made with this .venv's libraries; only the bundle runs the tools.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BUNDLE = ROOT / "dist" / "pdfdesk"
TIMEOUT = 600                    # seconds per tool (LibreOffice's first start is slow)
SECRET = "Classified 4242"       # what the redact case must remove
PASSWORD = "s3cret"

Check = Callable[[list[Path]], str | None]      # new files → problem, or None


@dataclass
class Case:
    tool: str
    inputs: list[str]                            # sample names, see make_samples()
    args: list[str] = field(default_factory=list)
    needs: tuple[str, ...] = ()                  # programs on PATH
    check: Check | None = None


# ---- samples (built with this .venv's libraries) --------------------------------------

def make_samples(folder: Path) -> None:
    import openpyxl
    import pymupdf
    from docx import Document
    from pptx import Presentation

    def text_pdf(name: str, pages: int = 3, password: str | None = None) -> None:
        with pymupdf.open() as doc:
            for n in range(1, pages + 1):
                doc.new_page().insert_text((72, 72), f"Page {n}", fontsize=24)
            doc[0].insert_text((72, 140), f"Account {SECRET}", fontsize=12)
            kwargs = {} if password is None else dict(
                encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=password, owner_pw=password)
            doc.save(folder / name, **kwargs)

    text_pdf("a.pdf")
    text_pdf("b.pdf", pages=2)
    text_pdf("locked.pdf", password=PASSWORD)

    with pymupdf.open() as doc:                  # a ruled table, for PDF → Excel
        page = doc.new_page()
        for r, row in enumerate([["Item", "Qty"], ["Apples", "3"], ["Pears", "12"]]):
            for c, text in enumerate(row):
                cell = pymupdf.Rect(72 + c * 110, 150 + r * 22, 182 + c * 110, 172 + r * 22)
                page.draw_rect(cell, color=(0, 0, 0), width=0.8)
                page.insert_text((cell.x0 + 5, cell.y1 - 7), text, fontsize=10)
        doc.save(folder / "table.pdf")

    with pymupdf.open() as source:               # a picture of text, for OCR
        page = source.new_page()
        page.insert_text((72, 120), "Hello OCR world", fontsize=28)
        pix = page.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
    with pymupdf.open() as doc:
        doc.new_page().insert_image(doc[0].rect, pixmap=pix)
        doc.save(folder / "scan.pdf")

    with pymupdf.open() as doc:                  # a form with one text field
        page = doc.new_page()
        widget = pymupdf.Widget()
        widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
        widget.field_name = "Full name"
        widget.rect = pymupdf.Rect(72, 72, 300, 92)
        page.add_widget(widget)
        doc.save(folder / "form.pdf")

    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 240, 80), False)
    pix.set_rect(pix.irect, (20, 40, 160))
    pix.save(folder / "signature.png")
    pix.save(folder / "photo.png")

    (folder / "page.html").write_text(
        "<html><body><h1>Hello HTML</h1><p>A paragraph.</p></body></html>", encoding="utf-8")
    document = Document()
    document.add_paragraph("Hello Word")
    document.save(folder / "letter.docx")
    deck = Presentation()
    deck.slides.add_slide(deck.slide_layouts[1]).shapes.title.text = "Hello Slides"
    deck.save(folder / "deck.pptx")
    book = openpyxl.Workbook()
    book.active.append(["Hello", "Excel"])
    book.save(folder / "sheet.xlsx")


# ---- extra checks -----------------------------------------------------------------------

def _pdf_text(files: list[Path]) -> str:
    import pymupdf
    pdf = next(f for f in files if f.suffix == ".pdf")
    with pymupdf.open(pdf) as doc:
        return " ".join(page.get_text() for page in doc)


def secret_gone(files: list[Path]) -> str | None:
    data = next(f for f in files if f.suffix == ".pdf").read_bytes()
    if SECRET in _pdf_text(files) or SECRET.encode() in data:
        return "the redacted text is still in the file"
    return None


def ocr_text(files: list[Path]) -> str | None:
    return None if "Hello OCR" in _pdf_text(files) else "no recognised text"


def needs_password(files: list[Path]) -> str | None:
    import pymupdf
    with pymupdf.open(files[0]) as doc:
        return None if doc.needs_pass else "the output opens without a password"


def no_password(files: list[Path]) -> str | None:
    import pymupdf
    with pymupdf.open(files[0]) as doc:
        return "the output still needs a password" if doc.needs_pass else None


EDITS = json.dumps([{"type": "text", "x": 20, "y": 20, "text": "Stamp"}])

CASES = [
    Case("merge", ["a.pdf", "b.pdf"]),
    Case("organize", ["a.pdf"], ["--order", "3, 1@90"]),
    Case("remove-pages", ["a.pdf"], ["--pages", "2"]),
    Case("split", ["a.pdf"]),
    Case("compress", ["a.pdf"], needs=("gs",)),
    Case("ocr", ["scan.pdf"], needs=("ocrmypdf", "tesseract"), check=ocr_text),
    Case("repair", ["a.pdf"]),
    Case("excel-to-pdf", ["sheet.xlsx"], needs=("soffice",)),
    Case("html-to-pdf", ["page.html"]),
    Case("images-to-pdf", ["photo.png"]),
    Case("powerpoint-to-pdf", ["deck.pptx"], needs=("soffice",)),
    Case("word-to-pdf", ["letter.docx"], needs=("soffice",)),
    Case("pdf-to-excel", ["table.pdf"]),
    Case("pdf-to-images", ["a.pdf"]),
    Case("pdf-to-markdown", ["a.pdf"]),
    Case("pdf-to-pdfa", ["a.pdf"], needs=("gs",)),
    Case("pdf-to-powerpoint", ["a.pdf"]),
    Case("pdf-to-word", ["a.pdf"]),
    Case("add-page-numbers", ["a.pdf"]),
    Case("watermark", ["a.pdf"]),
    Case("crop", ["a.pdf"], ["--top", "10"]),
    Case("edit-pdf", ["a.pdf"], ["--edits", EDITS]),
    Case("fill-form", ["form.pdf"], ["--values", "Full name = Ada"]),
    Case("rotate", ["a.pdf"]),
    Case("compare", ["a.pdf", "b.pdf"]),
    Case("protect", ["a.pdf"], ["--password", PASSWORD], check=needs_password),
    Case("redact", ["a.pdf"], ["--search", SECRET], check=secret_gone),
    Case("sign", ["a.pdf"], ["--signature", "{samples}/signature.png"]),
    Case("unlock", ["locked.pdf"], ["--password", PASSWORD], check=no_password),
]


# ---- running ----------------------------------------------------------------------------

def registered_tools() -> list[str]:
    from pdfdesk.core.registry import all_tools, load_tools
    load_tools()
    return [spec.id for spec in all_tools()]


def missing_cases() -> list[str]:
    """Registered tools that have no case in CASES."""
    covered = {case.tool for case in CASES}
    return [tool for tool in registered_tools() if tool not in covered]


def network_is_off() -> bool:
    """True when nothing outside this machine can be reached."""
    try:
        socket.create_connection(("1.1.1.1", 53), timeout=3).close()
    except OSError:
        return True
    return False


def run_case(case: Case, cli: Path, samples: Path, work: Path) -> tuple[str, str]:
    """('pass' | 'fail' | 'skip', detail)."""
    missing = [p for p in case.needs if shutil.which(p) is None]
    if missing:
        return "skip", f"{', '.join(missing)} not installed"
    folder = work / case.tool
    folder.mkdir()
    for name in case.inputs:
        shutil.copy(samples / name, folder / name)
    before = set(folder.iterdir())
    args = [a.replace("{samples}", str(samples)) for a in case.args]
    try:
        done = subprocess.run([str(cli), case.tool, *case.inputs, *args, "--quiet"],
                              cwd=folder, capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return "fail", f"timed out after {TIMEOUT} s"
    if done.returncode != 0:
        lines = (done.stderr or done.stdout).strip().splitlines()
        return "fail", f"exit {done.returncode}: {lines[-1] if lines else 'no output'}"
    new = sorted(p for p in folder.rglob("*") if p.is_file() and p not in before)
    if not new or any(p.stat().st_size == 0 for p in new):
        return "fail", "no output file, or an empty one"
    import pymupdf
    for pdf in (p for p in new if p.suffix == ".pdf"):
        try:
            with pymupdf.open(pdf) as doc:
                if not doc.needs_pass and doc.page_count == 0:
                    return "fail", f"{pdf.name} has no pages"
        except Exception as exc:                    # noqa: BLE001 - report, keep going
            return "fail", f"{pdf.name} doesn't open: {exc}"
    problem = case.check(new) if case.check else None
    if problem:
        return "fail", problem
    return "pass", ", ".join(p.name for p in new[:3]) + (" …" if len(new) > 3 else "")


def check(bundle: Path) -> int:
    cli = bundle / "pdfdesk"
    if not cli.is_file():
        print(f"No bundle at {bundle}. Build it with: .venv/bin/python scripts/build_bundle.py")
        return 2
    print(f"Bundle: {bundle}")
    print(f"Network: {'off' if network_is_off() else 'ON (use --offline to turn it off)'}")
    results = {"pass": 0, "fail": 0, "skip": 0}
    for tool in missing_cases():
        print(f"  FAIL  {tool:<18} no case in scripts/check_bundle.py")
        results["fail"] += 1
    with tempfile.TemporaryDirectory(prefix="pdfdesk-check-") as tmp:
        samples, work = Path(tmp) / "samples", Path(tmp) / "work"
        samples.mkdir()
        work.mkdir()
        make_samples(samples)
        for case in CASES:
            status, detail = run_case(case, cli, samples, work)
            results[status] += 1
            print(f"  {status.upper():<5} {case.tool:<18} {detail}", flush=True)
    print(f"{results['pass']} passed, {results['fail']} failed, {results['skip']} skipped")
    return 1 if results["fail"] else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--bundle", type=Path, default=DEFAULT_BUNDLE,
                        help="the bundle folder (default: dist/pdfdesk)")
    parser.add_argument("--offline", action="store_true",
                        help="run inside a network namespace with no network (unshare -rn)")
    args = parser.parse_args(argv)
    if args.offline and os.environ.get("PDFDESK_CHECK_OFFLINE") != "1":
        if shutil.which("unshare") is None:
            print("--offline needs `unshare` (util-linux).")
            return 2
        env = {**os.environ, "PDFDESK_CHECK_OFFLINE": "1"}
        command = ["unshare", "-rn", sys.executable, __file__, "--offline",
                   "--bundle", str(args.bundle.resolve())]
        return subprocess.run(command, env=env).returncode
    if args.offline and not network_is_off():
        print("The network is still reachable inside the namespace; stopping.")
        return 2
    return check(args.bundle.resolve())


if __name__ == "__main__":
    sys.exit(main())
