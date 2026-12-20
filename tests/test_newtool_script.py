"""scripts/newtool.py: the scaffold behind the /newtool skill (run on a copy of the repo)."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("newtool", ROOT / "scripts" / "newtool.py")
newtool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(newtool)


@pytest.fixture
def repo(tmp_path):
    """Just enough of the repo for the scaffold: core/registry.py (with only
    organize and edit registered, whatever the real one holds) and tests/."""
    core = tmp_path / "src" / "pdfdesk" / "core"
    core.mkdir(parents=True)
    source = (ROOT / "src" / "pdfdesk" / "core" / "registry.py").read_text()
    source, n = re.subn(r"TOOL_MODULES: tuple\[str, \.\.\.\] = \(\n(?:    .*\n)*?\)",
                        'TOOL_MODULES: tuple[str, ...] = (\n    "pdfdesk.core.organize",\n'
                        '    "pdfdesk.core.edit",\n)', source)
    assert n == 1
    (core / "registry.py").write_text(source)
    (tmp_path / "tests").mkdir()
    return tmp_path


@pytest.mark.parametrize("name, expected", [
    ("Compress PDF", "compress"), ("Add Page Numbers", "add-page-numbers"),
    ("PDF to Word", "pdf-to-word"), ("Unlock PDF", "unlock"),
])
def test_slug(name, expected):
    assert newtool.slug(name) == expected


def test_scaffold_a_new_module(repo):
    module, registry, tests = newtool.scaffold("Shrink PDF", "optimize", root=repo)
    source = module.read_text()
    compile(source, str(module), "exec")
    assert '@tool(name="Shrink PDF", category="Optimize", inputs="pdf", output="pdf")' in source
    assert "def shrink(src: Path, output: Path" in source
    assert '    "pdfdesk.core.optimize",\n)' in registry.read_text()
    test_source = tests.read_text()
    compile(test_source, str(tests), "exec")
    assert "def test_shrink_is_registered" in test_source
    assert 'cli.main(["shrink", str(sample_pdf)])' in test_source


def test_second_tool_appends_and_registers_once(repo):
    newtool.scaffold("Shrink PDF", "optimize", root=repo)
    module, registry, tests = newtool.scaffold("Squash PDF", "optimize", root=repo)
    assert module.read_text().count("from pdfdesk.core.registry import tool") == 1
    assert "def squash(" in module.read_text() and "def shrink(" in module.read_text()
    assert registry.read_text().count('"pdfdesk.core.optimize"') == 1
    assert tests.read_text().count("import pytest") == 1


def test_existing_module_gets_the_imports_the_stub_needs(repo):
    # Like convert_to.py: imports safe_output but not open_pdf, which the stub uses.
    module = repo / "src" / "pdfdesk" / "core" / "convert_to.py"
    module.write_text('"""Convert to PDF tools."""\n\nfrom __future__ import annotations\n\n'
                      "import shutil\nfrom pathlib import Path\n\n"
                      "from pdfdesk.core.files import safe_output\n"
                      "from pdfdesk.core.progress import (ProgressFn,\n"
                      "                                   noop_progress)\n"
                      "from pdfdesk.core.registry import tool\n\n\nX = 1\n")
    newtool.scaffold("Tint PDF", "convert_to", root=repo)
    source = module.read_text()
    compile(source, str(module), "exec")
    assert source.count("from pdfdesk.core.files import open_pdf\n") == 1
    for name in ("Path", "safe_output", "ProgressFn", "noop_progress", "tool"):
        assert len(re.findall(rf"\b{name}\b(?=[,)\n])", source.split("X = 1")[0])) == 1
    assert source.index("import open_pdf") < source.index("X = 1")
    namespace: dict = {}
    exec(compile(source.replace("@tool(", "@(lambda **kw: lambda f: f)("), "m", "exec"),
         namespace)
    assert "tint" in namespace and "open_pdf" in namespace


def test_existing_module_is_registered_already(repo):
    _, registry, _ = newtool.scaffold("Tilt PDF", "edit", root=repo)
    assert registry.read_text().count('"pdfdesk.core.edit"') == 1


def test_refuses_a_duplicate_and_multi_file_inputs(repo):
    newtool.scaffold("Shrink PDF", "optimize", root=repo)
    with pytest.raises(SystemExit, match="already defines shrink"):
        newtool.scaffold("Shrink PDF", "optimize", root=repo)
    with pytest.raises(SystemExit, match="single-input"):
        newtool.scaffold("Join PDF", "organize", inputs="pdf{2,}", root=repo)
    with pytest.raises(SystemExit, match="Unknown module"):
        newtool.scaffold("Thing", "misc", root=repo)
