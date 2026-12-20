"""Edit tools: rotate, … (one decorated function each)."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

import pymupdf

from pdfdesk.core.errors import InputError, OptionError
from pdfdesk.core.files import open_pdf, safe_output
from pdfdesk.core.options import Number, Option, Text
from pdfdesk.core.pages import ALL, PageSpec
from pdfdesk.core.progress import ProgressFn, noop_progress
from pdfdesk.core.registry import tool

MM = 72 / 25.4                  # points per millimetre


def _resolve(pages: PageSpec, page_count: int, option: str = "pages") -> list[int]:
    """0-based indexes, with errors pinned to the option's field."""
    try:
        return pages.resolve(page_count)
    except OptionError as exc:
        raise OptionError(exc.message, option=option, hint=exc.hint) from None


# Coordinates: tools work in the page as the reader sees it (`page.rect`, after
# /Rotate), then map to PDF space with `page.derotation_matrix` and draw with
# the page's rotation, so text lands in the right corner and reads upright.


@tool(name="Rotate PDF", category="Edit", inputs="pdf", output="pdf")
def rotate(src: Path, output: Path, *,
           angle: Annotated[int, Number(min=90, max=270, step=90,
                                        help="Degrees clockwise: 90, 180 or 270")] = 90,
           pages: Annotated[PageSpec, Option(help="Pages to rotate, e.g. 1-3, 5")] = ALL,
           progress: ProgressFn | None = None) -> Path:
    """Rotate pages clockwise by 90, 180 or 270 degrees."""
    progress = progress or noop_progress
    with open_pdf(src) as doc, safe_output(output) as tmp:
        try:
            chosen = pages.resolve(doc.page_count)
        except OptionError as exc:
            raise OptionError(exc.message, option="pages", hint=exc.hint) from None
        n = len(chosen)
        for i, index in enumerate(chosen):
            page = doc[index]
            page.set_rotation((page.rotation + angle) % 360)   # adds to any existing rotation
            progress(i + 1, n, f"Rotated page {index + 1} ({i + 1} of {n})")
        doc.save(tmp, garbage=3, deflate=True)
    return output


# ---- page numbers -----------------------------------------------------------------

Position = Literal["bottom-center", "bottom-right", "bottom-left",
                   "top-center", "top-right", "top-left"]
NUMBER_MARGIN = 10 * MM         # from the page edge to the number


def _number_point(rect: pymupdf.Rect, position: str, width: float,
                  font_size: float) -> pymupdf.Point:
    """Baseline start of the text in visible page coordinates."""
    vertical, horizontal = position.split("-")
    x = {"left": NUMBER_MARGIN, "center": (rect.width - width) / 2,
         "right": rect.width - NUMBER_MARGIN - width}[horizontal]
    y = NUMBER_MARGIN + font_size if vertical == "top" else rect.height - NUMBER_MARGIN
    return pymupdf.Point(x, y)


@tool(name="Add Page Numbers", category="Edit", inputs="pdf", output="pdf")
def add_page_numbers(
        src: Path, output: Path, *,
        position: Annotated[Position, Option(help="Where on the page")] = "bottom-center",
        text: Annotated[str, Text(
            placeholder="Page {n} of {total}",
            help="{n} = the number, {total} = the last number")] = "{n}",
        first_number: Annotated[int, Number(min=0, max=100_000,
                                            help="The number on the first numbered page")] = 1,
        pages: Annotated[PageSpec, Option(help="Pages that get a number, e.g. 2- to skip "
                                               "a cover")] = ALL,
        font_size: Annotated[int, Number(min=6, max=72, label="Font size")] = 11,
        progress: ProgressFn | None = None) -> Path:
    """Number the pages, in any corner, with your own wording."""
    progress = progress or noop_progress
    if not text.strip():
        raise OptionError("Enter the text to print, e.g. {n}.", option="text")
    with open_pdf(src) as doc, safe_output(output) as tmp:
        chosen = sorted(_resolve(pages, doc.page_count))
        total = first_number + len(chosen) - 1
        for i, index in enumerate(chosen):
            page = doc[index]
            label = text.replace("{n}", str(first_number + i)).replace("{total}", str(total))
            width = pymupdf.get_text_length(label, fontname="helv", fontsize=font_size)
            point = _number_point(page.rect, position, width, font_size)
            page.insert_text(point * page.derotation_matrix, label, fontname="helv",
                             fontsize=font_size, rotate=page.rotation, color=(0, 0, 0))
            progress(i + 1, len(chosen), f"Numbered page {index + 1}")
        doc.save(tmp, garbage=3, deflate=True)
    return output


