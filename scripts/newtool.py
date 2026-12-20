"""Scaffold a new PDFDesk tool: a decorated function stub, its registry entry, starter tests.

    .venv/bin/python scripts/newtool.py "Compress PDF" optimize
    .venv/bin/python scripts/newtool.py "PDF to Word" convert_from --inputs pdf --output word --id pdf-to-word

The stub already works end to end (it copies the PDF page by page, reporting
progress), so the starter tests pass straight away; then replace the
`TODO` body with the real thing and add tests for its behaviour. Used by the
/newtool skill (.claude/skills/newtool/SKILL.md).
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

CATEGORY_OF_MODULE = {
    "organize": "Organize",
    "optimize": "Optimize",
    "convert_to": "Convert to PDF",
    "convert_from": "Convert from PDF",
    "edit": "Edit",
    "security": "Security",
}

MODULE_HEADER = '''"""{category} tools (one decorated function each)."""

from __future__ import annotations

from pathlib import Path

from pdfdesk.core.files import open_pdf, safe_output
from pdfdesk.core.progress import ProgressFn, noop_progress
from pdfdesk.core.registry import tool
'''

FUNCTION = '''

@tool(name="{name}", category="{category}", inputs="{inputs}", output="{output}")
def {func}(src: Path, output: Path, *, progress: ProgressFn | None = None) -> Path:
    """TODO: one line saying what {name} does (shown on its card and in --help)."""
    progress = progress or noop_progress
    # TODO: replace this copy with the real work. Keep: open_pdf, safe_output,
    # a progress call per page (it is also how Cancel works).
    with open_pdf(src) as doc, safe_output(output) as tmp:
        n = doc.page_count
        for i in range(n):
            progress(i + 1, n, f"Page {{i + 1}} of {{n}}")
        doc.save(tmp, garbage=3, deflate=True)
    return output
'''

TEST_HEADER = '''"""{category} tools."""

from __future__ import annotations

import pytest

from pdfdesk import cli
from pdfdesk.core.errors import ToolCancelled
from pdfdesk.core.registry import get_tool
from pdfdesk.core.runner import run_tool
'''

TESTS = '''

# ---- {tool_id} {rule}

from pdfdesk.core.{module} import {func}  # noqa: E402


def test_{func}_is_registered():
    spec = get_tool("{tool_id}")
    assert (spec.name, spec.category) == ("{name}", "{category}")


def test_{func}_writes_the_output(sample_pdf, tmp_path, progress_log):
    out = {func}(sample_pdf, tmp_path / "out{suffix}", progress=progress_log)
    assert out.exists() and out.stat().st_size > 0
    progress_log.assert_sane()


def test_{func}_cancelled_leaves_no_output(sample_pdf, tmp_path, cancel_after):
    before = sorted(tmp_path.iterdir())
    with pytest.raises(ToolCancelled):
        {func}(sample_pdf, tmp_path / "out{suffix}", progress=cancel_after(1))
    assert sorted(tmp_path.iterdir()) == before


def test_{func}_through_the_runner(sample_pdf, tmp_path):
    result = run_tool(get_tool("{tool_id}"), [sample_pdf], tmp_path / "out{suffix}")
    assert result.outputs == [tmp_path / "out{suffix}"]


def test_{func}_from_the_cli(sample_pdf):
    assert cli.main(["{tool_id}", str(sample_pdf)]) == 0
    assert sample_pdf.with_name("sample-{tool_id}{suffix}").exists()
'''

EXTENSIONS = {"pdf": ".pdf", "image": ".png", "word": ".docx", "powerpoint": ".pptx",
              "excel": ".xlsx", "html": ".html", "markdown": ".md"}


# What the stub uses; added to an existing module that doesn't import them yet.
STUB_IMPORTS = (("pathlib", "Path"), ("pdfdesk.core.files", "open_pdf"),
                ("pdfdesk.core.files", "safe_output"), ("pdfdesk.core.progress", "ProgressFn"),
                ("pdfdesk.core.progress", "noop_progress"), ("pdfdesk.core.registry", "tool"))
_IMPORT_LINE = re.compile(r"^(?:from (\S+) import (\([^)]*\)|[^\n]*)|import \S+[^\n]*)\n", re.M)


def ensure_imports(source: str) -> str:
    """Add `from module import name` lines for whatever the stub needs and `source`
    doesn't import yet, after its last top-level import."""
    imported = {(m[1], name.strip(" ()\n,"))
                for m in _IMPORT_LINE.finditer(source) if m[1]
                for name in re.split(r"[,\s]+", m[2]) if name.strip(" ()\n,")}
    missing = [(module, name) for module, name in STUB_IMPORTS
               if (module, name) not in imported]
    if not missing:
        return source
    lines = "".join(f"from {module} import {name}\n" for module, name in missing)
    found = list(_IMPORT_LINE.finditer(source))
    position = found[-1].end() if found else 0
    return source[:position] + lines + source[position:]


