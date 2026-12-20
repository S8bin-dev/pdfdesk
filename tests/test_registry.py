import pickle
from pathlib import Path
from typing import Annotated, Literal

import pytest

from pdfdesk.core import registry
from pdfdesk.core.errors import InputError
from pdfdesk.core.options import REQUIRED, Number
from pdfdesk.core.pages import ALL, PageSpec
from pdfdesk.core.progress import ProgressFn
from pdfdesk.core.registry import (
    FileSpec,
    all_tools,
    get_tool,
    load_tools,
    tool,
    tools_by_category,
)

# ---- FileSpec ---------------------------------------------------------------


@pytest.mark.parametrize("text, kind, lo, hi", [
    ("pdf", "pdf", 1, 1),
    ("pdf+", "pdf", 1, None),
    ("pdf{2}", "pdf", 2, 2),
    ("pdf{2,}", "pdf", 2, None),
    ("image{1,3}", "image", 1, 3),
    ("image+", "image", 1, None),
])
def test_filespec_parse(text, kind, lo, hi):
    assert FileSpec.parse(text) == FileSpec(kind, lo, hi)


@pytest.mark.parametrize("text", ["", "pdf*", "PDF", "foo", "pdf{0}", "pdf{3,2}", "pdf{}", "pdf+x"])
def test_filespec_parse_rejects(text):
    with pytest.raises(ValueError):
        FileSpec.parse(text)


def test_filespec_multiple_and_extensions():
    assert not FileSpec.parse("pdf").multiple
    assert FileSpec.parse("pdf+").multiple
    assert FileSpec.parse("pdf{2}").multiple
    assert FileSpec.parse("pdf").extensions() == (".pdf",)
    assert ".jpg" in FileSpec.parse("image+").extensions()


@pytest.mark.parametrize("text, expected", [
    ("pdf", "1 PDF file"),
    ("pdf{2,}", "at least 2 PDF files"),
    ("image+", "1 or more image files"),
    ("pdf{2}", "2 PDF files"),
    ("image{1,3}", "1 to 3 image files"),
])
def test_filespec_describe_count(text, expected):
    assert FileSpec.parse(text).describe_count() == expected


@pytest.mark.parametrize("text, expected", [
    ("word", "1 Word file"), ("powerpoint+", "1 or more PowerPoint files"),
    ("excel", "1 Excel file"), ("html", "1 HTML file"), ("image", "1 image file"),
])
def test_filespec_nouns(text, expected):
    assert FileSpec.parse(text).describe_count() == expected


def test_every_kind_has_extensions_starting_with_a_dot():
    for kind, extensions in registry.KINDS.items():
        assert extensions and all(e.startswith(".") and e == e.lower() for e in extensions), kind


# ---- @tool builds the right ToolSpec ----------------------------------------


def test_dummy_tool_spec(clean_registry):
    @tool(name="Stamp PDF", category="Edit", inputs="pdf", output="pdf")
    def stamp_text(src: Path, output: Path, *,
                   text: str,
                   size: Annotated[int, Number(min=6, max=72)] = 12,
                   where: Literal["top", "bottom"] = "bottom",
                   pages: PageSpec = ALL,
                   progress: ProgressFn | None = None) -> Path:
        """Write some text on each page.

        Longer explanation that isn't part of the description.
        """
        return output

    spec = get_tool("stamp-text")              # id from the name, "_" → "-"
    assert spec.name == "Stamp PDF"
    assert spec.category == "Edit"
    assert spec.description == "Write some text on each page."
    assert spec.inputs == FileSpec("pdf", 1, 1)
    assert spec.output == FileSpec("pdf", 1, 1)
    assert not spec.output_is_dir
    assert [o.name for o in spec.options] == ["text", "size", "where", "pages"]   # no progress
    assert spec.option("text").default is REQUIRED
    assert spec.option("size").meta == Number(min=6, max=72)
    assert spec.option("where").choices == ("top", "bottom")
    assert spec.option("pages").py_type is PageSpec
    # Returned unchanged: tests can call the function directly.
    assert spec.func is stamp_text
    assert stamp_text(Path("a.pdf"), Path("b.pdf"), text="hi") == Path("b.pdf")


def test_explicit_id_and_folder_output(clean_registry):
    @tool(name="Split PDF", category="Organize", inputs="pdf", output="pdf+", id="split")
    def split_it(src, output, *, progress=None):
        """Split a PDF."""

    spec = get_tool("split")
    assert spec.output_is_dir
    assert spec.options == ()