# ---- watermark ------------------------------------------------------------------

WATERMARK_COLORS = {"gray": (0.5, 0.5, 0.5), "red": (0.8, 0.1, 0.1),
                    "blue": (0.1, 0.3, 0.8), "black": (0, 0, 0)}


def _room_along(rect: pymupdf.Rect, angle: float) -> float:
    """The longest centred line at `angle` that stays inside 90% of `rect`."""
    cos, sin = abs(math.cos(math.radians(angle))), abs(math.sin(math.radians(angle)))
    limits = [0.9 * rect.width / cos if cos > 1e-6 else math.inf,
              0.9 * rect.height / sin if sin > 1e-6 else math.inf]
    return min(limits)


@tool(name="Add Watermark", category="Edit", inputs="pdf", output="pdf")
def watermark(src: Path, output: Path, *,
              text: Annotated[str, Text(help="The words to stamp across each page")
                              ] = "CONFIDENTIAL",
              font_size: Annotated[int, Number(min=8, max=300, label="Font size",
                                               help="Shrunk if it wouldn't fit")] = 64,
              angle: Annotated[int, Number(min=0, max=359,
                                           help="Degrees, counter-clockwise")] = 45,
              opacity: Annotated[float, Number(min=0.05, max=1.0, step=0.05,
                                               help="0.05 = faint, 1 = solid")] = 0.25,
              color: Literal["gray", "red", "blue", "black"] = "gray",
              pages: Annotated[PageSpec, Option(help="Pages to stamp, e.g. 1-3")] = ALL,
              progress: ProgressFn | None = None) -> Path:
    """Stamp see-through text, such as DRAFT or CONFIDENTIAL, across the pages."""
    progress = progress or noop_progress
    if not text.strip():
        raise OptionError("Enter the watermark text.", option="text")
    font = pymupdf.Font("helv")
    with open_pdf(src) as doc, safe_output(output) as tmp:
        chosen = sorted(_resolve(pages, doc.page_count))
        for i, index in enumerate(chosen):
            page = doc[index]
            rect = page.rect
            size = min(font_size, font_size * _room_along(rect, angle)
                       / font.text_length(text, font_size))
            width = font.text_length(text, size)
            centre = pymupdf.Point(rect.width / 2, rect.height / 2) * page.derotation_matrix
            writer = pymupdf.TextWriter(page.rect, opacity=opacity,
                                        color=WATERMARK_COLORS[color])
            writer.append(centre + (-width / 2, size * 0.35), text, font=font, fontsize=size)
            writer.write_text(page, morph=(centre, pymupdf.Matrix(angle + page.rotation)))
            progress(i + 1, len(chosen), f"Stamped page {index + 1}")
        doc.save(tmp, garbage=3, deflate=True)
    return output


# ---- crop ---------------------------------------------------------------------------

AUTO_CROP_DPI = 50
WHITE_ENOUGH = 245              # 0–255 grey level that counts as blank paper


def _content_box(page: pymupdf.Page) -> pymupdf.Rect | None:
    """The visible area that isn't blank, from a low-resolution greyscale render."""
    scale = AUTO_CROP_DPI / 72
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY,
                          alpha=False)
    to_white = bytes(255 if v >= WHITE_ENOUGH else v for v in range(256))
    rows = [pix.samples[y * pix.stride: y * pix.stride + pix.width].translate(to_white)
            for y in range(pix.height)]
    inked = [y for y, row in enumerate(rows) if row.count(255) != len(row)]
    if not inked:
        return None
    left = min(len(rows[y]) - len(rows[y].lstrip(b"\xff")) for y in inked)
    right = max(len(rows[y].rstrip(b"\xff")) for y in inked)
    return pymupdf.Rect(left, inked[0], right, inked[-1] + 1) / scale


