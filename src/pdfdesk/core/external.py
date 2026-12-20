"""Running external programs (Ghostscript, qpdf, LibreOffice, OCRmyPDF, …).

    require_program("gs")                      # → "/usr/bin/gs", or MissingDependency
    run_external(["gs", "-o", out, src], timeout=300, progress=progress,
                 message="Compressing…")

`run_external` never uses a shell. It waits in 0.25 s steps and calls
`progress(0, 0, message)` at each one, so the tool's progress callback can
raise ToolCancelled (Cancel in the GUI); the program and anything it started
are then killed. Output goes to temporary files, not pipes, so a chatty
program can never fill a pipe and hang.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from pdfdesk.core.errors import ExternalToolError, MissingDependency
from pdfdesk.core.progress import ProgressFn, noop_progress

POLL_SECONDS = 0.25
STDERR_TAIL_LINES = 15

# program → (name shown to the user, how to install it on Pop!_OS / Ubuntu)
PROGRAMS: dict[str, tuple[str, str]] = {
    "gs": ("Ghostscript", "sudo apt install ghostscript"),
    "qpdf": ("qpdf", "sudo apt install qpdf"),
    "soffice": ("LibreOffice", "sudo apt install libreoffice"),
    "ocrmypdf": ("OCRmyPDF", "sudo apt install ocrmypdf tesseract-ocr"),
    "tesseract": ("Tesseract", "sudo apt install tesseract-ocr"),
}


@dataclass
class ExternalResult:
    returncode: int
    stdout: str
    stderr: str


def program_name(program: str) -> str:
    return PROGRAMS.get(Path(program).name, (Path(program).name, ""))[0]


def require_program(program: str) -> str:
    """The full path of `program`, or MissingDependency with an install hint."""
    found = shutil.which(program)
    if found is None:
        name, install = PROGRAMS.get(program, (program, ""))
        raise MissingDependency(
            f"{name} isn't installed, and this tool needs it.", program=program,
            hint=f"Install it with: {install}" if install else f"Install {name} and try again.")
    return found


def gs_output(path: Path) -> str:
    """Ghostscript's -sOutputFile argument for `path`. Ghostscript reads "%d" in the
    name as a page-number pattern (and a lone "%" as an error), so "%" is doubled."""
    return "-sOutputFile=" + str(path).replace("%", "%%")


def check_written(path: Path, program: str) -> None:
    """Raise ExternalToolError if `program` exited happily but wrote nothing to `path`."""
    if not Path(path).is_file() or Path(path).stat().st_size == 0:
        raise ExternalToolError(f"{program_name(program)} finished but wrote no output.",
                                program=program)


def _tail(text: str, lines: int = STDERR_TAIL_LINES) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])


def _kill(proc: subprocess.Popen) -> None:
    """Stop the program and everything it started (its own process group)."""
    for sig, wait in ((signal.SIGTERM, 2.0), (signal.SIGKILL, 5.0)):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            break
        try:
            proc.wait(timeout=wait)
            break
        except subprocess.TimeoutExpired:
            continue


def run_external(cmd: Sequence[str | os.PathLike], *, timeout: float,
                 progress: ProgressFn | None = None, message: str = "Working…",
                 ok_codes: Sequence[int] = (0,), env: Mapping[str, str] | None = None,
                 cwd: Path | None = None) -> ExternalResult:
    """Run `cmd` (a list; cmd[0] is looked up on PATH) and wait for it.

    Raises MissingDependency if the program isn't installed, ExternalToolError
    if it exits with a code not in `ok_codes` or runs longer than `timeout`
    seconds, and lets ToolCancelled from `progress` through (after killing it).
    """
    progress = progress or noop_progress
    args = [str(part) for part in cmd]
    args[0] = require_program(args[0])
    name = program_name(args[0])
    full_env = None if env is None else {**os.environ, **env}

    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                cwd=cwd, env=full_env, start_new_session=True)
        start = time.monotonic()
        try:
            while True:
                try:
                    proc.wait(timeout=POLL_SECONDS)
                    break
                except subprocess.TimeoutExpired:
                    pass
                if time.monotonic() - start > timeout:
                    _kill(proc)
                    raise ExternalToolError(
                        f"{name} took longer than {timeout:g} seconds and was stopped.",
                        program=args[0], hint="Try a smaller file, or fewer pages at a time.")
                progress(0, 0, message)            # may raise ToolCancelled
        except BaseException:
            if proc.poll() is None:
                _kill(proc)
            raise

        out.seek(0)
        err.seek(0)
        stdout = out.read().decode(errors="replace")
        stderr = err.read().decode(errors="replace")

    if proc.returncode not in ok_codes:
        tail = _tail(stderr) or _tail(stdout)
        raise ExternalToolError(
            f"{name} failed (exit code {proc.returncode}).", program=args[0],
            returncode=proc.returncode, stderr_tail=tail,
            hint=tail.splitlines()[-1] if tail else None)
    return ExternalResult(proc.returncode, stdout, stderr)
