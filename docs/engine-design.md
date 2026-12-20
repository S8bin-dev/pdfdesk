# Engine design: registry, options, CLI, errors, progress, fixtures

> Status: **approved 2026-12-18** (Phase 1). Source of truth for how every tool in `core/` is written. Change this file when the design changes.

## Context
Phase 0 is done: the repo has an empty `src/pdfdesk/{core,gui}` package, a venv with PyMuPDF 2.3, pypdf 7.4, pikepdf 10.18, PySide6 6.12 and pytest 9.2. There's no `tests/` folder yet, and the `pdfdesk` script entry is commented out. Before any tool gets written, we need a contract that all ~35 tools will follow, so that **the CLI (Phase 2) and the GUI (Phase 3) can be generated from metadata** and adding a tool means "one decorated function + tests".

Building it (registry, runner, CLI, conftest) is step 1 of Phase 2, before `merge` (see decision D9).

---

## 1. Module layout (all in `src/pdfdesk/core/`, no Qt imports)

| File | Holds |
|---|---|
| `registry.py` | `FileSpec`, `ToolSpec`, `@tool`, `get_tool`, `all_tools`, `load_tools` |
| `options.py` | Option metadata markers (`Number`, `Text`, …) + `OptionSpec` |
| `pages.py` | `PageSpec`: page-range parsing |
| `errors.py` | Exception hierarchy |
| `progress.py` | `ProgressFn` type, `noop_progress` |
| `files.py` | `safe_output`, `safe_output_dir`, `open_pdf` |
| `runner.py` | `run_tool`: the one entry point CLI and GUI both call (validation, defaults, output safety) |
| `external.py` | `require_program`, `run_external`: designed now, **built in Phase 4** with Compress |
| `organize.py`, … | The tools themselves |

Outside core: `src/pdfdesk/cli.py`, `src/pdfdesk/__main__.py` (`python -m pdfdesk`).

---

## 2. Registry and the `@tool` decorator

```python
# registry.py
CATEGORIES = ("Organize", "Optimize", "Convert to PDF", "Convert from PDF", "Edit", "Security")

@dataclass(frozen=True)
class FileSpec:                 # parsed from "pdf", "pdf+", "pdf{2}", "pdf{2,}", "image{1,3}"
    kind: str                   # key into KINDS
    min: int
    max: int | None             # None = unlimited
    @classmethod
    def parse(cls, text: str) -> "FileSpec": ...
    @property
    def multiple(self) -> bool: ...
    def extensions(self) -> tuple[str, ...]: ...   # used for validation + GUI file-dialog filters

KINDS = {"pdf": (".pdf",), "image": (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"),
         "word": (".doc", ".docx", ".odt", ".rtf"), "powerpoint": (...), "excel": (...),
         "html": (".html", ".htm"), ...}   # grows as tools need it

@dataclass(frozen=True)
class ToolSpec:
    id: str                     # "merge", "remove-pages": CLI subcommand and GUI key
    name: str                   # "Merge PDF": GUI card title
    category: str
    description: str            # first line of the docstring: home card + CLI help
    inputs: FileSpec
    output: FileSpec            # "pdf" = one file; "pdf+" / "image+" = output is a folder
    options: tuple[OptionSpec, ...]   # built from the function signature (section 3)
    func: Callable[..., Path | list[Path]]

def tool(*, name: str, category: str, inputs: str, output: str,
         id: str | None = None) -> Callable[[F], F]: ...
def get_tool(tool_id: str) -> ToolSpec: ...          # KeyError → InputError("Unknown tool …")
def all_tools() -> list[ToolSpec]: ...               # ordered by CATEGORIES, then name
def tools_by_category() -> dict[str, list[ToolSpec]]: ...
def load_tools() -> None: ...                        # imports TOOL_MODULES (explicit list); idempotent
```

**File-count syntax** (`FileSpec.parse`): a kind from `KINDS`, then an optional count.

| Spec | Means | Example |
|---|---|---|
| `pdf` | exactly 1 | split, rotate |
| `pdf+` | 1 or more | |
| `pdf{2}` | exactly 2 | compare |
| `pdf{2,}` | 2 or more | merge (one file: nothing to merge) |
| `image{1,3}` | 1 to 3 | |

