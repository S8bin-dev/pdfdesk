from pathlib import Path
from typing import Annotated

import pymupdf
import pytest

from pdfdesk.core.errors import (
    InputError,
    OptionError,
    OutputError,
    PasswordRequired,
    ToolCancelled,
)
from pdfdesk.core.files import atomic_output, atomic_output_dir, open_pdf
from pdfdesk.core.options import Number
from pdfdesk.core.pages import ALL, PageSpec
from pdfdesk.core.progress import ProgressFn, noop_progress
from pdfdesk.core.registry import get_tool, tool
from pdfdesk.core.runner import (
    check_output,
    coerce_options,
    default_output,
    run_tool,
)
from tests.helpers import page_texts

# ---- dummy tools (registered in an empty registry, one per test) -------------


@pytest.fixture
def copy_tool(clean_registry):
    """pdf → pdf: copy the chosen pages."""

    @tool(name="Copy pages", category="Organize", inputs="pdf", output="pdf")
    def copy_pages(src: Path, output: Path, *, pages: PageSpec = ALL,
                   progress: ProgressFn | None = None) -> Path:
        """Copy the chosen pages into a new PDF."""
        progress = progress or noop_progress
        with open_pdf(src) as doc, pymupdf.open() as new:
            indexes = pages.resolve(doc.page_count)
            with atomic_output(output) as tmp:
                for i, idx in enumerate(indexes):
                    new.insert_pdf(doc, from_page=idx, to_page=idx)
                    progress(i + 1, len(indexes), f"Page {i + 1} of {len(indexes)}")
                new.save(tmp)
        return output

    return get_tool("copy-pages")


@pytest.fixture
def join_tool(clean_registry):
    """pdf{2,} → pdf, with a required option and a ranged one."""

    @tool(name="Join PDFs", category="Organize", inputs="pdf{2,}", output="pdf")
    def join(srcs: list[Path], output: Path, *, label: str,
             repeat: Annotated[int, Number(min=1, max=3)] = 1,
             progress: ProgressFn | None = None) -> Path:
        """Join PDFs."""
        assert isinstance(srcs, list)
        with pymupdf.open() as new:
            for _ in range(repeat):
                for src in srcs:
                    with open_pdf(src) as doc:
                        new.insert_pdf(doc)
            with atomic_output(output) as tmp:
                new.save(tmp)
        return output

    return get_tool("join")


@pytest.fixture
def burst_tool(clean_registry):
    """pdf → folder of one-page PDFs."""

    @tool(name="Burst PDF", category="Organize", inputs="pdf", output="pdf+")
    def burst(src: Path, output: Path, *, progress: ProgressFn | None = None) -> list[Path]:
        """One file per page."""
        progress = progress or noop_progress
        names = []
        with open_pdf(src) as doc, atomic_output_dir(output) as tmp:
            for i in range(doc.page_count):
                name = f"{src.stem}-{i + 1:03d}.pdf"
                with pymupdf.open() as one:
                    one.insert_pdf(doc, from_page=i, to_page=i)
                    one.save(tmp / name)
                names.append(name)
                progress(i + 1, doc.page_count, f"Page {i + 1}")
        return [output / n for n in names]

    return get_tool("burst")


# ---- happy paths --------------------------------------------------------------


def test_run_copies_pages(copy_tool, sample_pdf, tmp_path, progress_log):
    out = tmp_path / "out.pdf"
    result = run_tool(copy_tool, [sample_pdf], out, progress=progress_log)
    assert result.outputs == [out]
    assert result.seconds >= 0
    assert page_texts(out) == ["Page 1", "Page 2", "Page 3"]
    progress_log.assert_sane()
    assert len(progress_log.calls) == 3


def test_run_converts_options(copy_tool, sample_pdf, tmp_path):
    out = tmp_path / "out.pdf"
    run_tool(copy_tool, [sample_pdf], out, {"pages": "3, 1"})
    assert page_texts(out) == ["Page 3", "Page 1"]


def test_multi_input_tool_gets_a_list(join_tool, make_pdf, tmp_path):
    a = make_pdf("a.pdf", pages=1, text="A")
    b = make_pdf("b.pdf", pages=1, text="B")
    out = tmp_path / "ab.pdf"
    run_tool(join_tool, [a, b], out, {"label": "x", "repeat": "2"})
    assert page_texts(out) == ["A", "B", "A", "B"]


