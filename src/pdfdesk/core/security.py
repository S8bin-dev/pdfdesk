"""Security tools: protect, unlock, … (one decorated function each)."""

from __future__ import annotations

import re
import secrets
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
