# Visual tools design: Phase 6

> Status: **written and approved autonomously 2026-12-20** (the user asked for the plan
> to go into a doc instead of plan mode). Source of truth for Organize, Redact, Sign,
> Compare, Fill Form and Edit PDF. Change this file when the design changes.

## Context
Phases 2–5 left 26 tools, each one decorated function whose CLI and GUI form are generated
from its signature. Phase 6 adds the tools that are naturally *visual*: you look at pages
and point at things. PLAN.md's "done when": **you can sign and redact a real document and
verify redacted text is truly gone.**

## The one big decision: visual editors are front-ends to plain options

**V1.** Every Phase 6 tool is first an ordinary core tool with **text options** (a page
order, search terms, rectangles in millimetres, a JSON list of edits). So:
- it runs from the CLI and from the generic tool page, with no new engine machinery;
- tests drive the core function directly, as for every other tool;
- the GUI adds an optional **visual editor** per tool (thumbnails, a page preview you can
  draw on, a signature pad), which only *writes those option values*. The run itself is
  unchanged: worker process, progress, Cancel, result bar.

Reason: it keeps the registry-generated design (no tool-specific run paths), keeps the CLI
equal to the GUI, and lets the core land and be tested before any GUI work.

**V2. GUI hook:** `gui/visual/__init__.py` holds `VISUAL_EDITORS: dict[tool_id, factory]`.
`ToolPage._build_body` inserts the editor (if any) between Files and Options, calls
`editor.load(path)` when the files change, and the editor calls
`form.widgets[name].set_raw_value(...)`. The generic form stays visible underneath, so the
values are always inspectable and editable by hand. That is the only change to the generic
page; each editor is its own module.

**V3. Shared preview widget:** `gui/visual/page_view.py` renders a page with PyMuPDF
(in the GUI process: rendering one page at screen resolution is ~10 ms) into a `QPixmap`,
maps between widget pixels and page millimetres (visible orientation, like D14), and lets
an editor draw overlays and receive drags. `gui/visual/thumbnails.py` renders small pages
for Organize.

## Tools (core)

| Tool (id) | Category | Inputs → output | Options (all text-friendly) |
|---|---|---|---|
| Organize Pages (`organize`) | Organize | pdf → pdf | `order`: "3, 1, 2@90, 5-7" (page numbers in the new order, `@90/180/270` rotates; pages left out are removed) |
| Redact PDF (`redact`) | Security | pdf → pdf | `search` (phrases, one per line), `regex`, `areas` ("page: x0,y0,x1,y1 mm; …"), `pages`, `remove_metadata` |
| Sign PDF (`sign`) | Security | pdf → pdf | `signature` (image file), `pages` (default `last`), `position` (corners/centre or `custom`), `x`, `y`, `width` (mm) |
| Compare PDFs (`compare`) | Security | pdf{2} → pdf | `dpi` for the visual check. Output: a report PDF |
| Fill PDF Form (`fill-form`) | Edit | pdf → pdf | `values` ("Field = value", one per line), `flatten` |
| Edit PDF (`edit-pdf`) | Edit | pdf → pdf | `edits`: a JSON list of `{"page", "type": text/image/rect/whiteout/line, …}` in mm |

### Decisions per tool
- **V4 Redaction truly removes** (PLAN rule): marks become `add_redact_annot`, then
  `page.apply_redactions(images=PDF_REDACT_IMAGE_PIXELS, graphics=PDF_REDACT_LINE_ART_IF_TOUCHED)`
  deletes the text under the box from the content stream, blanks image pixels and removes
  touched vector art. Then `doc.scrub()`-style cleanup: metadata (title, author, XMP) is
  cleared when `remove_metadata` (default on), and the file is saved with `garbage=4` so
  orphaned objects holding the old text are dropped. Tests prove the words are gone from
  extracted text **and** from every decompressed stream in the saved file. Search is
  case-insensitive (PyMuPDF `search_for`); `regex` matches per text line and each match is
  located with `search_for`. No match at all → `InputError` (redacting nothing is surely a
  mistake), unless areas were given.
- **V5 Sign stamps an image** (no cryptographic signature: pyHanko and certificates are out
  of scope, noted in PLAN). The GUI makes the image: draw with the mouse, type a name
  (rendered in an italic font), or pick a file; all three end up as a PNG passed as
  `signature`. The image keeps its aspect ratio; `width` sets its size. `custom` uses `x`, `y`
  (top-left, mm from the visible page's top-left), which the GUI fills by dragging.
- **V6 Organize syntax** is its own small grammar (not `PageSpec`, which drops duplicates and
  has no rotation): items `N`, `N-M`, `N@deg`, `N-M@deg`; duplicates are allowed (a page can
  appear twice); at least one page. The thumbnail editor writes this string.
- **V7 Compare** writes a report PDF: page 1 is a summary (pages added/removed, per-page
  counts of changed words, pages that look different); then one landscape page per page
  pair, old on the left and new on the right, with removed words boxed in red on the left
  and added words boxed in green on the right (word-level `difflib`). A page whose words
  match but whose rendering differs (images, drawings) is flagged "looks different", from a
  low-resolution pixel comparison.
- **V8 Fill Form** sets AcroForm widgets by field name: text fields take the text,
  checkboxes take yes/no/true/false/on/off/1/0, choice fields must use one of their
  options, radio buttons take the on-state name. Unknown names → `OptionError` listing the
  real ones. `flatten` bakes the values into the page (no longer editable). A PDF without
  form fields → `InputError`. A helper `form_fields(path)` lists fields (name, kind,
  value, options) for the GUI editor and for `pdfdesk fill-form --help`-style discovery.
- **V9 Edit PDF** applies a JSON list of operations in mm, visible coordinates:
  `text` (x, y, text, size, color), `image` (x, y, width, file), `rect` (x, y, w, h,
  color, fill), `line` (x1, y1, x2, y2, color, width), `whiteout` (x, y, w, h: a white
  filled rectangle *over* the content; it hides, it does not remove: Redact removes).
  Bad JSON or a bad operation → `OptionError` naming the item.

## GUI editors (after all the core tools)
In order of value: **Organize** (thumbnail grid: drag to reorder, rotate, delete),
**Redact** (preview: drag boxes, see search hits), **Sign** (signature pad + drag to place),
**Fill Form** (one input per field, built from `form_fields`), **Edit PDF** (click to
place text, drag rectangles). **Compare** needs no editor: its output is the visual report.

## Steps (each one commit, full suite green)
1. This doc. 2. Core `redact` + tests. 3. `sign`. 4. `organize`. 5. `compare`.
6. `fill-form`. 7. `edit-pdf`. 8. GUI hook + `page_view` + Organize editor.
9. Redact editor. 10. Sign editor. 11. Fill Form editor. 12. Edit PDF editor.
Each GUI step gets pytest-qt tests (the editor writes the right option string) and a
screenshot review in both themes.