@tool(name="Crop PDF", category="Edit", inputs="pdf", output="pdf")
def crop(src: Path, output: Path, *,
         top: Annotated[float, Number(min=0, max=1000, help="Millimetres to cut")] = 0.0,
         bottom: Annotated[float, Number(min=0, max=1000, help="Millimetres to cut")] = 0.0,
         left: Annotated[float, Number(min=0, max=1000, help="Millimetres to cut")] = 0.0,
         right: Annotated[float, Number(min=0, max=1000, help="Millimetres to cut")] = 0.0,
         auto: Annotated[bool, Option(
             label="Trim blank margins",
             help="Cut away empty space around the content; the four values are then "
                  "space to keep around it")] = False,
         pages: Annotated[PageSpec, Option(help="Pages to crop, e.g. 1-3")] = ALL,
         progress: ProgressFn | None = None) -> Path:
    """Cut away page margins, by measure or by trimming blank space automatically."""
    progress = progress or noop_progress
    with open_pdf(src) as doc, safe_output(output) as tmp:
        chosen = sorted(_resolve(pages, doc.page_count))
        for i, index in enumerate(chosen):
            page = doc[index]
            visible = page.rect
            if auto:
                content = _content_box(page)
                if content is None:                      # a blank page: leave it alone
                    progress(i + 1, len(chosen), f"Page {index + 1} is blank")
                    continue
                box = pymupdf.Rect(content.x0 - left * MM, content.y0 - top * MM,
                                   content.x1 + right * MM, content.y1 + bottom * MM)
                box &= visible                           # padding can't grow the page
            else:
                box = pymupdf.Rect(left * MM, top * MM, visible.width - right * MM,
                                   visible.height - bottom * MM)
            if box.width < 1 or box.height < 1:
                raise OptionError(f"That cuts away all of page {index + 1} "
                                  f"({visible.width / MM:.0f} × {visible.height / MM:.0f} mm).",
                                  hint="Use smaller margins.")
            # Visible coordinates → unrotated, relative to the current crop box.
            unrotated = (box * page.derotation_matrix).normalize()
            dx, dy = page.cropbox.x0, page.cropbox.y0
            absolute = pymupdf.Rect(unrotated.x0 + dx, unrotated.y0 + dy,
                                    unrotated.x1 + dx, unrotated.y1 + dy)
            # Rounding can overshoot a hair. Clamp to the current crop box: it is in the
            # same top-left coordinates (page.mediabox is not, when it doesn't start at 0,0).
            page.set_cropbox(absolute & page.cropbox)
            progress(i + 1, len(chosen), f"Cropped page {index + 1}")
        doc.save(tmp, garbage=3, deflate=True)
    return output


# ---- fill form -------------------------------------------------------------------------------

FIELD_KINDS = {"Text": "text", "CheckBox": "checkbox", "RadioButton": "radio",
               "ComboBox": "choice", "ListBox": "choice", "Button": "button",
               "Signature": "signature"}
YES = {"yes", "y", "true", "on", "1", "x", "checked"}
NO = {"no", "n", "false", "off", "0", "", "unchecked"}


@dataclass
class FormField:
    """One fillable field, as `form_fields` reports it (for the GUI and for errors)."""
    name: str
    kind: str                       # text, checkbox, radio, choice, button, signature
    value: str
    options: list[str]              # choice: its options; radio: its buttons' on-states
    read_only: bool = False


def _choices(widget: pymupdf.Widget) -> list[str]:
    """A choice field's values (an option can be [export value, shown text])."""
    return [c[0] if isinstance(c, (list, tuple)) else c for c in widget.choice_values or []]


def _collect(pages: list[pymupdf.Page]) -> dict[str, list[pymupdf.Widget]]:
    """Field name → its widgets, in page order (a field can have several).
    A widget only weakly refers to its page: the caller must keep `pages` alive
    (a list of the document's pages) while it uses the widgets."""
    fields: dict[str, list[pymupdf.Widget]] = {}
    for page in pages:
        for widget in page.widgets():
            fields.setdefault(widget.field_name, []).append(widget)
    return fields


