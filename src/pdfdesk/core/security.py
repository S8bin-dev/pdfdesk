"""Security tools: protect, unlock, … (one decorated function each)."""

from __future__ import annotations

import difflib
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal

import pikepdf
import pymupdf

from pdfdesk.core.errors import InputError, OptionError, PasswordRequired
from pdfdesk.core.files import open_pdf, safe_output
from pdfdesk.core.options import File, Number, Option, Text
from pdfdesk.core.pages import ALL, PageSpec
from pdfdesk.core.progress import ProgressFn, noop_progress
from pdfdesk.core.registry import tool


def _open_plain(src: Path) -> pikepdf.Pdf:
    """Open an unencrypted (or permissions-only) PDF with pikepdf."""
    try:
        return pikepdf.open(src)
    except pikepdf.PasswordError:
        raise PasswordRequired(f"{Path(src).name} is protected with a password.") from None
    except pikepdf.PdfError as exc:
        raise InputError(f"Can't open {Path(src).name}: it isn't a valid PDF or it is damaged.",
                         hint="Try the Repair PDF tool.") from exc


@tool(name="Protect PDF", category="Security", inputs="pdf", output="pdf")
def protect(src: Path, output: Path, *,
            password: Annotated[str, Text(secret=True, help="Needed to open the PDF")],
            allow_printing: Annotated[bool, Option(help="Let readers print it")] = True,
            allow_copying: Annotated[bool, Option(
                help="Let readers copy its text and images")] = True,
            progress: ProgressFn | None = None) -> Path:
    """Add a password to a PDF (AES-256 encryption)."""
    progress = progress or noop_progress
    if not password:
        raise OptionError("Enter a password.", option="password")
    progress(0, 1, "Encrypting…")
    with _open_plain(src) as pdf, safe_output(output) as tmp:
        allow = pikepdf.Permissions(
            print_lowres=allow_printing, print_highres=allow_printing,
            extract=allow_copying, accessibility=True)
        # A random owner password: nobody holds owner rights, so the
        # permissions above bind everyone who opens it with `password`.
        encryption = pikepdf.Encryption(user=password, owner=secrets.token_hex(16), R=6,
                                        allow=allow)
        pdf.save(tmp, encryption=encryption)
        progress(1, 1, "Encrypted")
    return output


@tool(name="Unlock PDF", category="Security", inputs="pdf", output="pdf")
def unlock(src: Path, output: Path, *,
           password: Annotated[str, Text(
               secret=True,
               help="The password that opens it; leave blank if it opens without one")] = "",
           progress: ProgressFn | None = None) -> Path:
    """Remove the password and restrictions from a PDF you can open."""
    progress = progress or noop_progress
    name = Path(src).name
    progress(0, 1, "Decrypting…")
    try:
        pdf = pikepdf.open(src, password=password)
    except pikepdf.PasswordError:
        if password:
            raise OptionError("That password doesn't open this PDF.", option="password",
                              hint="Check for typos and Caps Lock.") from None
        raise OptionError(f"{name} needs a password to open.", option="password") from None
    except pikepdf.PdfError as exc:
        raise InputError(f"Can't open {name}: it isn't a valid PDF or it is damaged.",
                         hint="Try the Repair PDF tool.") from exc
    with pdf, safe_output(output) as tmp:
        if not pdf.is_encrypted:
            raise InputError(f"{name} isn't protected; there is nothing to unlock.")
        pdf.save(tmp)                       # saved without encryption
        progress(1, 1, "Unlocked")
    return output


# ---- redact ---------------------------------------------------------------------------

MM = 72 / 25.4
_AREA = re.compile(r"^\s*([^:]+):\s*([-\d.]+)\s*,\s*([-\d.]+)\s*,\s*([-\d.]+)\s*,\s*([-\d.]+)\s*$")


