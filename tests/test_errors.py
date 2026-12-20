import pickle

import pytest

from pdfdesk.core.errors import (
    ExternalToolError,
    InputError,
    MissingDependency,
    OptionError,
    OutputError,
    PasswordRequired,
    PdfDeskError,
    ToolCancelled,
)


@pytest.mark.parametrize("cls", [InputError, PasswordRequired, OptionError, OutputError,
                                 ToolCancelled])
def test_all_are_pdfdesk_errors(cls):
    assert issubclass(cls, PdfDeskError)


def test_message_and_hint():
    err = PdfDeskError("Something broke.", hint="Try again.")
    assert str(err) == "Something broke."
    assert err.message == "Something broke."
    assert err.hint == "Try again."
    assert PdfDeskError("x").hint is None


def test_password_required_is_input_error_with_default_hint():
    err = PasswordRequired("report.pdf is password-protected.")
    assert isinstance(err, InputError)
    assert "Unlock" in err.hint
    assert PasswordRequired("x", hint="custom").hint == "custom"


def test_option_error_names_the_option():
    err = OptionError("Angle must be between 0 and 270.", option="angle")
    assert err.option == "angle"
    assert OptionError("x").option is None


def test_missing_dependency_and_external_tool_error_fields():
    missing = MissingDependency("Ghostscript isn't installed.", program="gs",
                                hint="sudo apt install ghostscript")
    assert (missing.program, missing.hint) == ("gs", "sudo apt install ghostscript")

    failed = ExternalToolError("Ghostscript failed.", program="gs", returncode=1,
                               stderr_tail="Error: /undefined")
    assert (failed.program, failed.returncode, failed.stderr_tail) == ("gs", 1, "Error: /undefined")


def test_tool_cancelled_default_message():
    assert str(ToolCancelled()) == "Cancelled."


@pytest.mark.parametrize("exc", [
    InputError("Bad file.", hint="Pick another."),
    PasswordRequired("Locked."),
    OptionError("Bad pages.", option="pages", hint="Use 1-3."),
    OutputError("Exists."),
    MissingDependency("No Ghostscript.", program="gs", hint="apt install ghostscript"),
    ExternalToolError("gs failed.", program="gs", returncode=1, stderr_tail="oops"),
    ToolCancelled(),
], ids=lambda e: type(e).__name__)
def test_errors_survive_pickling(exc):
    """The GUI runs tools in a worker process and gets errors back by pickle."""
    copy = pickle.loads(pickle.dumps(exc))
    assert type(copy) is type(exc)
    assert copy.__dict__ == exc.__dict__            # message, hint, option, program, …
    assert str(copy) == str(exc)
    assert copy.args == exc.args