The runner refuses a wrong count before the tool runs ("Merge PDF needs at least 2 PDF files, got 1."). For `output`, any spec that allows more than one file means the output is a folder.

**Rules the decorator enforces at import time** (a mistake fails immediately, not when a user clicks Run):
- signature is `(src, output, *, <options…>, progress=None)`. `src` is passed positionally: a `Path` if `inputs` allows exactly one file, a `list[Path]` otherwise.
- every option is keyword-only and has a type hint the option table supports (section 3).
- `category` is in `CATEGORIES`; `id` (default: function name, `_` → `-`) is unique.
- it **returns the function unchanged**, so tests call `merge([...], out)` directly.

```python
# organize.py (shape only)
@tool(name="Merge PDF", category="Organize", inputs="pdf{2,}", output="pdf")   # one file: nothing to merge
def merge(srcs: list[Path], output: Path, *, progress: ProgressFn | None = None) -> Path:
    """Combine several PDFs into one, in the order given."""

@tool(name="Split PDF", category="Organize", inputs="pdf", output="pdf+")
def split(src: Path, output: Path, *, every: Annotated[int, Number(min=1)] = 1,
          progress: ProgressFn | None = None) -> list[Path]:
    """Split a PDF into several files."""
```

---

## 3. Options: the type hint picks the widget

Plain Python type hints do most of the work; `Annotated[...]` only adds a label, help text or limits. One table drives both front-ends:

| Signature | CLI (argparse) | GUI widget (Phase 3) |
|---|---|---|
| `flatten: bool = False` | `--flatten / --no-flatten` | QCheckBox |
| `level: Literal["low","recommended","extreme"] = "recommended"` | `--level {low,recommended,extreme}` | QComboBox |
| `angle: Annotated[int, Number(min=0, max=270, step=90)] = 90` | `--angle 90` (range-checked) | QSpinBox |
| `opacity: Annotated[float, Number(min=0, max=1)] = 0.3` | `--opacity 0.3` | QDoubleSpinBox |
| `text: str` (no default = **required**) | `--text TEXT` (required) | QLineEdit; Run disabled until filled |
| `password: Annotated[str, Text(secret=True)]` | `--password`, else prompt with `getpass` (keeps it out of shell history) | QLineEdit, password echo |
| `pages: PageSpec = ALL` | `--pages 1-3,5` | QLineEdit + validator (Phase 6: thumbnail picker) |
| `image: Annotated[Path, File("image")]` | `--image logo.png` | file chooser: **added when Watermark needs it** |

```python
# options.py
@dataclass(frozen=True)
class Option:                       # base marker inside Annotated[...]
    label: str | None = None        # default: "odd_only" → "Odd only"
    help: str = ""                  # CLI --help and GUI tooltip
class Number(Option): min: float | None = None; max: float | None = None; step: float | None = None
class Text(Option):   secret: bool = False; multiline: bool = False; placeholder: str = ""
class File(Option):   kind: str = "pdf"

@dataclass(frozen=True)
class OptionSpec:                   # what ToolSpec stores, one per option
    name: str                       # "odd_only"
    py_type: type                   # bool | int | float | str | PageSpec | Path
    default: Any                    # REQUIRED sentinel if none
    choices: tuple[str, ...] | None # from Literal[...]
    meta: Option
    @property
    def cli_flag(self) -> str: ...            # "--odd-only"
    @property
    def required(self) -> bool: ...
    def convert(self, raw: Any) -> Any: ...   # "90" → 90, "1-3" → PageSpec; raises OptionError
```

### Page ranges (`pages.py`)
User-facing pages are **1-based**; code inside is **0-based**.

```python
@dataclass(frozen=True)
class PageSpec:
    text: str                                     # "1-3, 5, 8-"
    @classmethod
    def parse(cls, text: str) -> "PageSpec": ...  # syntax only (page count not known yet): OptionError
    def resolve(self, page_count: int) -> list[int]: ...  # 0-based, user's order, duplicates dropped
ALL = PageSpec("all")
```
Syntax: `5`, `1-3`, `8-` (to the end), `last`, `all`, `odd`, `even`, comma-separated, spaces ignored. `5-2` (backwards) and pages past the end are `OptionError` with a clear message ("Page 10 doesn't exist, the PDF has 3 pages").