def _describe(name: str, widgets: list[pymupdf.Widget]) -> FormField:
    first = widgets[0]
    kind = FIELD_KINDS.get(first.field_type_string, "button")
    if kind == "radio":
        options = [w.on_state() for w in widgets if w.on_state() not in (None, False)]
        chosen = [w.on_state() for w in widgets if w.field_value not in ("Off", False, None,
                                                                        "", "None")]
        value = str(chosen[0]) if chosen else ""
    else:
        options = _choices(first) if kind == "choice" else []
        value = first.field_value
        if kind == "checkbox":
            value = "yes" if value not in ("Off", False, None, "") else "no"
        value = "" if value is None else str(value)
    return FormField(name, kind, value, [str(o) for o in options],
                     bool(first.field_flags & pymupdf.PDF_FIELD_IS_READ_ONLY))


def form_fields(path: Path) -> list[FormField]:
    """The PDF's fillable fields, in page order (empty if it has no form)."""
    with open_pdf(path) as doc:
        pages = list(doc)
        return [_describe(name, widgets) for name, widgets in _collect(pages).items()]


def parse_values(text: str) -> dict[str, str]:
    """ "Name = Jane Doe\\nAgree = yes" → {"Name": "Jane Doe", "Agree": "yes"}.
    Only the first "=" splits; a literal \\n in a value is a line break."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        if "=" not in line:
            raise OptionError(f"'{line.strip()}' has no '='.", option="values",
                              hint="Write one field per line: Field name = value")
        name, value = line.split("=", 1)
        if not name.strip():
            raise OptionError(f"'{line.strip()}' has no field name.", option="values")
        values[name.strip()] = value.strip().replace("\\n", "\n")
    return values


def _fill(name: str, widgets: list[pymupdf.Widget], value: str) -> None:
    field = _describe(name, widgets)
    if field.read_only:
        raise OptionError(f"'{name}' is read-only.", option="values")
    if field.kind in ("button", "signature"):
        raise OptionError(f"'{name}' is a {field.kind} field; it can't be filled with a value.",
                          option="values")
    if field.kind == "checkbox":
        if value.lower() not in YES | NO:
            raise OptionError(f"'{name}' is a checkbox: use yes or no, not '{value}'.",
                              option="values")
        for widget in widgets:
            widget.field_value = value.lower() in YES
            widget.update()
        return
    if field.kind == "radio":
        match = [o for o in field.options if o.lower() == value.lower()]
        if not match:
            raise OptionError(f"'{name}' has no choice '{value}'.", option="values",
                              hint=f"Choose one of: {', '.join(field.options)}")
        for widget in widgets:
            if widget.on_state() == match[0]:
                widget.field_value = True        # PyMuPDF turns the others in the group off
                widget.update()
        return
    if field.kind == "choice":
        editable = widgets[0].field_flags & pymupdf.PDF_CH_FIELD_IS_EDIT
        match = [o for o in field.options if o.lower() == value.lower()]
        if not match and not editable:
            raise OptionError(f"'{name}' has no option '{value}'.", option="values",
                              hint=f"Choose one of: {', '.join(field.options)}")
        value = match[0] if match else value
    for widget in widgets:                       # text, or a choice
        widget.field_value = value
        widget.update()


@tool(name="Fill PDF Form", category="Edit", inputs="pdf", output="pdf")
def fill_form(src: Path, output: Path, *,
              values: Annotated[str, Text(multiline=True,
                                          placeholder="Full name = Jane Doe\nAgree = yes",
                                          help="One field per line: Field name = value")],
              flatten: Annotated[bool, Option(help="Make the answers part of the page "
                                                   "(no longer editable)")] = False,
              progress: ProgressFn | None = None) -> Path:
    """Fill in a PDF form's fields: text, checkboxes, lists and radio buttons."""
    progress = progress or noop_progress
    wanted = parse_values(values)
    if not wanted:
        raise OptionError("Enter at least one field and its value.", option="values")
    with open_pdf(src) as doc, safe_output(output) as tmp:
        pages = list(doc)                         # alive while the widgets are used
        fields = _collect(pages)
        if not fields:
            raise InputError(f"{Path(src).name} has no form fields to fill.",
                             hint="Use Edit PDF to add text to a page instead.")
        by_lower = {name.lower(): name for name in fields}
        for i, (name, value) in enumerate(wanted.items()):
            real = name if name in fields else by_lower.get(name.lower())
            if real is None:
                names = list(fields)
                listed = ", ".join(names[:12]) + (", …" if len(names) > 12 else "")
                raise OptionError(f"The form has no field '{name}'.", option="values",
                                  hint=f"Its fields: {listed}")
            _fill(real, fields[real], value)
            progress(i + 1, len(wanted) + 1, f"Filled {real}")
        if flatten:
            doc.bake(annots=False, widgets=True)  # fields become plain page content
        progress(len(wanted) + 1, len(wanted) + 1, "Saving")
        doc.save(tmp, garbage=3, deflate=True)
    return output


