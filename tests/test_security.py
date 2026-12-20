"""Security tools."""

from __future__ import annotations

import pikepdf
import pymupdf
import pytest

from pdfdesk import cli
from pdfdesk.core.errors import InputError, OptionError, PasswordRequired, ToolCancelled
from pdfdesk.core.registry import get_tool
from pdfdesk.core.runner import run_tool
from pdfdesk.core.security import protect, unlock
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
