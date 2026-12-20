"""Security tools."""

from __future__ import annotations

from pathlib import Path

import pikepdf
import pymupdf
import pytest

from pdfdesk import cli
from pdfdesk.core.errors import InputError, OptionError, PasswordRequired, ToolCancelled
from pdfdesk.core.pages import PageSpec
from pdfdesk.core.registry import get_tool
from pdfdesk.core.runner import run_tool
from pdfdesk.core.security import protect, redact, unlock
from tests.helpers import page_texts

# ---- protect ----------------------------------------------------------------


def test_protect_is_registered():
    spec = get_tool("protect")
    assert (spec.name, spec.category) == ("Protect PDF", "Security")
    password = spec.options[0]
    assert (password.name, password.required, password.meta.secret) == ("password", True, True)


def test_protect_needs_the_password_to_open(sample_pdf, tmp_path, progress_log):
    out = protect(sample_pdf, tmp_path / "out.pdf", password="s3cret", progress=progress_log)
    progress_log.assert_sane()
    with pymupdf.open(out) as doc:
        assert doc.needs_pass
        assert not doc.authenticate("wrong")
        assert doc.authenticate("s3cret")
        assert [p.get_text().strip() for p in doc] == ["Page 1", "Page 2", "Page 3"]
    with pikepdf.open(out, password="s3cret") as pdf:
        assert pdf.encryption.R == 6                        # AES-256
    assert page_texts(sample_pdf) == ["Page 1", "Page 2", "Page 3"]   # input untouched


def test_protect_owner_password_is_not_the_user_password(sample_pdf, tmp_path):
    out = protect(sample_pdf, tmp_path / "out.pdf", password="pw", allow_printing=False)
    with pikepdf.open(out, password="pw") as pdf:
        assert pdf.owner_password_matched is False          # user rights only


@pytest.mark.parametrize("printing, copying", [(True, True), (False, True), (True, False)])
def test_protect_permissions(sample_pdf, tmp_path, printing, copying):
    out = protect(sample_pdf, tmp_path / "out.pdf", password="pw",
                  allow_printing=printing, allow_copying=copying)
    with pikepdf.open(out, password="pw") as pdf:
        assert pdf.allow.print_highres is printing
        assert pdf.allow.extract is copying


def test_protect_refuses_an_empty_password(sample_pdf, tmp_path):
    with pytest.raises(OptionError, match="Enter a password") as err:
        protect(sample_pdf, tmp_path / "out.pdf", password="")
    assert err.value.option == "password"
    with pytest.raises(OptionError, match="Password is required"):
        run_tool(get_tool("protect"), [sample_pdf], tmp_path / "out.pdf", {})


def test_protect_an_already_locked_pdf(make_pdf, tmp_path):
    with pytest.raises(PasswordRequired):
        protect(make_pdf("locked.pdf", password="old"), tmp_path / "out.pdf", password="new")


def test_protect_cancelled_leaves_no_output(sample_pdf, tmp_path, cancel_after):
    before = sorted(tmp_path.iterdir())
    with pytest.raises(ToolCancelled):
        protect(sample_pdf, tmp_path / "out.pdf", password="pw", progress=cancel_after(2))
    assert sorted(tmp_path.iterdir()) == before


class _Terminal:
    def isatty(self):
        return True


def test_protect_from_the_cli_asks_for_the_password(sample_pdf, monkeypatch):
    monkeypatch.setattr("sys.stdin", _Terminal())
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "typed")
    assert cli.main(["protect", str(sample_pdf)]) == 0
    with pymupdf.open(sample_pdf.with_name("sample-protect.pdf")) as doc:
        assert doc.needs_pass and doc.authenticate("typed")


def test_protect_from_the_cli_without_a_terminal(sample_pdf, capsys):
    assert cli.main(["protect", str(sample_pdf)]) == 1
    assert "Pass it with --password" in capsys.readouterr().err


# ---- unlock -----------------------------------------------------------------


def test_unlock_is_registered():
    spec = get_tool("unlock")
    assert (spec.name, spec.category) == ("Unlock PDF", "Security")
    assert spec.options[0].required is False


def test_unlock_with_the_password(make_pdf, tmp_path, progress_log):
    src = make_pdf("locked.pdf", password="pw")
    out = unlock(src, tmp_path / "out.pdf", password="pw", progress=progress_log)
    progress_log.assert_sane()
    with pikepdf.open(out) as pdf:
        assert not pdf.is_encrypted
    assert page_texts(out) == ["Page 1", "Page 2", "Page 3"]


def test_protect_then_unlock_round_trip(sample_pdf, tmp_path):
    locked = protect(sample_pdf, tmp_path / "locked.pdf", password="pw", allow_copying=False)
    out = unlock(locked, tmp_path / "open.pdf", password="pw")
    with pikepdf.open(out) as pdf:
        assert not pdf.is_encrypted and pdf.allow.extract
    assert page_texts(out) == ["Page 1", "Page 2", "Page 3"]