# ---- edit PDF ----------------------------------------------------------------------------------

# type → (required keys, optional keys with defaults). Positions and sizes in mm from
# the top-left of the page as the reader sees it; font size and line width in points.
EDIT_SCHEMA: dict[str, tuple[tuple[str, ...], dict[str, object]]] = {
    "text": (("x", "y", "text"), {"size": 12, "color": "black"}),
    "image": (("x", "y", "width", "file"), {"height": None}),
    "rect": (("x", "y", "w", "h"), {"color": "black", "fill": None, "line_width": 1}),
    "line": (("x1", "y1", "x2", "y2"), {"color": "black", "line_width": 1}),
    "whiteout": (("x", "y", "w", "h"), {}),
}
NAMED_COLORS = {"black": "#000000", "white": "#ffffff", "red": "#cc1a1a", "green": "#1a8033",
                "blue": "#1a4dcc", "gray": "#808080", "grey": "#808080", "yellow": "#ffd700"}
_EDIT_HELP = ('A JSON list, e.g. [{"page": 1, "type": "text", "x": 20, "y": 30, '
              '"text": "Hello"}]. Types: text, image, rect, line, whiteout; mm from the '
              "top-left.")


def _color(value: object, where: str) -> tuple[float, float, float]:
    text = NAMED_COLORS.get(str(value).lower(), str(value))
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", text):
        raise OptionError(f"{where}: '{value}' isn't a colour.", option="edits",
                          hint="Use #rrggbb or one of: " + ", ".join(NAMED_COLORS))
    return tuple(int(text[i:i + 2], 16) / 255 for i in (1, 3, 5))


@dataclass
class EditItem:
    """One validated operation; numbers already in points."""
    kind: str
    pages: PageSpec
    values: dict[str, object]
    where: str                      # "Item 2 (text)", for messages