def test_folder_output(burst_tool, sample_pdf, tmp_path, progress_log):
    out = tmp_path / "pages"
    result = run_tool(burst_tool, [sample_pdf], out, progress=progress_log)
    assert result.outputs == [out / f"sample-00{n}.pdf" for n in (1, 2, 3)]
    assert [page_texts(p) for p in result.outputs] == [["Page 1"], ["Page 2"], ["Page 3"]]
    progress_log.assert_sane()


# ---- default output names ---------------------------------------------------


def test_default_output_next_to_input(copy_tool, sample_pdf):
    first = run_tool(copy_tool, [sample_pdf])
    assert first.outputs == [sample_pdf.with_name("sample-copy-pages.pdf")]
    second = run_tool(copy_tool, [sample_pdf])
    assert second.outputs == [sample_pdf.with_name("sample-copy-pages (2).pdf")]


def test_default_output_folder(burst_tool, sample_pdf):
    assert default_output(burst_tool, [sample_pdf]) == sample_pdf.with_name("sample-burst")


# ---- bad inputs ---------------------------------------------------------------


def test_too_few_inputs(join_tool, sample_pdf):
    with pytest.raises(InputError, match="needs at least 2 PDF files, got 1"):
        run_tool(join_tool, [sample_pdf], options={"label": "x"})


def test_too_many_inputs(copy_tool, make_pdf):
    with pytest.raises(InputError, match="needs 1 PDF file, got 2"):
        run_tool(copy_tool, [make_pdf("a.pdf"), make_pdf("b.pdf")])


def test_missing_input(copy_tool, tmp_path):
    with pytest.raises(InputError, match="File not found"):
        run_tool(copy_tool, [tmp_path / "ghost.pdf"])


def test_wrong_extension(copy_tool, make_image):
    with pytest.raises(InputError, match="isn't a PDF file") as info:
        run_tool(copy_tool, [make_image("photo.png")])
    assert ".pdf" in info.value.hint


def test_fake_pdf_is_refused(copy_tool, tmp_path):
    fake = tmp_path / "fake.pdf"
    fake.write_text("just some text, not a PDF")
    with pytest.raises(InputError, match="isn't really a PDF"):
        run_tool(copy_tool, [fake])
    assert sorted(p.name for p in tmp_path.iterdir()) == ["fake.pdf"]   # nothing written


def test_encrypted_input(copy_tool, make_pdf, tmp_path):
    locked = make_pdf("locked.pdf", password="s3cret")
    with pytest.raises(PasswordRequired) as info:
        run_tool(copy_tool, [locked], tmp_path / "out.pdf")
    assert "Unlock" in info.value.hint
    assert not (tmp_path / "out.pdf").exists()


# ---- bad outputs ----------------------------------------------------------------


def test_output_same_as_input_is_refused(copy_tool, sample_pdf):
    before = sample_pdf.read_bytes()
    with pytest.raises(OutputError, match="same file as the input"):
        run_tool(copy_tool, [sample_pdf], sample_pdf, overwrite=True)
    assert sample_pdf.read_bytes() == before


def test_output_same_as_input_via_other_spelling(copy_tool, sample_pdf):
    sneaky = sample_pdf.parent / "." / sample_pdf.name
    with pytest.raises(OutputError, match="same file"):
        check_output(copy_tool, [sample_pdf], sneaky, overwrite=True)


def test_existing_output_needs_overwrite(copy_tool, sample_pdf, tmp_path):
    out = tmp_path / "out.pdf"
    out.write_bytes(b"old")
    with pytest.raises(OutputError, match="already exists") as info:
        run_tool(copy_tool, [sample_pdf], out)
    assert "--force" in info.value.hint
    assert out.read_bytes() == b"old"

    run_tool(copy_tool, [sample_pdf], out, overwrite=True)
    assert page_texts(out) == ["Page 1", "Page 2", "Page 3"]