def test_unlock_restrictions_only_needs_no_password(sample_pdf, tmp_path):
    src = tmp_path / "restricted.pdf"
    with pikepdf.open(sample_pdf) as pdf:
        pdf.save(src, encryption=pikepdf.Encryption(user="", owner="x",
                                                    allow=pikepdf.Permissions(extract=False)))
    out = unlock(src, tmp_path / "out.pdf")
    with pikepdf.open(out) as pdf:
        assert not pdf.is_encrypted


@pytest.mark.parametrize("given, message", [("nope", "doesn't open this PDF"),
                                            ("", "needs a password to open")])
def test_unlock_wrong_or_missing_password(make_pdf, tmp_path, given, message):
    with pytest.raises(OptionError, match=message) as err:
        unlock(make_pdf("locked.pdf", password="pw"), tmp_path / "out.pdf", password=given)
    assert err.value.option == "password"
    assert not (tmp_path / "out.pdf").exists()


def test_unlock_a_pdf_that_is_not_locked(sample_pdf, tmp_path):
    with pytest.raises(InputError, match="isn't protected"):
        unlock(sample_pdf, tmp_path / "out.pdf")
    assert not (tmp_path / "out.pdf").exists()


def test_unlock_cancelled_leaves_no_output(make_pdf, tmp_path, cancel_after):
    src = make_pdf("locked.pdf", password="pw")
    before = sorted(tmp_path.iterdir())
    with pytest.raises(ToolCancelled):
        unlock(src, tmp_path / "out.pdf", password="pw", progress=cancel_after(2))
    assert sorted(tmp_path.iterdir()) == before


def test_unlock_through_the_runner(make_pdf, tmp_path):
    src = make_pdf("locked.pdf", password="pw")
    result = run_tool(get_tool("unlock"), [src], tmp_path / "out.pdf", {"password": "pw"})
    assert page_texts(result.outputs[0]) == ["Page 1", "Page 2", "Page 3"]


def test_unlock_from_the_cli(make_pdf, monkeypatch):
    src = make_pdf("locked.pdf", password="pw")
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "pw")
    assert cli.main(["unlock", str(src), "--password", "pw"]) == 0
    assert page_texts(src.with_name("locked-unlock.pdf")) == ["Page 1", "Page 2", "Page 3"]


# ---- redact ------------------------------------------------------------------------------

def everything_in(path) -> bytes:
    """All a snoop could read: extracted text, every decompressed stream, every
    object's source and the raw file bytes, lower-cased."""
    with pymupdf.open(path) as doc:
        parts = [page.get_text().encode() for page in doc]
        for xref in range(1, doc.xref_length()):
            parts.append(doc.xref_object(xref).encode())
            if doc.xref_is_stream(xref):
                parts.append(doc.xref_stream(xref) or b"")
        parts.append(str(doc.metadata).encode())
    parts.append(Path(path).read_bytes())
    return b"\n".join(parts).lower()


@pytest.fixture
def secret_pdf(tmp_path):
    """Page 1: a name, an SSN and a public line. Page 2: the name again, rotated 90°.
    Metadata mentions the name too."""
    path = tmp_path / "secret.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 72), "Client: John Secretman", fontsize=12)
        page.insert_text((72, 100), "SSN 123-45-6789 on file", fontsize=12)
        page.insert_text((72, 128), "Public line stays.", fontsize=12)
        second = doc.new_page()
        second.insert_text((72, 72), "Signed by JOHN SECRETMAN", fontsize=12)
        second.set_rotation(90)
        doc.set_metadata({"title": "Secretman case", "author": "Office"})
        doc.save(path)
    assert b"secretman" in everything_in(path)
    return path


def test_redact_is_registered():
    spec = get_tool("redact")
    assert (spec.name, spec.category) == ("Redact PDF", "Security")
    assert [o.name for o in spec.options] == ["search", "regex", "areas", "pages",
                                              "remove_metadata"]


def test_redact_removes_the_words_everywhere(secret_pdf, tmp_path, progress_log):
    out = redact(secret_pdf, tmp_path / "out.pdf", search="secretman", progress=progress_log)
    progress_log.assert_sane()
    assert b"secretman" not in everything_in(out)               # truly gone, any case
    texts = page_texts(out)
    assert "Public line stays." in texts[0] and "Client: John" in texts[0]
    assert b"secretman" in everything_in(secret_pdf)            # input untouched