---

## 4. Errors

```python
# errors.py: every message is written for the end user, shown as-is in CLI and GUI
class PdfDeskError(Exception):
    def __init__(self, message: str, *, hint: str | None = None): ...
class InputError(PdfDeskError): ...          # missing file, wrong type, not really a PDF, wrong count, corrupt
class PasswordRequired(InputError): ...      # encrypted input
class OptionError(PdfDeskError): ...         # .option: name of the bad option
class OutputError(PdfDeskError): ...         # output exists, same as an input, folder missing
class MissingDependency(PdfDeskError): ...   # .program; hint="sudo apt install ghostscript"
class ExternalToolError(PdfDeskError): ...   # .program, .returncode, .stderr_tail
class ToolCancelled(PdfDeskError): ...
```
**Rule:** a tool raises a `PdfDeskError` for anything the *user* can fix. Any other exception is a bug: the CLI prints "Unexpected error" (traceback with `--debug`), the GUI shows a details box.

**Output safety** (`files.py`): tools write through `with safe_output(output) as tmp:` (a temp file in the same folder, renamed on success, deleted on error or cancel) and `safe_output_dir(...)` for folder outputs. So a failed or cancelled run never leaves a half-written file and never touches the input. `open_pdf(path) -> pymupdf.Document` wraps opening and turns failures into `InputError` / `PasswordRequired`.

---

## 5. Progress and cancellation

```python
# progress.py
ProgressFn = Callable[[int, int, str], None]   # (done, total, message); total == 0 → "busy", no %
def noop_progress(done: int, total: int, message: str = "") -> None: ...
```
- Tools start with `progress = progress or noop_progress` and call it at least once per page or file: `progress(i + 1, n, f"Page {i + 1} of {n}")`.
- **Cancel = the callback raises `ToolCancelled`.** The GUI worker's callback checks a "cancel requested" flag and raises; the exception unwinds through `safe_output`, which deletes the temp file. Tools need no extra parameter.
- `run_external(cmd, *, timeout, progress, message)` (Phase 4) waits on the subprocess in 0.25 s steps and calls `progress(0, 0, message)` each step, so Cancel also kills Ghostscript/LibreOffice. Always a list of arguments, never `shell=True`.

---

## 6. Runner: shared by CLI and GUI

```python
# runner.py
@dataclass
class ToolResult:
    outputs: list[Path]     # always a list, even for single-file tools
    seconds: float

def check_inputs(spec: ToolSpec, inputs: list[Path]) -> None: ...   # count, exists, extension, "%PDF-" sniff
def default_output(spec: ToolSpec, inputs: list[Path]) -> Path: ... # report.pdf → report-compress.pdf, report-split/; adds " (2)" on clash
def check_output(spec, inputs, output: Path, *, overwrite: bool) -> None: ...  # ≠ input, parent exists, exists → OutputError unless overwrite
def coerce_options(spec: ToolSpec, raw: Mapping[str, Any]) -> dict[str, Any]: ...  # convert, range/choice check, defaults, unknown names
def run_tool(spec: ToolSpec, inputs: list[Path], output: Path | None = None,
             options: Mapping[str, Any] | None = None, *,
             progress: ProgressFn | None = None, overwrite: bool = False) -> ToolResult: ...
```

---

## 7. CLI generated from the registry (`cli.py`, argparse)

```python
def build_parser(tools: Iterable[ToolSpec]) -> argparse.ArgumentParser: ...
def add_tool_command(subparsers, spec: ToolSpec) -> None: ...   # inputs (nargs from FileSpec), -o, --force, options
def add_option_argument(parser, opt: OptionSpec) -> None: ...   # the table in section 3
def cli_progress(done: int, total: int, message: str) -> None: ...  # one-line bar on stderr, only if it's a terminal
def main(argv: list[str] | None = None) -> int: ...
```

