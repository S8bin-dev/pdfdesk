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

## What was built (core, 2026-12-20) and decisions made while building
All six core tools exist with CLI + generic GUI pages + tests (813 tests pass at the end
of the core steps). Changes to, or details beyond, the plan above:
- **V10 Redact** search uses `page.search_for` (case-insensitive, spans line breaks);
  patterns match per text line and each match is located with `search_for` inside that
  line's box. Areas use the page syntax: `"2-3: 10,20,80,30"`. Tests check the words are
  absent from extracted text, every decompressed stream, every object and the raw bytes.
  `PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED` (the plan's constant name was wrong).
- **V11 Sign** default `pages` is `last`; a placement that leaves the page is refused (the
  error names x when custom, width otherwise). Image upright on rotated pages via
  `insert_image(rotate=page.rotation)`, verified by colour halves in a test.
- **V12 Organize** syntax also accepts `last` and backward ranges (`7-5`); pages are copied
  one by one with `insert_pdf` (not `doc.select`) so a repeated page is a real copy that
  can turn on its own. Links and annotations are kept.
- **V13 Compare** pairs pages by number (simple and predictable; an inserted page shows up
  as "every later page changed", which the summary makes obvious). Only changed pages get
  a side-by-side page. Rotation is removed in memory (`page.remove_rotation()`) because
  `show_pdf_page` doesn't honour a source page's /Rotate. Picture check: 50 dpi greyscale,
  a page "looks different" when > 0.05 % of pixels differ by > 40 levels.
- **V14 Fill Form**: names and options match in any case; editable combo boxes accept free
  text; a literal `\n` in a value is a line break; only the first `=` splits. PyMuPDF
  widgets hold only a *weak* reference to their page, so the page objects are kept in a
  list while widgets are in use (otherwise "Annot is not bound to a page").
- **V15 Edit PDF**: a single JSON object is accepted as a one-item list; `page` takes the
  page syntax (`"1-2"`); unknown keys are errors (catches typos like `colour`); text `y` is
  the top of the first line (baseline = y + ascender × size), lines 1.2 × size apart;
  colours `#rrggbb` or a few names. Items starting off the page are refused.

## What was built (GUI editors) and decisions
- **V16 Hook**: `gui/visual/__init__.py` maps tool id → `"module:Class"` (imported only
  when that page opens). `ToolPage._build_body` inserts the editor as its own section
  ("Pages", "Form fields", "Signature") between Files and Options and calls
  `editor.load(paths)` whenever the files change. Editors write with `set_raw_value`, so
  their values are validated exactly like typed ones.
- **V17 Organize editor**: a `QListWidget` in icon mode with internal drag-and-drop;
  Turn left / Turn right / Remove act on the selection; Start over reloads. The order is
  written compactly (`order_text`: runs become ranges, also backwards). Sync is one way:
  typing in the Order field doesn't move the thumbnails, and loading a file resets the
  order. Thumbnails are rendered in the GUI process when the file is added (fine for
  ordinary files; a PDF with hundreds of pages will take a few seconds).
- **V18 Fill Form editor**: one input per field from `core.edit.form_fields` (text →
  line edit, checkbox, choice/radio → drop-down); only fields whose value *changed* are
  written, so untouched fields keep what the PDF has. Read-only, button and signature
  fields are shown as labels.
- **V19 Sign editor**: Draw (mouse pad, exported 3× and cropped to the ink) or Type (the
  name in Z003 / URW Chancery / an italic serif, whichever is installed). The PNG goes to
  `<temp>/pdfdesk-signatures/` and is not deleted afterwards (the user may reuse it; the OS
  clears the temp folder).
- **V20 Page preview** (`gui/visual/page_view.py`): one page at a time (Previous / Next),
  rendered as the reader sees it, 460 px wide; a drag reports a box and a press-release
  under 4 px reports a click, both in mm from the visible top-left, so the values go
  straight into the options. A screen pixel is ~0.4 mm, so dragged values are rounded to
  0.1 mm.
- **V21 Redact editor**: dragged boxes are appended to `areas`; the preview re-reads
  `areas`, `search` and `regex` on every form change, so typed values show too (areas
  filled dark, search hits outlined red, on the page showing only). Undo last box / Clear.
- **V22 Edit PDF editor**: a mode (Text / White-out / Box): in Text mode a click places
  the typed text, otherwise a drag draws. Items are appended to the `edits` JSON one per
  line; if the field holds text that isn't a JSON list it is never overwritten (the hint
  says to fix it). The preview draws every item, typed ones included.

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