def parse_areas(text: str, page_count: int) -> dict[int, list[pymupdf.Rect]]:
    """ "1: 10,20,80,30; 2-3: 0,0,50,10" → {0: [Rect in mm], 1: [...], 2: [...]}.

    Pages use the page syntax ("all", "2-3", …); x0,y0,x1,y1 are millimetres from the
    top-left of the page as the reader sees it. Items are separated by ";" or new lines.
    """
    areas: dict[int, list[pymupdf.Rect]] = {}
    for item in re.split(r"[;\n]", text):
        if not item.strip():
            continue
        match = _AREA.match(item)
        if not match:
            raise OptionError(f"Can't read the area '{item.strip()}'.", option="areas",
                              hint="Write page: x0,y0,x1,y1 in mm, e.g. 1: 20,30,120,45")
        try:
            pages = PageSpec.parse(match[1]).resolve(page_count)
        except OptionError as exc:
            raise OptionError(exc.message, option="areas", hint=exc.hint) from None
        x0, y0, x1, y1 = (float(v) for v in match.groups()[1:])
        rect = pymupdf.Rect(x0, y0, x1, y1).normalize()
        if rect.is_empty:
            raise OptionError(f"The area '{item.strip()}' has no size.", option="areas")
        for index in pages:
            areas.setdefault(index, []).append(rect)
    return areas


def _search_hits(page: pymupdf.Page, phrases: list[str], patterns: list[re.Pattern]
                 ) -> list[pymupdf.Rect]:
    """Rectangles (PDF coordinates) of every phrase or pattern match on the page."""
    hits: list[pymupdf.Rect] = []
    for phrase in phrases:
        hits.extend(page.search_for(phrase))            # case-insensitive, across lines
    if patterns:
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                text = "".join(span["text"] for span in line["spans"])
                for pattern in patterns:
                    for match in pattern.finditer(text):
                        if match.group(0).strip():
                            hits.extend(page.search_for(match.group(0), clip=line["bbox"]))
    return hits


@tool(name="Redact PDF", category="Security", inputs="pdf", output="pdf")
def redact(src: Path, output: Path, *,
           search: Annotated[str, Text(
               multiline=True, placeholder="John Smith\n555-0100",
               help="Words or phrases to black out, one per line (any letter case)")] = "",
           regex: Annotated[bool, Option(
               label="Lines are patterns",
               help="Treat each line as a regular expression, e.g. \\d{3}-\\d{2}-\\d{4}")
                            ] = False,
           areas: Annotated[str, Text(
               multiline=True, placeholder="1: 20,30,120,45",
               help="Boxes to black out: page: x0,y0,x1,y1 in mm from the top-left")] = "",
           pages: Annotated[PageSpec, Option(help="Pages to search, e.g. 1-3")] = ALL,
           remove_metadata: Annotated[bool, Option(
               help="Also clear the title, author and other document details")] = True,
           progress: ProgressFn | None = None) -> Path:
    """Permanently remove text and pictures under black boxes (true redaction)."""
    progress = progress or noop_progress
    lines = [line.strip() for line in search.splitlines() if line.strip()]
    if not lines and not areas.strip():
        raise OptionError("Enter something to redact: words to find, or areas.",
                          option="search")
    patterns: list[re.Pattern] = []
    if regex:
        for line in lines:
            try:
                patterns.append(re.compile(line))
            except re.error as exc:
                raise OptionError(f"'{line}' isn't a valid pattern: {exc}.",
                                  option="search") from None
    phrases = [] if regex else lines
    with open_pdf(src) as doc, safe_output(output) as tmp:
        area_map = parse_areas(areas, doc.page_count) if areas.strip() else {}
        try:
            searched = set(pages.resolve(doc.page_count))
        except OptionError as exc:
            raise OptionError(exc.message, option="pages", hint=exc.hint) from None
        indexes = sorted(searched | set(area_map))
        marks = 0
        for i, index in enumerate(indexes):
            page = doc[index]
            rects = _search_hits(page, phrases, patterns) if index in searched else []
            rects += [(r * MM) * page.derotation_matrix for r in area_map.get(index, [])]
            for rect in rects:
                page.add_redact_annot(rect, fill=(0, 0, 0))
            if rects:
                # Removes the text under the boxes from the content stream, blanks
                # image pixels and drops vector art the boxes touch.
                page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                                      graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,
                                      text=pymupdf.PDF_REDACT_TEXT_REMOVE)
                marks += len(rects)
            progress(i + 1, len(indexes), f"Page {index + 1}: {len(rects)} redacted")
        if marks == 0:
            raise InputError("Nothing to redact: none of the words were found.",
                             hint="Check the spelling, or that the pages have real text "
                                  "(run OCR PDF on scans first).")
        if remove_metadata:
            doc.set_metadata({})
            doc.del_xml_metadata()
        # garbage=4 drops objects nothing refers to any more (old content streams).
        doc.save(tmp, garbage=4, deflate=True, clean=True)
    return output