```text
$ pdfdesk list                                    # tools grouped by category
$ pdfdesk merge a.pdf b.pdf -o out.pdf
$ pdfdesk rotate scan.pdf --angle 90 --pages 2-4  # no -o → scan-rotate.pdf next to the input
$ pdfdesk protect secret.pdf                      # prompts for the password
$ pdfdesk merge --help                            # generated from docstring + option help
```
Global flags: `--version`, `--debug`, `--quiet`. Per tool: `-o/--output`, `--force` (overwrite).
Exit codes: `0` ok · `1` user-fixable error (message + hint on stderr) · `2` usage error (argparse) · `3` internal bug · `130` Ctrl+C.
`pyproject.toml`: uncomment `pdfdesk = "pdfdesk.cli:main"`.

---

## 8. Test fixtures (`tests/conftest.py`, `tests/helpers.py`)
No binary files are committed; everything is made with PyMuPDF (no Pillow dependency needed).

```python
# conftest.py
@pytest.fixture
def make_pdf(tmp_path) -> Callable[..., Path]:
    def _make(name="sample.pdf", pages=3, *, text="Page {n}", size=(595, 842),
              password: str | None = None) -> Path: ...
@pytest.fixture
def sample_pdf(make_pdf) -> Path: ...           # 3 pages reading "Page 1", "Page 2", "Page 3"
@pytest.fixture
def make_image(tmp_path) -> Callable[..., Path]:
    def _make(name="image.png", size=(120, 80), color=(255, 0, 0)) -> Path: ...  # .png/.jpg by suffix, via pymupdf.Pixmap
@pytest.fixture
def progress_log() -> "ProgressRecorder": ...   # callable; .calls; .assert_sane() (done ≤ total, ends at total)
@pytest.fixture
def cancel_after() -> Callable[[int], ProgressFn]: ...   # callback that raises ToolCancelled on call n
@pytest.fixture
def clean_registry(monkeypatch) -> None: ...    # empty registry for decorator tests, restored afterwards

# helpers.py (tests/__init__.py makes `from tests.helpers import …` work)
def page_texts(path: Path) -> list[str]: ...    # how tests check page order: ["Page 2", "Page 1"]
def page_rotations(path: Path) -> list[int]: ...
def requires_program(name: str) -> pytest.MarkDecorator: ...  # skipif shutil.which(name) is None
```

Engine tests (written alongside the code in Phase 2 step 1):
- `test_pages.py`: table-driven parse/resolve, including the error cases.
- `test_registry.py`: a dummy tool produces the right `ToolSpec`; bad signatures and duplicate ids fail at decoration; `FileSpec.parse`.
- `test_runner.py`: wrong count or kind, a fake `.pdf` that isn't one, output == input refused, a cancelled run leaves no file.
- `test_cli.py`: parser built from a dummy tool, `main([...])` exit codes, `pdfdesk list`.

---

## 9. Execution steps
1. **(Phase 1, now)** Write this design to `docs/engine-design.md`, tick Phase 1 in `PLAN.md`, commit.
2. **(Phase 2 start)** Build `errors`, `pages`, `options`, `registry`, `progress`, `files`, `runner`, `cli`, `__main__`, conftest + helpers + engine tests. One commit per module group, with tests passing.
3. Then `merge` as the first real tool through the whole stack.

## Verification
- Step 1: `git show --stat HEAD` shows `docs/engine-design.md` and `PLAN.md`.
- Step 2: `.venv/bin/pytest -v` is all green (output shown); `.venv/bin/pip install -e ".[dev]"` then `pdfdesk --help` and `pdfdesk list` run (empty list is fine); `grep -r "PySide6\|pdfdesk.gui" src/pdfdesk/core` finds nothing.
- Step 3: `pdfdesk merge a.pdf b.pdf -o out.pdf` and `page_texts(out)` show the pages in order.

---

## Decisions (approved 2026-12-18)
- **D1 Option style:** type hints + `Annotated` in the function signature (single source of truth), not an `options=[...]` list in the decorator.
- **D2 CLI library:** `argparse` (stdlib, no extra dependency).
- **D3 `-o` is optional:** when it's left out, the name is derived (`report.pdf` → `report-compress.pdf`) by `runner.default_output`, which the GUI also uses.
- **D4 Existing output:** refused unless `--force`; the GUI asks the user to confirm.
- **D5 Encrypted inputs:** for now, raise `PasswordRequired` with a hint to use Unlock; there's no global `--password`.
- **D6 Cancellation:** the progress callback raises `ToolCancelled`; tools have no separate cancel parameter.
- **D7 Page syntax:** 1-based; `5`, `1-3`, `8-`, `last`, `all`, `odd`, `even`, comma-separated; backwards ranges are an error.
- **D8 Multi-file outputs** (split, PDF → images): a folder of numbered files (`report-001.pdf`, …), not a zip.
- **D9 Timing:** Phase 1 ends with this document committed; the engine code is the first step of Phase 2.