def slug(name: str) -> str:
    """ "Compress PDF" → "compress"; "Add Page Numbers" → "add-page-numbers"."""
    words = re.sub(r"[^a-z0-9]+", " ", name.lower()).split()
    if len(words) > 1 and words[-1] == "pdf":
        words = words[:-1]
    return "-".join(words)


def scaffold(name: str, module: str, *, inputs: str = "pdf", output: str = "pdf",
             tool_id: str | None = None, root: Path = ROOT) -> list[Path]:
    """Write the stub, register the module, write the tests. Returns the files touched."""
    if module not in CATEGORY_OF_MODULE:
        raise SystemExit(f"Unknown module {module!r}; use one of {', '.join(CATEGORY_OF_MODULE)}")
    category = CATEGORY_OF_MODULE[module]
    if inputs.endswith("+") or "{" in inputs:
        raise SystemExit("The scaffold makes single-input tools; write a multi-file tool "
                         "by hand (see merge in core/organize.py).")
    tool_id = tool_id or slug(name)
    func = tool_id.replace("-", "_")      # the decorator's default id is func with _ → -

    core = root / "src" / "pdfdesk" / "core"
    module_path = core / f"{module}.py"
    test_path = root / "tests" / f"test_{module}.py"
    registry = core / "registry.py"

    source = module_path.read_text() if module_path.exists() else ""
    if re.search(rf"^def {func}\(", source, re.M):
        raise SystemExit(f"{module_path} already defines {func}()")
    if not source:
        source = MODULE_HEADER.format(category=category)
    source = ensure_imports(source)
    module_path.write_text(source + FUNCTION.format(
        name=name, category=category, inputs=inputs, output=output, func=func))

    reg = registry.read_text()
    entry = f'"pdfdesk.core.{module}"'
    if entry not in reg:
        reg = re.sub(r"(TOOL_MODULES: tuple\[str, \.\.\.\] = \(\n)((?:    .*\n)*?)(\))",
                     lambda m: f"{m[1]}{m[2]}    {entry},\n{m[3]}", reg, count=1)
        registry.write_text(reg)

    tests = test_path.read_text() if test_path.exists() else TEST_HEADER.format(category=category)
    suffix = EXTENSIONS.get(output.rstrip("+").split("{")[0], ".pdf")
    test_path.write_text(tests + TESTS.format(
        tool_id=tool_id, func=func, module=module, name=name, category=category,
        suffix=suffix, rule="-" * max(3, 70 - len(tool_id))))
    return [module_path, registry, test_path]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("name", help='Card title, e.g. "Compress PDF"')
    parser.add_argument("module", choices=sorted(CATEGORY_OF_MODULE),
                        help="core module = category")
    parser.add_argument("--inputs", default="pdf", help='file spec, e.g. pdf, pdf{2,}, image+')
    parser.add_argument("--output", default="pdf", help="file spec of the output, e.g. pdf, image+")
    parser.add_argument("--id", dest="tool_id", help="CLI name (default: from the name)")
    args = parser.parse_args(argv)
    for path in scaffold(args.name, args.module, inputs=args.inputs, output=args.output,
                         tool_id=args.tool_id):
        print(f"wrote {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
