"""Exception hierarchy for PDFDesk.

Every message is written for the end user and is shown as-is by the CLI and
the GUI. A tool raises a PdfDeskError for anything the *user* can fix; any
other exception is a bug.
"""

from __future__ import annotations


class PdfDeskError(Exception):
    """Base class: a problem the user can fix. `hint` suggests how."""

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint

    def __str__(self) -> str:
        return self.message


class InputError(PdfDeskError):
    """Missing file, wrong type, not really a PDF, wrong count, corrupt."""


class PasswordRequired(InputError):
    """The input PDF is encrypted."""

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(
            message,
            hint=hint if hint is not None else "Remove the password first with the Unlock PDF tool.",
        )


class OptionError(PdfDeskError):
    """A bad option value. `option` is the option's name, when known."""

    def __init__(self, message: str, *, option: str | None = None,
                 hint: str | None = None) -> None:
        super().__init__(message, hint=hint)
        self.option = option


class OutputError(PdfDeskError):
    """Output exists, is the same as an input, or its folder is missing."""


class MissingDependency(PdfDeskError):
    """An external program (Ghostscript, LibreOffice, …) isn't installed."""

    def __init__(self, message: str, *, program: str, hint: str | None = None) -> None:
        super().__init__(message, hint=hint)
        self.program = program


class ExternalToolError(PdfDeskError):
    """An external program ran but failed."""

    def __init__(self, message: str, *, program: str, returncode: int | None = None,
                 stderr_tail: str = "", hint: str | None = None) -> None:
        super().__init__(message, hint=hint)
        self.program = program
        self.returncode = returncode
        self.stderr_tail = stderr_tail


class ToolCancelled(PdfDeskError):
    """The user cancelled the run (raised from the progress callback)."""

    def __init__(self, message: str = "Cancelled.", *, hint: str | None = None) -> None:
        super().__init__(message, hint=hint)