# ---- sign ----------------------------------------------------------------------------------

SIGN_MARGIN = 15 * MM
SignPosition = Literal["bottom-right", "bottom-left", "bottom-center", "top-right", "top-left",
                       "custom"]


def signature_box(page_rect: pymupdf.Rect, position: str, width: float, height: float,
                  x: float = 0.0, y: float = 0.0) -> pymupdf.Rect:
    """Where the signature goes, in visible page coordinates (points).
    `width`, `height`, `x`, `y` are in points; x/y (top-left) only for "custom"."""
    if position == "custom":
        return pymupdf.Rect(x, y, x + width, y + height)
    vertical, horizontal = position.split("-")
    left = {"left": SIGN_MARGIN, "center": (page_rect.width - width) / 2,
            "right": page_rect.width - SIGN_MARGIN - width}[horizontal]
    top = SIGN_MARGIN if vertical == "top" else page_rect.height - SIGN_MARGIN - height
    return pymupdf.Rect(left, top, left + width, top + height)


@tool(name="Sign PDF", category="Security", inputs="pdf", output="pdf")
def sign(src: Path, output: Path, *,
         signature: Annotated[Path, File(kind="image", help="A picture of your signature "
                                                       "(PNG with a transparent background "
                                                       "looks best)")],
         pages: Annotated[PageSpec, Option(help="Pages to sign, e.g. last, or 1, last")
                          ] = PageSpec.parse("last"),
         position: Annotated[SignPosition, Option(help="Where on the page; custom uses "
                                                       "x and y")] = "bottom-right",
         width: Annotated[float, Number(min=5, max=300, help="Signature width in mm")] = 50.0,
         x: Annotated[float, Number(min=0, max=2000, help="custom: mm from the left edge")
                      ] = 0.0,
         y: Annotated[float, Number(min=0, max=2000, help="custom: mm from the top edge")
                      ] = 0.0,
         progress: ProgressFn | None = None) -> Path:
    """Place your signature image on the pages (a visible signature, not a certificate)."""
    progress = progress or noop_progress
    signature = Path(signature)
    if not signature.is_file():
        raise OptionError(f"Signature image not found: {signature}", option="signature")
    try:
        picture = pymupdf.Pixmap(str(signature))
    except Exception:
        raise OptionError(f"{signature.name} isn't an image PDFDesk can read.",
                          option="signature", hint="Use a PNG or JPG file.") from None
    aspect = picture.height / picture.width
    with open_pdf(src) as doc, safe_output(output) as tmp:
        try:
            chosen = sorted(pages.resolve(doc.page_count))
        except OptionError as exc:
            raise OptionError(exc.message, option="pages", hint=exc.hint) from None
        for i, index in enumerate(chosen):
            page = doc[index]
            box = signature_box(page.rect, position, width * MM, width * MM * aspect,
                                x * MM, y * MM)
            if not page.rect.contains(box):
                raise OptionError(
                    f"The signature doesn't fit on page {index + 1} there "
                    f"({page.rect.width / MM:.0f} × {page.rect.height / MM:.0f} mm).",
                    option="x" if position == "custom" else "width",
                    hint="Make it narrower or move it inside the page.")
            page.insert_image(box * page.derotation_matrix, filename=str(signature),
                              rotate=page.rotation, keep_proportion=True)
            progress(i + 1, len(chosen), f"Signed page {index + 1}")
        doc.save(tmp, garbage=3, deflate=True)
    return output


# ---- compare -------------------------------------------------------------------------------

