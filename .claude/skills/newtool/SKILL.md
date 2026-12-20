---
name: newtool
description: Scaffold and build a new PDFDesk tool (decorated core function + registry entry + tests), e.g. /newtool "Compress PDF" optimize --levels low,recommended,extreme. Use when adding any tool to src/pdfdesk/core.
argument-hint: '"Tool Name" <module> [--inputs pdf] [--output pdf] [notes about options]'
---

# /newtool: add one PDFDesk tool

Arguments: `$ARGUMENTS`
The first argument is the card title ("Compress PDF"), the second the core module =
category: `organize`, `optimize`, `convert_to`, `convert_from`, `edit`, `security`.
Anything else describes the options or behaviour wanted.

## Steps

1. **Read the contract** if it isn't in context yet: `docs/engine-design.md` §2–§5
   (signature rules, option table, errors, progress/cancel) and one existing tool in
   the same module as an example.
2. **Scaffold** (writes the stub, registers the module in `TOOL_MODULES`, appends
   starter tests to `tests/test_<module>.py`):
   ```bash
   .venv/bin/python scripts/newtool.py "<Name>" <module> [--inputs pdf] [--output pdf] [--id <cli-name>]
   ```
   Multi-file inputs (`pdf{2,}`, `pdf+`) aren't scaffolded: write those by hand like `merge`.
3. **Run the starter tests**: `.venv/bin/pytest tests/test_<module>.py -q`. They pass
   with the stub (it copies the PDF).
4. **Write the real tool** in place of the `TODO`s, using the file editing tools:
   - options as keyword-only parameters with type hints (`Literal[...]` → choice,
     `Annotated[int, Number(min=…, max=…, help=…)]`, `PageSpec`, `Annotated[str, Text(secret=True)]`, `Annotated[Path, File("image")]`);
   - a one-line docstring (card text and `--help`);
   - `open_pdf` to read, `safe_output` / `safe_output_dir` to write;
   - `progress(done, total, msg)` at least once per page or step;
   - external programs only through `core/external.py` (`run_external(..., timeout=…, progress=progress)`);
   - user-fixable problems raise `PdfDeskError` subclasses (`OptionError(option=…)`, `InputError`, …).
   - **No Qt or `pdfdesk.gui` imports in `core/`.** Offline only.
5. **Add behaviour tests** to the starter ones: the result is actually right (text, page
   count, sizes, encryption…), each option, bad input → the right error, the input is
   untouched. Tests needing a program use `requires_program("gs")` from `tests/helpers.py`.
   Make samples on the fly (`make_pdf`, `make_image` fixtures); no binary files.
6. **Run everything**: `.venv/bin/pytest -q`. The GUI picks the tool up from the registry
   with no GUI code (`tests/gui/test_tool_page.py` builds a page for every tool).
7. **Record** the tool in `PLAN.md` Progress and any decision in `docs/engine-design.md`,
   then commit: one small commit for the tool and its tests.