def test_redact_draws_black_boxes(secret_pdf, tmp_path):
    out = redact(secret_pdf, tmp_path / "out.pdf", search="Secretman")
    with pymupdf.open(secret_pdf) as doc:
        box = doc[0].search_for("Secretman")[0]
    with pymupdf.open(out) as doc:
        pix = doc[0].get_pixmap(clip=box, dpi=72)
        assert pix.pixel(pix.width // 2, pix.height // 2) == (0, 0, 0)


def test_redact_with_a_pattern(secret_pdf, tmp_path):
    out = redact(secret_pdf, tmp_path / "out.pdf", search=r"\d{3}-\d{2}-\d{4}", regex=True)
    data = everything_in(out)
    assert b"6789" not in data and b"123-45" not in data
    assert "SSN" in page_texts(out)[0] and "on file" in page_texts(out)[0]
    assert b"secretman" in data                                  # only the pattern went


def test_redact_an_area_in_millimetres(secret_pdf, tmp_path):
    # The SSN line sits at y ≈ 100 pt ≈ 35 mm: cover 0–200 mm across, 31–37 mm down.
    out = redact(secret_pdf, tmp_path / "out.pdf", areas="1: 0,31,200,37")
    data = everything_in(out)
    assert b"6789" not in data and b"ssn" not in data
    assert "Public line stays." in page_texts(out)[0]


def test_redact_an_area_on_a_rotated_page(secret_pdf, tmp_path):
    with pymupdf.open(secret_pdf) as doc:
        page = doc[1]
        hit = doc[1].search_for("SECRETMAN")[0] * page.rotation_matrix   # as seen
    mm = [v / (72 / 25.4) for v in hit]
    area = f"2: {mm[0] - 1:.1f},{mm[1] - 1:.1f},{mm[2] + 1:.1f},{mm[3] + 1:.1f}"
    out = redact(secret_pdf, tmp_path / "out.pdf", areas=area, remove_metadata=False)
    assert "SECRETMAN" not in page_texts(out)[1] and "Signed by" in page_texts(out)[1]


def test_redact_erases_image_pixels(tmp_path):
    path = tmp_path / "photo.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 100, 100), False)
        pix.set_rect(pix.irect, (255, 0, 0))
        page.insert_image(pymupdf.Rect(0, 0, 283.46, 283.46), pixmap=pix)   # 100 × 100 mm
        doc.save(path)
    out = redact(path, tmp_path / "out.pdf", areas="1: 0,0,50,50")
    with pymupdf.open(out) as doc:
        xref = doc[0].get_images()[0][0]
        image = pymupdf.Pixmap(doc, xref)
    assert image.pixel(10, 10) != (255, 0, 0)        # the pixels themselves are gone
    assert image.pixel(90, 90) == (255, 0, 0)        # outside the box: kept


def test_redact_metadata(secret_pdf, tmp_path):
    cleared = redact(secret_pdf, tmp_path / "a.pdf", search="SSN")
    with pymupdf.open(cleared) as doc:
        assert doc.metadata["title"] == "" and doc.metadata["author"] == ""
    kept = redact(secret_pdf, tmp_path / "b.pdf", search="SSN", remove_metadata=False)
    with pymupdf.open(kept) as doc:
        assert doc.metadata["title"] == "Secretman case"


def test_redact_only_searches_the_chosen_pages(secret_pdf, tmp_path):
    out = redact(secret_pdf, tmp_path / "out.pdf", search="secretman",
                 pages=PageSpec.parse("2"))
    assert "Secretman" in page_texts(out)[0] and "SECRETMAN" not in page_texts(out)[1]


def test_redact_nothing_found(secret_pdf, tmp_path):
    with pytest.raises(InputError, match="none of the words were found"):
        redact(secret_pdf, tmp_path / "out.pdf", search="Moriarty")
    assert not (tmp_path / "out.pdf").exists()


@pytest.mark.parametrize("options, option, message", [
    ({}, "search", "Enter something to redact"),
    ({"search": "(unclosed", "regex": True}, "search", "isn't a valid pattern"),
    ({"areas": "1: 10,20"}, "areas", "Can't read the area"),
    ({"areas": "9: 0,0,10,10"}, "areas", "Page 9 doesn't exist"),
    ({"areas": "1: 5,5,5,40"}, "areas", "has no size"),
])
def test_redact_bad_options(secret_pdf, tmp_path, options, option, message):
    with pytest.raises(OptionError, match=message) as err:
        redact(secret_pdf, tmp_path / "out.pdf", **options)
    assert err.value.option == option


def test_redact_cancelled_leaves_no_output(secret_pdf, tmp_path, cancel_after):
    before = sorted(tmp_path.iterdir())
    with pytest.raises(ToolCancelled):
        redact(secret_pdf, tmp_path / "out.pdf", search="secretman", progress=cancel_after(1))
    assert sorted(tmp_path.iterdir()) == before


def test_redact_from_the_cli(secret_pdf):
    assert cli.main(["redact", str(secret_pdf), "--search", "Secretman",
                     "--areas", "1: 0,31,200,37"]) == 0
    data = everything_in(secret_pdf.with_name("secret-redact.pdf"))
    assert b"secretman" not in data and b"6789" not in data
