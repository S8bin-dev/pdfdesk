"""Safe file handling shared by all tools.

- `atomic_output(output)`: write to a temp file in the same folder, renamed
  over `output` only on success, deleted on error or cancel.
- `atomic_output_dir(output)`: the same for tools whose output is a folder.
- `open_pdf(path)`: open with PyMuPDF, turning failures into user-facing errors.

So a failed or cancelled run never leaves a half-written file behind and never
touches the input.
"""

from __future__ import annotations

import os
import secrets
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pymupdf

from pdfdesk.core.errors import InputError, PasswordRequired


def _temp_sibling(output: Path, tag: str) -> Path:
    """A hidden name next to `output` that keeps its suffix (some writers pick
    the format from it, e.g. Pixmap.save)."""
    token = secrets.token_hex(4)
    return output.with_name(f".{output.stem}.{token}.{tag}{output.suffix}")


@contextmanager
def atomic_output(output: Path) -> Iterator[Path]:
    """Yield a temp path to write to; on success it replaces `output`.

    The temp file already exists (empty) so the name is reserved; writers
    overwrite it. Created with the normal umask permissions (not 0600).
    """
    output = Path(output)
    while True:
        tmp = _temp_sibling(output, "part")
        try:
            os.close(os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666))
            break
        except FileExistsError:            # astronomically unlikely; pick another name
            continue
    try:
        yield tmp
        os.replace(tmp, output)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


@contextmanager
def atomic_output_dir(output: Path) -> Iterator[Path]:
    """Yield a temp folder to fill; on success its files land in `output`.

    If `output` doesn't exist the temp folder is renamed to it. If it already
    exists (the runner only allows that with overwrite), each new file is moved
    in, replacing a file of the same name; other files there are left alone,
    so pointing `-o` at a busy folder never deletes anything.

    The tool should return the *final* paths (`output / name`).
    """
    output = Path(output)
    tmp = _temp_sibling(output, "partdir")
    tmp.mkdir()
    try:
        yield tmp
        if output.is_dir():
            for item in sorted(tmp.iterdir()):
                os.replace(item, output / item.name)
            tmp.rmdir()
        else:
            os.replace(tmp, output)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def open_pdf(path: Path) -> pymupdf.Document:
    """Open a PDF for reading. Use it as a context manager: `with open_pdf(p) as doc:`.

    Raises InputError (missing, unreadable, not a PDF, corrupt) or
    PasswordRequired (encrypted with a user password).
    """
    path = Path(path)
    if not path.is_file():
        raise InputError(f"File not found: {path}")
    try:
        doc = pymupdf.open(path, filetype="pdf")
    except Exception as exc:               # PyMuPDF raises several types for bad files
        raise InputError(f"Can't open {path.name}: it isn't a valid PDF or it is damaged.",
                         hint="Try the Repair PDF tool.") from exc
    if doc.needs_pass:
        doc.close()
        raise PasswordRequired(f"{path.name} is protected with a password.")
    return doc
