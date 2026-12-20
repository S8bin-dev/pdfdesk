"""Organize tools."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from pdfdesk import cli
from pdfdesk.core.errors import InputError, OptionError, PasswordRequired, ToolCancelled
from pdfdesk.core.organize import merge, organize, parse_order, remove_pages, split
from pdfdesk.core.pages import PageSpec
from pdfdesk.core.registry import get_tool
from pdfdesk.core.runner import run_tool
from tests.helpers import page_rotations, page_texts

# ---- merge ------------------------------------------------------------------


@pytest.fixture
def abc(make_pdf):
    """a.pdf (2 pages "A1","A2"), b.pdf (1 page "B1"), c.pdf (3 pages "C1".."C3")."""
    return (make_pdf("a.pdf", pages=2, text="A{n}"),
            make_pdf("b.pdf", pages=1, text="B{n}"),
            make_pdf("c.pdf", pages=3, text="C{n}"))


def test_merge_is_registered():
    spec = get_tool("merge")
    assert (spec.name, spec.category) == ("Merge PDF", "Organize")
    assert (spec.inputs.min, spec.inputs.max) == (2, None)
    assert spec.options == ()


def test_merge_two_files_keeps_order(abc, tmp_path):
    a, b, _ = abc
    out = merge([a, b], tmp_path / "out.pdf")
    assert out == tmp_path / "out.pdf"
    assert page_texts(out) == ["A1", "A2", "B1"]


def test_merge_three_files_keeps_order(abc, tmp_path):
    a, b, c = abc
    out = merge([c, a, b], tmp_path / "out.pdf")
    assert page_texts(out) == ["C1", "C2", "C3", "A1", "A2", "B1"]


def test_merge_same_file_twice(abc, tmp_path):
    a, b, _ = abc
    out = merge([a, b, a], tmp_path / "out.pdf")
    assert page_texts(out) == ["A1", "A2", "B1", "A1", "A2"]


def test_merge_through_runner_uses_default_name(abc):
    a, b, _ = abc
    result = run_tool(get_tool("merge"), [a, b])
    assert result.outputs == [a.with_name("a-merge.pdf")]
    assert page_texts(result.outputs[0]) == ["A1", "A2", "B1"]


def test_merge_refuses_a_single_input(abc, tmp_path):
    with pytest.raises(InputError, match="at least 2 PDF files, got 1"):
        run_tool(get_tool("merge"), [abc[0]], tmp_path / "out.pdf")
    assert not (tmp_path / "out.pdf").exists()


def test_merge_refuses_a_non_pdf_extension(abc, tmp_path):
    txt = tmp_path / "notes.txt"
    txt.write_text("hello")
    with pytest.raises(InputError, match="notes.txt isn't a PDF file"):
        run_tool(get_tool("merge"), [abc[0], txt], tmp_path / "out.pdf")


def test_merge_refuses_a_fake_pdf(abc, tmp_path):
    fake = tmp_path / "fake.pdf"
    fake.write_text("not a pdf at all")
    with pytest.raises(InputError, match="isn't really a PDF"):
        run_tool(get_tool("merge"), [abc[0], fake], tmp_path / "out.pdf")
    assert not (tmp_path / "out.pdf").exists()


def test_merge_damaged_pdf_leaves_no_output(abc, tmp_path):
    """Passes the header sniff but can't be opened: open_pdf's error, no file left."""
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.7\n garbage")
    with pytest.raises(InputError):
        merge([abc[0], broken], tmp_path / "out.pdf")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.pdf", "b.pdf", "broken.pdf", "c.pdf"]


def test_merge_encrypted_input_needs_password(abc, make_pdf, tmp_path):
    locked = make_pdf("locked.pdf", password="pw")
    with pytest.raises(PasswordRequired):
        merge([abc[0], locked], tmp_path / "out.pdf")
    assert not (tmp_path / "out.pdf").exists()


def test_merge_reports_progress(abc, tmp_path, progress_log):
    merge(list(abc), tmp_path / "out.pdf", progress=progress_log)
    progress_log.assert_sane()
    assert [(d, t) for d, t, _ in progress_log.calls] == [(1, 3), (2, 3), (3, 3)]
    assert progress_log.calls[0][2] == "Added a.pdf (1 of 3)"


def test_merge_cancelled_leaves_no_output(abc, tmp_path, cancel_after):
    before = sorted(tmp_path.iterdir())
    with pytest.raises(ToolCancelled):
        merge(list(abc), tmp_path / "out.pdf", progress=cancel_after(2))
    assert sorted(tmp_path.iterdir()) == before        # no out.pdf, no temp file


def test_merge_from_the_cli(abc, tmp_path, capsys):
    a, b, c = abc
    out = tmp_path / "out.pdf"
    assert cli.main(["merge", str(a), str(b), str(c), "-o", str(out)]) == 0
    assert page_texts(out) == ["A1", "A2", "B1", "C1", "C2", "C3"]
    assert f"Saved {out}" in capsys.readouterr().out


# ---- split ------------------------------------------------------------------


@pytest.fixture
def seven(make_pdf):
    """doc.pdf with 7 pages "P1".."P7"."""
    return make_pdf("doc.pdf", pages=7, text="P{n}")


def test_split_is_registered():
    spec = get_tool("split")
    assert (spec.name, spec.category) == ("Split PDF", "Organize")
    assert spec.output_is_dir
    assert [(o.name, o.default) for o in spec.options] == [("every", 1), ("ranges", "")]


def test_split_default_one_page_per_file(seven, tmp_path):
    outs = split(seven, tmp_path / "parts")
    assert [p.name for p in outs] == [f"doc-{i:03d}.pdf" for i in range(1, 8)]
    assert [page_texts(p) for p in outs] == [[f"P{i}"] for i in range(1, 8)]


def test_split_every_three_keeps_the_remainder(seven, tmp_path):
    outs = split(seven, tmp_path / "parts", every=3)
    assert [page_texts(p) for p in outs] == [["P1", "P2", "P3"], ["P4", "P5", "P6"], ["P7"]]


def test_split_by_ranges(seven, tmp_path):
    outs = split(seven, tmp_path / "parts", ranges="1-3, 4-6, 7-")
    assert [page_texts(p) for p in outs] == [["P1", "P2", "P3"], ["P4", "P5", "P6"], ["P7"]]


def test_split_ranges_override_every(seven, tmp_path):
    outs = split(seven, tmp_path / "parts", every=2, ranges="5, 1-2")
    assert [page_texts(p) for p in outs] == [["P5"], ["P1", "P2"]]


def test_split_ranges_past_the_end_writes_nothing(seven, tmp_path):
    with pytest.raises(OptionError, match="Page 9 doesn't exist") as err:
        split(seven, tmp_path / "parts", ranges="1-3, 9")
    assert err.value.option == "ranges"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["doc.pdf"]


def test_split_bad_range_syntax(seven, tmp_path):
    with pytest.raises(OptionError, match="goes backwards"):
        split(seven, tmp_path / "parts", ranges="5-2")


def test_split_reports_progress(seven, tmp_path, progress_log):
    split(seven, tmp_path / "parts", every=3, progress=progress_log)
    progress_log.assert_sane()
    assert [(d, t) for d, t, _ in progress_log.calls] == [(1, 3), (2, 3), (3, 3)]


def test_split_cancelled_leaves_no_output(seven, tmp_path, cancel_after):
    with pytest.raises(ToolCancelled):
        split(seven, tmp_path / "parts", progress=cancel_after(2))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["doc.pdf"]


def test_split_through_runner_uses_default_folder(seven):
    result = run_tool(get_tool("split"), [seven], options={"every": "4"})
    folder = seven.with_name("doc-split")
    assert result.outputs == [folder / "doc-001.pdf", folder / "doc-002.pdf"]


def test_split_from_the_cli(seven, tmp_path):
    out = tmp_path / "parts"
    assert cli.main(["split", str(seven), "-o", str(out), "--ranges", "1-2,3-"]) == 0
    assert [page_texts(p) for p in sorted(out.iterdir())] == [["P1", "P2"], ["P3", "P4", "P5", "P6", "P7"]]


# ---- remove pages -----------------------------------------------------------


def test_remove_pages_is_registered():
    spec = get_tool("remove-pages")
    assert (spec.name, spec.category) == ("Remove Pages", "Organize")
    assert [(o.name, o.required) for o in spec.options] == [("pages", True)]


def test_remove_some_pages(seven, tmp_path):
    out = remove_pages(seven, tmp_path / "out.pdf", pages=PageSpec.parse("6, 2-3"))
    assert page_texts(out) == ["P1", "P4", "P5", "P7"]
    assert len(page_texts(seven)) == 7                     # input untouched


def test_remove_odd_and_last(seven, tmp_path):
    out = remove_pages(seven, tmp_path / "out.pdf", pages=PageSpec.parse("odd"))
    assert page_texts(out) == ["P2", "P4", "P6"]


@pytest.mark.parametrize("pages", ["all", "1-7", "odd, even", "1-3, 4-"])
def test_remove_every_page_is_refused(seven, tmp_path, pages):
    with pytest.raises(OptionError, match="would remove all 7 pages") as err:
        remove_pages(seven, tmp_path / "out.pdf", pages=PageSpec.parse(pages))
    assert err.value.option == "pages"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["doc.pdf"]


def test_remove_page_past_the_end(seven, tmp_path):
    with pytest.raises(OptionError, match="Page 8 doesn't exist"):
        remove_pages(seven, tmp_path / "out.pdf", pages=PageSpec.parse("8"))


def test_remove_pages_requires_pages(seven, tmp_path):
    with pytest.raises(OptionError, match="required"):
        run_tool(get_tool("remove-pages"), [seven], tmp_path / "out.pdf")


def test_remove_pages_reports_progress(seven, tmp_path, progress_log):
    remove_pages(seven, tmp_path / "out.pdf", pages=PageSpec.parse("1"), progress=progress_log)
    progress_log.assert_sane()


def test_remove_pages_from_the_cli(seven, capsys):
    assert cli.main(["remove-pages", str(seven), "--pages", "1-5"]) == 0
    assert page_texts(seven.with_name("doc-remove-pages.pdf")) == ["P6", "P7"]
    assert cli.main(["remove-pages", str(seven), "--pages", "all"]) == 1
    assert "would remove all 7 pages" in capsys.readouterr().err


# ---- organize pages ------------------------------------------------------------------------

@pytest.mark.parametrize("text, plan", [
    ("3, 1, 2", [(2, 0), (0, 0), (1, 0)]),
    ("1-3", [(0, 0), (1, 0), (2, 0)]),
    ("3-1", [(2, 0), (1, 0), (0, 0)]),                 # a range can run backwards
    ("2@90, 2@-90, 1@180", [(1, 90), (1, 270), (0, 180)]),
    ("last, 1-2@270", [(2, 0), (0, 270), (1, 270)]),
    (" 1 ,, 1 ", [(0, 0), (0, 0)]),                    # repeats are copies; blanks skipped
])
def test_parse_order(text, plan):
    assert parse_order(text, 3) == plan


@pytest.mark.parametrize("text, message", [
    ("", "Enter the pages in their new order"),
    ("1, x", "'x' isn't a page"),
    ("4", "Page 4 doesn't exist: the PDF has 3 pages"),
    ("0-2", "pages start at 1"),
    ("1@45", "turn by 90, 180 or 270"),
    ("1-2-3", "isn't a page"),
])
def test_parse_order_errors(text, message):
    with pytest.raises(OptionError, match=message) as err:
        parse_order(text, 3)
    assert err.value.option == "order"


def test_organize_is_registered():
    spec = get_tool("organize")
    assert (spec.name, spec.category) == ("Organize Pages", "Organize")
    assert [(o.name, o.required) for o in spec.options] == [("order", True)]


def test_organize_reorders_rotates_copies_and_drops(sample_pdf, tmp_path, progress_log):
    out = organize(sample_pdf, tmp_path / "out.pdf", order="3, 1@90, 1", progress=progress_log)
    progress_log.assert_sane()
    assert page_texts(out) == ["Page 3", "Page 1", "Page 1"]      # page 2 left out
    assert page_rotations(out) == [0, 90, 0]                    # the copy turns on its own
    assert page_texts(sample_pdf) == ["Page 1", "Page 2", "Page 3"]


def test_organize_adds_to_an_existing_rotation(sample_pdf, tmp_path):
    turned = organize(sample_pdf, tmp_path / "a.pdf", order="1@90, 2, 3")
    out = organize(turned, tmp_path / "b.pdf", order="1@270, 2@180")
    assert page_rotations(out) == [0, 180]


def test_organize_keeps_links(tmp_path):
    src = tmp_path / "links.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(50, 50, 150, 70),
                          "uri": "https://example.com/"})
        doc.new_page()
        doc.save(src)
    out = organize(src, tmp_path / "out.pdf", order="2, 1")
    with pymupdf.open(out) as doc:
        assert [link["uri"] for link in doc[1].get_links()] == ["https://example.com/"]


def test_organize_cancelled_leaves_no_output(sample_pdf, tmp_path, cancel_after):
    before = sorted(tmp_path.iterdir())
    with pytest.raises(ToolCancelled):
        organize(sample_pdf, tmp_path / "out.pdf", order="3, 2, 1", progress=cancel_after(2))
    assert sorted(tmp_path.iterdir()) == before


def test_organize_needs_an_order(sample_pdf, tmp_path):
    with pytest.raises(OptionError, match="Order is required"):
        run_tool(get_tool("organize"), [sample_pdf], tmp_path / "out.pdf", {})


def test_organize_from_the_cli(sample_pdf):
    assert cli.main(["organize", str(sample_pdf), "--order", "3-1"]) == 0
    assert page_texts(sample_pdf.with_name("sample-organize.pdf")) == [
        "Page 3", "Page 2", "Page 1"]