def test_missing_output_folder(copy_tool, sample_pdf, tmp_path):
    with pytest.raises(OutputError, match="doesn't exist"):
        run_tool(copy_tool, [sample_pdf], tmp_path / "nope" / "out.pdf")


def test_wrong_output_extension(copy_tool, sample_pdf, tmp_path):
    with pytest.raises(OutputError, match="should end in .pdf"):
        run_tool(copy_tool, [sample_pdf], tmp_path / "out.txt")


def test_existing_output_folder(burst_tool, sample_pdf, tmp_path):
    out = tmp_path / "pages"
    out.mkdir()
    (out / "keep-me.txt").write_text("mine")
    with pytest.raises(OutputError, match="already exists"):
        run_tool(burst_tool, [sample_pdf], out)
    # With overwrite, new files go in and other files are left alone.
    run_tool(burst_tool, [sample_pdf], out, overwrite=True)
    assert sorted(p.name for p in out.iterdir()) == [
        "keep-me.txt", "sample-001.pdf", "sample-002.pdf", "sample-003.pdf"]


# ---- options ----------------------------------------------------------------


def test_unknown_option(copy_tool):
    with pytest.raises(OptionError, match="no option 'colour'") as info:
        coerce_options(copy_tool, {"colour": "red"})
    assert info.value.option == "colour"


def test_required_option_missing(join_tool):
    with pytest.raises(OptionError, match="Label is required") as info:
        coerce_options(join_tool, {})
    assert info.value.option == "label"


def test_option_out_of_range(join_tool):
    with pytest.raises(OptionError, match="between 1 and 3") as info:
        coerce_options(join_tool, {"label": "x", "repeat": "9"})
    assert info.value.option == "repeat"


def test_none_means_default(join_tool):
    assert coerce_options(join_tool, {"label": "x", "repeat": None}) == {"label": "x", "repeat": 1}


def test_page_past_the_end(copy_tool, sample_pdf, tmp_path):
    out = tmp_path / "out.pdf"
    with pytest.raises(OptionError, match="Page 10 doesn't exist, the PDF has 3 pages"):
        run_tool(copy_tool, [sample_pdf], out, {"pages": "1, 10"})
    assert not out.exists()


# ---- cancellation leaves nothing behind -------------------------------------


def test_cancelled_run_leaves_no_file(copy_tool, sample_pdf, tmp_path, cancel_after):
    out = tmp_path / "out.pdf"
    with pytest.raises(ToolCancelled):
        run_tool(copy_tool, [sample_pdf], out, progress=cancel_after(2))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["sample.pdf"]   # no out, no temp


def test_cancelled_run_keeps_old_output(copy_tool, sample_pdf, tmp_path, cancel_after):
    out = tmp_path / "out.pdf"
    out.write_bytes(b"old")
    with pytest.raises(ToolCancelled):
        run_tool(copy_tool, [sample_pdf], out, progress=cancel_after(1), overwrite=True)
    assert out.read_bytes() == b"old"


def test_cancelled_folder_run_leaves_no_folder(burst_tool, sample_pdf, tmp_path, cancel_after):
    with pytest.raises(ToolCancelled):
        run_tool(burst_tool, [sample_pdf], tmp_path / "pages", progress=cancel_after(2))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["sample.pdf"]


# ---- files.py and fixtures, directly ------------------------------------------


def test_atomic_output_keeps_suffix_and_cleans_up(tmp_path):
    out = tmp_path / "x.png"
    with pytest.raises(RuntimeError):
        with atomic_output(out) as tmp:
            assert tmp.parent == tmp_path and tmp.suffix == ".png" and tmp.exists()
            raise RuntimeError("boom")
    assert list(tmp_path.iterdir()) == []


def test_open_pdf_rejects_garbage(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.7\nthis is not really a pdf")
    with pytest.raises(InputError):
        open_pdf(bad).close()


def test_make_pdf_and_image_fixtures(make_pdf, make_image):
    assert page_texts(make_pdf("two.pdf", pages=2, text="Hello {n}")) == ["Hello 1", "Hello 2"]
    for name in ("red.png", "red.jpg"):
        pix = pymupdf.Pixmap(str(make_image(name, size=(30, 20))))
        assert (pix.width, pix.height) == (30, 20)
