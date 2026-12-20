# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

PDFDesk: an offline desktop PDF toolkit (merge, split, compress, convert, OCR, sign, redact, …) for Pop!_OS, built with Python + PySide6. **Everything must work with no network access**: no web APIs, no downloads at runtime. `PLAN.md` is the source of truth for scope, phases and the tool list; check its Progress section to see which phase is current, and don't build beyond it unless asked.

## Commands

```bash
source .venv/bin/activate        # venv lives in .venv/ (Python 3.13)
pip install -e ".[dev]"          # editable install + pytest
pytest                           # all tests (exit code 5 = no tests collected yet)
pytest tests/test_organize.py::test_merge -v   # single test
```

The `pdfdesk` CLI entry point (`pdfdesk.cli:main`) is commented out in `pyproject.toml` until `cli.py` exists; enable it then.

External programs used by some tools (installed via apt, not pip): Ghostscript, qpdf, Tesseract/OCRmyPDF, LibreOffice (headless), poppler-utils. Call them with timeouts, and have tests skip (`pytest.importorskip` / `shutil.which`) when one is missing.

## Architecture

**Engine and GUI are strictly separate.**
- `src/pdfdesk/core/`: every tool is a plain function with **no Qt/GUI imports**, runnable from the CLI and testable with pytest. Modules are grouped by category (`organize`, `optimize`, `convert_to`, `convert_from`, `edit`, `security`).
- `core/registry.py`: a `@tool(...)` decorator registers each function with metadata (name, category, input kind, output kind, options). The CLI and the GUI are both **generated from this registry**, so adding a tool should mean writing one decorated function plus tests, with no per-tool GUI code.
- `src/pdfdesk/gui/`: PySide6 only. A generic `tool_page` builds its form from registry metadata; `worker.py` runs each tool in a child process (`core/process.py`; a thread would let PyMuPDF's GIL freeze the window), relayed by a QThread, reporting through the tool's `progress` callback. Tool functions must therefore be importable (no lambdas/closures; GUI test fakes live in `tests/gui/fake_tools.py`).

Tool contract (all tools follow it):
```python
@tool(name="Merge PDF", category="Organize", inputs="pdf+", output="pdf")
def merge(inputs: list[Path], output: Path, *, progress=None) -> Path: ...
```

## Rules

- `core/` must **never** import from `gui/` (or from PySide6). Dependencies point one way only: `gui/` → `core/`.
- Every tool gets at least one pytest test before it counts as done.
- Always use the venv at `.venv/` (`.venv/bin/python`, `.venv/bin/pytest`, `.venv/bin/pip`); never install into system Python.
- Commit after each working step (tests passing), one small commit per step.
- Edit files with the file editing tools, not sed or other shell commands.

## Conventions

- Import PyMuPDF as `import pymupdf`, **not** `import fitz` (deprecated in PyMuPDF 2.x, emits a warning).
- Library roles: PyMuPDF for rendering, editing, text and redaction; pypdf/pikepdf for structure, encryption and repair.
- Tests create their own tiny sample PDFs/images on the fly (fixtures in `tests/conftest.py`); don't commit binary sample files.
- Redaction must truly remove content (PyMuPDF `apply_redactions`), and tests must verify the text is gone, not just covered.
- PyMuPDF and Ghostscript are AGPL; the project is licensed AGPL-3.0-or-later accordingly.
- Scope per session is one tool or one feature; the user is learning Claude Code, so explain commands before running them and show test output as evidence.