REMOVED = (0.85, 0.1, 0.1)          # red: words only in the old file
ADDED = (0.1, 0.6, 0.2)             # green: words only in the new file
CHANGED_PIXELS = 0.0005             # share of pixels that must differ to call a page changed
REPORT_MARGIN, REPORT_GAP, REPORT_HEADER = 24, 18, 36


@dataclass
class PageDiff:
    """How one pair of pages differs. `old`/`new` are 0-based page numbers (None:
    the page exists only in the other file); boxes are in visible coordinates."""
    old: int | None
    new: int | None
    removed: list[pymupdf.Rect] = field(default_factory=list)
    added: list[pymupdf.Rect] = field(default_factory=list)
    looks_different: bool = False

    @property
    def differs(self) -> bool:
        return (self.old is None or self.new is None or bool(self.removed or self.added)
                or self.looks_different)

    def describe(self) -> str:
        if self.new is None:
            return f"Page {self.old + 1}: only in the old file"
        if self.old is None:
            return f"Page {self.new + 1}: only in the new file"
        label = (f"Page {self.old + 1}" if self.old == self.new
                 else f"Old page {self.old + 1} / new page {self.new + 1}")
        parts = []
        if self.removed:
            parts.append(f"{len(self.removed)} word{'s' * (len(self.removed) != 1)} removed")
        if self.added:
            parts.append(f"{len(self.added)} word{'s' * (len(self.added) != 1)} added")
        if not parts:
            parts.append("same words, but it looks different (pictures, drawings or layout)"
                         if self.looks_different else "no changes")
        return f"{label}: {', '.join(parts)}"


def _words(page: pymupdf.Page) -> list[tuple[str, pymupdf.Rect]]:
    return [(w[4], pymupdf.Rect(w[:4])) for w in page.get_text("words", sort=True)]


def _looks_different(old: pymupdf.Page, new: pymupdf.Page, dpi: int) -> bool:
    if abs(old.rect.width - new.rect.width) > 1 or abs(old.rect.height - new.rect.height) > 1:
        return True
    a = old.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    b = new.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    if (a.width, a.height) != (b.width, b.height):
        return True
    if a.samples == b.samples:
        return False
    changed = sum(1 for x, y in zip(a.samples, b.samples) if abs(x - y) > 40)
    return changed > CHANGED_PIXELS * len(a.samples)


