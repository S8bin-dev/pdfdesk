"""core/external.py: finding programs, running them, timeouts and cancel.

The "external programs" here are small Python scripts run with this
interpreter, so the tests need nothing installed."""

from __future__ import annotations

import os
import sys
import time

import pytest

from pdfdesk.core import external
from pdfdesk.core.errors import ExternalToolError, MissingDependency, ToolCancelled
from pdfdesk.core.external import require_program, run_external

PY = sys.executable


def test_gs_output_escapes_percent(tmp_path):
    assert external.gs_output(tmp_path / "a 100%d.pdf") == f"-sOutputFile={tmp_path}/a 100%%d.pdf"


def test_check_written_refuses_an_empty_file(tmp_path):
    empty = tmp_path / "empty.pdf"
    empty.touch()
    with pytest.raises(ExternalToolError, match="Ghostscript finished but wrote no output"):
        external.check_written(empty, "gs")
    with pytest.raises(ExternalToolError):
        external.check_written(tmp_path / "missing.pdf", "gs")
    empty.write_bytes(b"%PDF")
    external.check_written(empty, "gs")                        # fine: something was written


def test_require_program_finds_one_on_path():
    assert require_program("sh").endswith("/sh")


def test_missing_program_says_how_to_install(monkeypatch):
    monkeypatch.setattr(external.shutil, "which", lambda name: None)
    with pytest.raises(MissingDependency, match="Ghostscript isn't installed") as err:
        require_program("gs")
    assert err.value.program == "gs"
    assert err.value.hint == "Install it with: sudo apt install ghostscript"


def test_unknown_missing_program():
    with pytest.raises(MissingDependency, match="no-such-program-xyz isn't installed"):
        run_external(["no-such-program-xyz"], timeout=5)


def test_output_is_captured(progress_log):
    result = run_external([PY, "-c", "import sys; print('out'); print('err', file=sys.stderr)"],
                          timeout=30, progress=progress_log)
    assert (result.returncode, result.stdout.strip(), result.stderr.strip()) == (0, "out", "err")


def test_lots_of_output_does_not_hang():
    result = run_external([PY, "-c", "print('x' * 2_000_000)"], timeout=30)
    assert len(result.stdout) > 2_000_000


def test_failure_reports_the_end_of_stderr():
    script = "import sys\nfor i in range(40): print(f'line {i}', file=sys.stderr)\nsys.exit(3)"
    with pytest.raises(ExternalToolError, match=r"failed \(exit code 3\)") as err:
        run_external([PY, "-c", script], timeout=30)
    tail = err.value.stderr_tail.splitlines()
    assert tail[-1] == "line 39" and len(tail) == external.STDERR_TAIL_LINES
    assert err.value.returncode == 3
    assert err.value.hint == "line 39"


def test_other_ok_codes():
    assert run_external([PY, "-c", "raise SystemExit(2)"], timeout=30, ok_codes=(0, 2)).returncode == 2


def test_progress_is_busy_while_waiting(progress_log):
    run_external([PY, "-c", "import time; time.sleep(0.8)"], timeout=30,
                 progress=progress_log, message="Squeezing")
    assert progress_log.calls and set(progress_log.calls) == {(0, 0, "Squeezing")}


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _sleeper(tmp_path):
    """A program that writes its pid, starts a child that writes its pid, then sleeps."""
    script = (f"import os, subprocess, sys, time\n"
              f"open(r'{tmp_path / 'pid'}', 'w').write(str(os.getpid()))\n"
              f"subprocess.Popen([sys.executable, '-c', "
              f"\"import os, time; open(r'{tmp_path / 'child'}', 'w').write(str(os.getpid())); "
              f"time.sleep(60)\"])\n"
              f"time.sleep(60)\n")
    return [PY, "-c", script]


def _wait_for(path, seconds=10.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if path.exists() and path.read_text():
            return int(path.read_text())
        time.sleep(0.05)
    raise AssertionError(f"{path} never appeared")


def test_cancel_kills_the_program_and_its_children(tmp_path):
    calls = []

    def progress(done, total, message):
        calls.append(message)
        if (tmp_path / "child").exists() and (tmp_path / "child").read_text():
            raise ToolCancelled()

    start = time.monotonic()
    with pytest.raises(ToolCancelled):
        run_external(_sleeper(tmp_path), timeout=60, progress=progress)
    assert time.monotonic() - start < 15
    pid, child = _wait_for(tmp_path / "pid"), _wait_for(tmp_path / "child")
    time.sleep(0.2)
    assert not _pid_alive(pid)
    assert not _pid_alive(child)


def test_timeout_stops_the_program(tmp_path):
    with pytest.raises(ExternalToolError, match="took longer than 1 seconds"):
        run_external(_sleeper(tmp_path), timeout=1)
    pid = _wait_for(tmp_path / "pid")
    time.sleep(0.2)
    assert not _pid_alive(pid)
