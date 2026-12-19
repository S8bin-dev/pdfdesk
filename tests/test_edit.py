"""Edit tools."""

from __future__ import annotations

import pytest

from pdfdesk import cli
from pdfdesk.core.edit import rotate
from pdfdesk.core.errors import OptionError, ToolCancelled
from pdfdesk.core.pages import PageSpec
from pdfdesk.core.registry import get_tool
from pdfdesk.core.runner import run_tool
from tests.helpers import page_rotations, page_texts

# ---- rotate -----------------------------------------------------------------


def test_rotate_is_registered():
    spec = get_tool("rotate")
    assert (spec.name, spec.category) == ("Rotate PDF", "Edit")
    assert [o.name for o in spec.options] == ["angle", "pages"]


def test_rotate_all_pages_by_default(sample_pdf, tmp_path):
    out = rotate(sample_pdf, tmp_path / "out.pdf")
    assert page_rotations(out) == [90, 90, 90]
    assert page_texts(out) == ["Page 1", "Page 2", "Page 3"]
    assert page_rotations(sample_pdf) == [0, 0, 0]          # input untouched


@pytest.mark.parametrize("angle", [90, 180, 270])
def test_rotate_each_angle(sample_pdf, tmp_path, angle):
    out = rotate(sample_pdf, tmp_path / "out.pdf", angle=angle)
    assert page_rotations(out) == [angle] * 3


def test_rotate_some_pages(sample_pdf, tmp_path):
    out = rotate(sample_pdf, tmp_path / "out.pdf", angle=180, pages=PageSpec.parse("1, 3"))
    assert page_rotations(out) == [180, 0, 180]


def test_rotate_adds_to_existing_rotation(sample_pdf, tmp_path):
    once = rotate(sample_pdf, tmp_path / "once.pdf", angle=270)
    twice = rotate(once, tmp_path / "twice.pdf", angle=180)
    assert page_rotations(twice) == [90, 90, 90]


def test_rotate_page_past_the_end(sample_pdf, tmp_path):
    with pytest.raises(OptionError, match="Page 5 doesn't exist") as err:
        rotate(sample_pdf, tmp_path / "out.pdf", pages=PageSpec.parse("5"))
    assert err.value.option == "pages"
    assert not (tmp_path / "out.pdf").exists()


@pytest.mark.parametrize("angle", ["45", "0", "360"])
def test_rotate_refuses_other_angles(sample_pdf, tmp_path, angle):
    with pytest.raises(OptionError):
        run_tool(get_tool("rotate"), [sample_pdf], tmp_path / "out.pdf", {"angle": angle})


def test_rotate_cancelled_leaves_no_output(sample_pdf, tmp_path, cancel_after):
    before = sorted(tmp_path.iterdir())
    with pytest.raises(ToolCancelled):
        rotate(sample_pdf, tmp_path / "out.pdf", progress=cancel_after(2))
    assert sorted(tmp_path.iterdir()) == before


def test_rotate_from_the_cli(sample_pdf):
    assert cli.main(["rotate", str(sample_pdf), "--angle", "90", "--pages", "2-3"]) == 0
    assert page_rotations(sample_pdf.with_name("sample-rotate.pdf")) == [0, 90, 90]