def parse_edits(text: str) -> list[EditItem]:
    """Check the JSON list of edits; every problem names the item it is in."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise OptionError(f"The edits aren't valid JSON: {exc.msg} (line {exc.lineno}, "
                          f"column {exc.colno}).", option="edits", hint=_EDIT_HELP) from None
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list) or not data:
        raise OptionError("Enter at least one edit.", option="edits", hint=_EDIT_HELP)
    items = []
    for n, raw in enumerate(data, start=1):
        where = f"Item {n}"
        if not isinstance(raw, dict):
            raise OptionError(f"{where} isn't an object {{…}}.", option="edits", hint=_EDIT_HELP)
        kind = raw.get("type")
        if kind not in EDIT_SCHEMA:
            raise OptionError(f"{where}: type must be one of {', '.join(EDIT_SCHEMA)}.",
                              option="edits")
        where = f"Item {n} ({kind})"
        required, optional = EDIT_SCHEMA[kind]
        unknown = set(raw) - set(required) - set(optional) - {"type", "page"}
        if unknown:
            raise OptionError(f"{where}: unknown key '{sorted(unknown)[0]}'.", option="edits",
                              hint=f"Keys for {kind}: page, {', '.join(required)}"
                                   + "".join(f", {k}" for k in optional))
        missing = [key for key in required if key not in raw]
        if missing:
            raise OptionError(f"{where}: '{missing[0]}' is missing.", option="edits")
        try:
            pages = PageSpec.parse(str(raw.get("page", 1)))
        except OptionError as exc:
            raise OptionError(f"{where}: {exc.message}", option="edits") from None
        values = {**optional, **{k: v for k, v in raw.items() if k not in ("type", "page")}}
        for key, value in values.items():
            if key in ("text", "file", "color", "fill"):
                continue
            if value is None and key == "height":
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise OptionError(f"{where}: '{key}' must be a number, not {value!r}.",
                                  option="edits")
            if value < 0 or (key in ("w", "h", "width", "height", "size") and value == 0):
                raise OptionError(f"{where}: '{key}' must be more than 0.", option="edits")
            values[key] = value if key in ("size", "line_width") else value * MM
        if kind == "text" and not str(values["text"]).strip():
            raise OptionError(f"{where}: the text is empty.", option="edits")
        for key in ("color", "fill"):
            if values.get(key) is not None:
                values[key] = _color(values[key], where)
        if kind == "image":
            path = Path(str(values["file"])).expanduser()
            if not path.is_file():
                raise OptionError(f"{where}: image not found: {path}", option="edits")
            values["file"] = path
        items.append(EditItem(kind, pages, values, where))
    return items


def _apply_edit(page: pymupdf.Page, item: EditItem) -> None:
    v, derotate = item.values, page.derotation_matrix
    start = pymupdf.Point(v.get("x", v.get("x1", 0)), v.get("y", v.get("y1", 0)))
    if not page.rect.contains(start):
        raise OptionError(f"{item.where} starts outside page {page.number + 1} "
                          f"({page.rect.width / MM:.0f} × {page.rect.height / MM:.0f} mm).",
                          option="edits")
    if item.kind == "text":
        font = pymupdf.Font("helv")
        for n, line in enumerate(str(v["text"]).split("\n")):
            baseline = start + (0, font.ascender * v["size"] + n * 1.2 * v["size"])
            page.insert_text(baseline * derotate, line, fontname="helv", fontsize=v["size"],
                             color=v["color"], rotate=page.rotation)
    elif item.kind == "image":
        try:
            picture = pymupdf.Pixmap(str(v["file"]))
        except Exception:
            raise OptionError(f"{item.where}: {v['file'].name} isn't an image PDFDesk can "
                              "read.", option="edits") from None
        height = v["height"] or v["width"] * picture.height / picture.width
        box = pymupdf.Rect(start, start + (v["width"], height))
        page.insert_image(box * derotate, filename=str(v["file"]), rotate=page.rotation,
                          keep_proportion=v["height"] is None)
    elif item.kind == "line":
        end = pymupdf.Point(v["x2"], v["y2"])
        page.draw_line(start * derotate, end * derotate, color=v["color"],
                       width=v["line_width"])
    else:
        box = pymupdf.Rect(start, start + (v["w"], v["h"]))
        if item.kind == "whiteout":           # hides what's under it; Redact removes it
            page.draw_rect(box * derotate, color=None, fill=(1, 1, 1), width=0)
        else:
            page.draw_rect(box * derotate, color=v["color"], fill=v["fill"],
                           width=v["line_width"])


@tool(name="Edit PDF", category="Edit", inputs="pdf", output="pdf")
def edit_pdf(src: Path, output: Path, *,
             edits: Annotated[str, Text(
                 multiline=True,
                 placeholder='[{"page": 1, "type": "text", "x": 20, "y": 30, "text": "Hello"}]',
                 help="A JSON list of text, image, rect, line and whiteout items, in mm "
                      "from the top-left")],
             progress: ProgressFn | None = None) -> Path:
    """Add text, pictures, boxes, lines and white-out to pages."""
    progress = progress or noop_progress
    items = parse_edits(edits)
    with open_pdf(src) as doc, safe_output(output) as tmp:
        for i, item in enumerate(items):
            try:
                indexes = item.pages.resolve(doc.page_count)
            except OptionError as exc:
                raise OptionError(f"{item.where}: {exc.message}", option="edits") from None
            for index in indexes:
                _apply_edit(doc[index], item)
            progress(i + 1, len(items), f"{item.where} done")
        doc.save(tmp, garbage=3, deflate=True)
    return output
