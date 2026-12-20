"""Security tools: protect, unlock, … (one decorated function each)."""

from __future__ import annotations

import secrets
from pathlib import Path
from typing import Annotated

import pikepdf

from pdfdesk.core.errors import InputError, OptionError, PasswordRequired
from pdfdesk.core.files import safe_output
from pdfdesk.core.options import Option, Text
from pdfdesk.core.progress import ProgressFn, noop_progress
from pdfdesk.core.registry import tool


def _open_plain(src: Path) -> pikepdf.Pdf:
    """Open an unencrypted (or permissions-only) PDF with pikepdf."""
    try:
        return pikepdf.open(src)
    except pikepdf.PasswordError:
        raise PasswordRequired(f"{Path(src).name} is protected with a password.") from None
    except pikepdf.PdfError as exc:
        raise InputError(f"Can't open {Path(src).name}: it isn't a valid PDF or it is damaged.",
                         hint="Try the Repair PDF tool.") from exc


@tool(name="Protect PDF", category="Security", inputs="pdf", output="pdf")
def protect(src: Path, output: Path, *,
            password: Annotated[str, Text(secret=True, help="Needed to open the PDF")],
            allow_printing: Annotated[bool, Option(help="Let readers print it")] = True,
            allow_copying: Annotated[bool, Option(
                help="Let readers copy its text and images")] = True,
            progress: ProgressFn | None = None) -> Path:
    """Add a password to a PDF (AES-256 encryption)."""
    progress = progress or noop_progress
    if not password:
        raise OptionError("Enter a password.", option="password")
    progress(0, 1, "Encrypting…")
    with _open_plain(src) as pdf, safe_output(output) as tmp:
        allow = pikepdf.Permissions(
            print_lowres=allow_printing, print_highres=allow_printing,
            extract=allow_copying, accessibility=True)
        # A random owner password: nobody holds owner rights, so the
        # permissions above bind everyone who opens it with `password`.
        encryption = pikepdf.Encryption(user=password, owner=secrets.token_hex(16), R=6,
                                        allow=allow)
        pdf.save(tmp, encryption=encryption)
        progress(1, 1, "Encrypted")
    return output


@tool(name="Unlock PDF", category="Security", inputs="pdf", output="pdf")
def unlock(src: Path, output: Path, *,
           password: Annotated[str, Text(
               secret=True,
               help="The password that opens it; leave blank if it opens without one")] = "",
           progress: ProgressFn | None = None) -> Path:
    """Remove the password and restrictions from a PDF you can open."""
    progress = progress or noop_progress
    name = Path(src).name
    progress(0, 1, "Decrypting…")
    try:
        pdf = pikepdf.open(src, password=password)
    except pikepdf.PasswordError:
        if password:
            raise OptionError("That password doesn't open this PDF.", option="password",
                              hint="Check for typos and Caps Lock.") from None
        raise OptionError(f"{name} needs a password to open.", option="password") from None
    except pikepdf.PdfError as exc:
        raise InputError(f"Can't open {name}: it isn't a valid PDF or it is damaged.",
                         hint="Try the Repair PDF tool.") from exc
    with pdf, safe_output(output) as tmp:
        if not pdf.is_encrypted:
            raise InputError(f"{name} isn't protected; there is nothing to unlock.")
        pdf.save(tmp)                       # saved without encryption
        progress(1, 1, "Unlocked")
    return output