# ---- definition mistakes fail at decoration time -----------------------------


def test_unknown_category(clean_registry):
    with pytest.raises(ValueError, match="category"):
        @tool(name="X", category="Misc", inputs="pdf", output="pdf")
        def x(src, output, *, progress=None):
            """X."""


def test_bad_filespec(clean_registry):
    with pytest.raises(ValueError, match="file kind"):
        @tool(name="X", category="Edit", inputs="banana", output="pdf")
        def x(src, output, *, progress=None):
            """X."""


def test_duplicate_id(clean_registry):
    @tool(name="A", category="Edit", inputs="pdf", output="pdf", id="same")
    def a(src, output, *, progress=None):
        """A."""

    with pytest.raises(ValueError, match="already used"):
        @tool(name="B", category="Edit", inputs="pdf", output="pdf", id="same")
        def b(src, output, *, progress=None):
            """B."""


def test_same_function_registered_twice_is_fine(clean_registry):
    """Re-importing a module (e.g. importlib.reload) must not fail."""
    def make():
        @tool(name="A", category="Edit", inputs="pdf", output="pdf")
        def again(src, output, *, progress=None):
            """A."""
        return again

    make()
    make()
    assert len(all_tools()) == 1


def _bad_option_not_kw_only(src, output, flatten: bool = False, *, progress=None):
    """X."""


def _bad_var_args(src, output, *args, progress=None):
    """X."""


def _bad_var_kwargs(src, output, *, progress=None, **kwargs):
    """X."""


def _bad_no_progress(src, output, *, flatten: bool = False):
    """X."""


def _bad_progress_default(src, output, *, progress=print):
    """X."""


def _bad_no_hint(src, output, *, flatten=False, progress=None):
    """X."""


def _bad_type(src, output, *, things: dict = None, progress=None):  # noqa: RUF013
    """X."""


def _bad_reserved(src, output, *, force: bool = False, progress=None):
    """X."""


def _bad_one_positional(src, *, progress=None):
    """X."""


def _bad_output_default(src, output=None, *, progress=None):
    """X."""


def _bad_no_docstring(src, output, *, progress=None):
    pass


@pytest.mark.parametrize("func, message", [
    (_bad_option_not_kw_only, "keyword-only"),
    (_bad_var_args, "keyword-only"),
    (_bad_var_kwargs, "keyword-only"),
    (_bad_no_progress, "progress"),
    (_bad_progress_default, "progress"),
    (_bad_no_hint, "type hint"),
    (_bad_type, "isn't supported"),
    (_bad_reserved, "reserved"),
    (_bad_one_positional, "two positional"),
    (_bad_output_default, "two positional"),
    (_bad_no_docstring, "docstring"),
])
def test_bad_signatures_fail_at_decoration(clean_registry, func, message):
    with pytest.raises(TypeError, match=message):
        tool(name="Bad", category="Edit", inputs="pdf", output="pdf")(func)
    assert all_tools() == []                   # nothing half-registered


# ---- lookup -----------------------------------------------------------------


def test_get_unknown_tool(clean_registry):
    with pytest.raises(InputError, match="Unknown tool 'nope'") as info:
        get_tool("nope")
    assert "pdfdesk list" in info.value.hint


def test_ordering_and_grouping(clean_registry):
    def register(name, category):
        def f(src, output, *, progress=None):
            """Dummy."""
        f.__name__ = f.__qualname__ = name.lower().replace(" ", "_")
        tool(name=name, category=category, inputs="pdf", output="pdf")(f)

    register("Protect PDF", "Security")
    register("Split PDF", "Organize")
    register("Compress PDF", "Optimize")
    register("Merge PDF", "Organize")

    assert [t.name for t in all_tools()] == ["Merge PDF", "Split PDF", "Compress PDF", "Protect PDF"]
    grouped = tools_by_category()
    assert list(grouped) == ["Organize", "Optimize", "Security"]   # CATEGORIES order, no empties
    assert [t.id for t in grouped["Organize"]] == ["merge-pdf", "split-pdf"]


def test_load_tools_is_idempotent():
    load_tools()
    before = [t.id for t in all_tools()]
    load_tools()
    assert [t.id for t in all_tools()] == before


def test_clean_registry_restores(clean_registry):
    assert registry._REGISTRY == {}


def test_every_registered_tool_survives_pickling():
    """The GUI sends the ToolSpec to a worker process by pickle."""
    load_tools()
    for spec in all_tools():
        assert pickle.loads(pickle.dumps(spec)) == spec, spec.id