---

## Phase 4: external programs, `/newtool`, seven tools (built 2026-12-20, autonomously)

### What exists
| File | Contents |
|---|---|
| `core/external.py` | `require_program(name)` → path or `MissingDependency` (hint: the `apt install` line from `PROGRAMS`). `run_external(cmd, *, timeout, progress, message, ok_codes, env, cwd)` → `ExternalResult(returncode, stdout, stderr)`. No shell; output to temp files (a chatty program can't fill a pipe); polls every 0.25 s calling `progress(0, 0, message)`; on `ToolCancelled` or timeout kills the **process group** (`start_new_session=True`), so helpers a program starts die too; a bad exit code → `ExternalToolError` with the last 15 lines of stderr |
| `scripts/newtool.py` | `scaffold(name, module, inputs, output, tool_id)`: appends a working stub (copies the PDF, reports progress) to `core/<module>.py` (creating it with imports), adds the module to `TOOL_MODULES`, appends starter tests (registered, writes output, cancel leaves nothing, runner, CLI). Single-input tools only |
| `.claude/skills/newtool/SKILL.md` | `/newtool "Name" <module> …`: read the contract → scaffold → starter tests → real body → behaviour tests → full suite → PLAN + commit |
| `core/optimize.py` | `compress(level)`, `repair` |
| `core/security.py` | `protect(password, allow_printing, allow_copying)`, `unlock(password)` |
| `core/edit.py` | `add_page_numbers(position, text, first_number, pages, font_size)`, `watermark(text, font_size, angle, opacity, color, pages)`, `crop(top, bottom, left, right, auto, pages)`; shared `_resolve`, `MM` |

### Decisions (made without the user, with reasons)
- **D10 Compress = Ghostscript presets.** low/recommended/extreme → `/printer` (300 dpi) / `/ebook` (150 dpi) / `/screen` (72 dpi). Reason: well-tested, one flag each. If the result isn't smaller, the original bytes are kept (a "compressed" file must never grow).
- **D11 Repair = pikepdf first, MuPDF second.** qpdf rebuilds broken xref tables; MuPDF's repair heuristics differ, so it gets a second try. No external program needed (qpdf the CLI isn't used). Encrypted input → `PasswordRequired`.
- **D12 Protect = AES-256 (R6), random owner password.** One password for the user; the owner password is a random token so the print/copy permissions actually bind (if owner = user, anyone with the password has full rights). Unlock with the user password removes everything.
- **D13 Unlock takes an optional password**: restrictions-only PDFs open without one. A wrong or missing password is an `OptionError` on the `password` field (the GUI shows it inline); an unencrypted input is an `InputError` ("nothing to unlock"), not a silent copy.
- **D14 Visible coordinates.** Page numbers, watermark and crop measure in `page.rect` (the page as the reader sees it, after /Rotate) and convert with `page.derotation_matrix`; text is drawn with `rotate=page.rotation` / `morph=Matrix(angle + page.rotation)`. Reason: "bottom", "top margin" and "45°" must mean what the user sees.
- **D15 Page numbers:** `{n}` and `{total}` are replaced with `str.replace`, not `str.format` (braces typed by the user can't crash it); `{total}` is the last number printed, so "Page {n} of {total}" stays right when the cover is skipped (`pages="2-"`).
- **D16 Watermark is text only**, drawn over the content with transparency (`TextWriter(opacity=…)`), shrunk to fit along its angle. Reason: an image watermark needs an *optional* file option, which the option table doesn't have; image stamping comes with Sign (Phase 6).
- **D17 Crop units are millimetres**; "Trim blank margins" renders the page at 50 dpi in grey and keeps the non-white box (anything ≥ 245 counts as paper), then the four values become padding. Reason: vector bounding boxes include invisible white fills; a render sees what the reader sees. Blank pages are left alone. Crop boxes are clamped to the media box (float rounding).

---

## Phase 5: conversions + OCR (built 2026-12-20, autonomously)

### What exists
| Tool (id) | Module | Engine |
|---|---|---|
| Word / PowerPoint / Excel to PDF (`word-to-pdf`, …) | `convert_to.py` | `office_to_pdf`: `soffice --headless --convert-to pdf` via `run_external`, a throwaway profile per run |
| HTML to PDF (`html-to-pdf`) | `convert_to.py` | `pymupdf.Story` + `DocumentWriter`; paper A4/Letter, margin mm |
| PDF to Markdown (`pdf-to-markdown`) | `convert_from.py` | `pymupdf4llm.to_markdown`, one page at a time, `use_ocr=False` |
| PDF to PDF/A (`pdf-to-pdfa`, option `standard` 1b/2b/3b) | `convert_from.py` | Ghostscript `-dPDFA=n` + a generated `PDFA_def.ps` with an sRGB ICC profile |
| PDF to Excel (`pdf-to-excel`) | `convert_from.py` | `page.find_tables()` + openpyxl |
| PDF to PowerPoint (`pdf-to-powerpoint`) | `convert_from.py` | python-pptx: page pictures, text in the notes |
| PDF to Word (`pdf-to-word`) | `convert_from.py` | pdf2docx |
| OCR PDF (`ocr`) | `optimize.py` | `ocrmypdf` via `run_external` |

New output kinds `docx`, `pptx`, `xlsx`, `markdown` (one extension each) and `KIND_NOUNS` ("1 Word file").
New dependencies (venv): `pymupdf4llm`, `pdf2docx`, `python-pptx`, `openpyxl`.
A read-only reviewer agent lives in `.claude/agents/pdfdesk-reviewer.md`.

### Decisions (made without the user, with reasons)
- **D18 Office → PDF = LibreOffice headless, one tool per kind**, as PLAN lists. Each run uses `-env:UserInstallation=<temp dir>`: a LibreOffice window the user has open would otherwise swallow the request (or a stale lock would block it). Output is checked to exist; LibreOffice exits 0 even when it converts nothing.
- **D19 HTML → PDF = PyMuPDF `Story`**, not Qt WebEngine (`core/` may not import Qt) and not LibreOffice (poor HTML import). Handles ordinary HTML/CSS and images next to the file; no JavaScript. Bytes are decoded as UTF-8 with replacement.
- **D20 Output kinds are exact** (`docx`, not `word`): a tool's default output name takes the kind's first extension, and pdf2docx writes .docx whatever the name says.
- **D21 PDF → Markdown never OCRs**: pymupdf4llm would silently run Tesseract (slow, surprising); scans go through OCR PDF first. Images are left out (a Markdown file plus an image folder is a different output shape).
- **D22 PDF/A needs an output intent**: plain `-dPDFA=2` marks the file as PDF/A but adds no OutputIntent, so it isn't valid PDF/A. `PDFA_def.ps` adds an sRGB one, from the system ICC profile or, if none, one made by Pillow. `-dPDFACompatibilityPolicy=1` drops features PDF/A forbids instead of failing. The option is `standard` because `version` is reserved (it's a CLI flag).
- **D23 PDF → Excel: one sheet per table**, named "Page N table M"; a cell that is plainly a number becomes a number (thousands commas removed), but leading zeros ("007") stay text. No tables → `InputError` with a hint (OCR for scans), not an empty workbook.
- **D24 PDF → PowerPoint = pictures**: one slide per page, the slide sized like the first page, the page's text in the slide notes (searchable, copyable). Rebuilding editable slides from PDF drawing commands isn't reliable.
- **D25 PDF → Word = pdf2docx**, which has no progress callback and catches `Exception` per page: its root-logger lines "(i/n) Page p" are routed (temporarily, and only to our handler) into progress, and Cancel raises a private `BaseException` from the handler that pdf2docx can't swallow. Its `import fitz` FutureWarning is silenced at import.
- **D26 OCR = OCRmyPDF** with `--output-type pdf` (fast; PDF/A has its own tool), modes skip-text / redo / force, optional deskew and rotate. Languages are checked against `tesseract --list-langs` before starting; a missing one names the apt package. Timeout: 120 s + 60 s per page.
