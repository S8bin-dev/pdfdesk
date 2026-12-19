"""Organize tools."""

from __future__ import annotations

from pathlib import Path

import pytest

from pdfdesk import cli
from pdfdesk.core.errors import InputError, PasswordRequired, ToolCancelled
from pdfdesk.core.organize import merge
from pdfdesk.core.registry import get_tool
from pdfdesk.core.runner import run_tool
from tests.helpers import page_texts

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