def compare_pages(old: pymupdf.Page, new: pymupdf.Page, dpi: int = 50) -> PageDiff:
    """Word-level differences between two pages (rotation already removed)."""
    diff = PageDiff(old.number, new.number)
    old_words, new_words = _words(old), _words(new)
    matcher = difflib.SequenceMatcher(None, [w for w, _ in old_words],
                                      [w for w, _ in new_words], autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "equal":
            diff.removed += [box for _, box in old_words[i1:i2]]
            diff.added += [box for _, box in new_words[j1:j2]]
    diff.looks_different = _looks_different(old, new, dpi)
    return diff


def _place(report: pymupdf.Page, area: pymupdf.Rect, doc: pymupdf.Document, index: int,
           boxes: list[pymupdf.Rect], color: tuple[float, float, float], title: str) -> None:
    """Draw page `index` of `doc` into `area` of the report, frame it, mark `boxes`."""
    report.insert_text((area.x0, area.y0 - 10), title, fontsize=10, color=(0.2, 0.2, 0.2))
    page = doc[index]
    scale = min(area.width / page.rect.width, area.height / page.rect.height)
    width, height = page.rect.width * scale, page.rect.height * scale
    x0 = area.x0 + (area.width - width) / 2                 # centred in its column, at the top
    shown = pymupdf.Rect(x0, area.y0, x0 + width, area.y0 + height)
    report.show_pdf_page(shown, doc, index)
    report.draw_rect(shown, color=(0.6, 0.6, 0.6), width=0.5)
    for box in boxes:
        mark = pymupdf.Rect(shown.x0 + box.x0 * scale, shown.y0 + box.y0 * scale,
                            shown.x0 + box.x1 * scale, shown.y0 + box.y1 * scale)
        report.draw_rect(mark + (-1, -1, 1, 1), color=color, fill=color, width=0.8,
                         fill_opacity=0.18)


def _summary_pages(report: pymupdf.Document, old_name: str, new_name: str, old_count: int,
                   new_count: int, diffs: list[PageDiff]) -> None:
    lines = [f"Old: {old_name} ({old_count} page{'s' * (old_count != 1)})",
             f"New: {new_name} ({new_count} page{'s' * (new_count != 1)})", ""]
    changed = [d for d in diffs if d.differs]
    if changed:
        lines.append(f"{len(changed)} page{'s differ' if len(changed) != 1 else ' differs'}. "
                     "Red: only in the old file. Green: only in the new file.")
        lines.append("")
        lines += [d.describe() for d in changed]
    else:
        lines.append("No differences: the files have the same words and look the same.")
    per_page = 46
    for start in range(0, len(lines), per_page):
        page = report.new_page(width=595, height=842)
        y = 72
        if start == 0:
            page.insert_text((60, y), "PDF comparison", fontsize=20)
            y += 34
        for line in lines[start:start + per_page]:
            page.insert_text((60, y), line, fontsize=10.5)
            y += 15


@tool(name="Compare PDFs", category="Security", inputs="pdf{2}", output="pdf")
def compare(srcs: list[Path], output: Path, *,
            dpi: Annotated[int, Number(min=20, max=150, label="DPI",
                                       help="Detail of the picture check that catches "
                                            "changed images and drawings")] = 50,
            progress: ProgressFn | None = None) -> Path:
    """Show what changed between two PDFs: a summary, then each changed page side by side,
    removed words in red and added words in green."""
    progress = progress or noop_progress
    old_path, new_path = srcs
    with open_pdf(old_path) as old, open_pdf(new_path) as new, safe_output(output) as tmp:
        for doc in (old, new):                 # in memory only: the inputs aren't saved
            for page in doc:
                if page.rotation:
                    page.remove_rotation()     # word boxes and drawing in visible coordinates
        pairs = max(old.page_count, new.page_count)
        diffs: list[PageDiff] = []
        for i in range(pairs):
            if i >= new.page_count:
                diffs.append(PageDiff(i, None))
            elif i >= old.page_count:
                diffs.append(PageDiff(None, i))
            else:
                diffs.append(compare_pages(old[i], new[i], dpi))
            progress(i + 1, pairs + 1, f"Compared page {i + 1} of {pairs}")
        with pymupdf.open() as report:
            _summary_pages(report, Path(old_path).name, Path(new_path).name,
                           old.page_count, new.page_count, diffs)
            for diff in (d for d in diffs if d.differs):
                sizes = [doc[n].rect for doc, n in ((old, diff.old), (new, diff.new))
                         if n is not None]
                column = pymupdf.Rect(0, 0, max(r.width for r in sizes),
                                      max(r.height for r in sizes))
                page = report.new_page(width=2 * column.width + REPORT_GAP + 2 * REPORT_MARGIN,
                                       height=column.height + REPORT_HEADER + 2 * REPORT_MARGIN)
                page.insert_text((REPORT_MARGIN, REPORT_MARGIN + 6), diff.describe(),
                                 fontsize=12)
                top = REPORT_MARGIN + REPORT_HEADER
                left = pymupdf.Rect(REPORT_MARGIN, top, REPORT_MARGIN + column.width,
                                    top + column.height)
                right = left + (column.width + REPORT_GAP, 0, column.width + REPORT_GAP, 0)
                if diff.old is not None:
                    _place(page, left, old, diff.old, diff.removed, REMOVED,
                           f"Old: {Path(old_path).name}, page {diff.old + 1}")
                if diff.new is not None:
                    _place(page, right, new, diff.new, diff.added, ADDED,
                           f"New: {Path(new_path).name}, page {diff.new + 1}")
            report.set_metadata({"title": f"Comparison of {Path(old_path).name} and "
                                          f"{Path(new_path).name}", "creator": "PDFDesk"})
            progress(pairs + 1, pairs + 1, "Writing the report")
            report.save(tmp, garbage=3, deflate=True)
    return output
