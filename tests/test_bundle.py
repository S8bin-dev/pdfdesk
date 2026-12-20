"""The PyInstaller bundle (Phase 8): scripts/check_bundle.py and, when it has
been built, the bundled command line itself.

Build it first to run the bundle tests (otherwise they skip):

    .venv/bin/python scripts/build_bundle.py
"""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pymupdf
import pytest

from tests.helpers import page_texts, requires_program

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("check_bundle", ROOT / "scripts" / "check_bundle.py")
check_bundle = importlib.util.module_from_spec(_spec)
sys.modules["check_bundle"] = check_bundle       # its dataclasses look themselves up there
_spec.loader.exec_module(check_bundle)

CLI = ROOT / "dist" / "pdfdesk" / "pdfdesk"
bundled = pytest.mark.skipif(not CLI.is_file(), reason="no bundle (scripts/build_bundle.py)")


def test_every_tool_has_a_bundle_check():
    assert check_bundle.missing_cases() == []
    tools = [case.tool for case in check_bundle.CASES]
    assert len(tools) == len(set(tools))


def test_samples_for_every_case(tmp_path):
    check_bundle.make_samples(tmp_path)
    for case in check_bundle.CASES:
        for name in case.inputs:
            assert (tmp_path / name).is_file(), (case.tool, name)


def test_missing_program_is_a_skip(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda program: None)
    case = check_bundle.Case("compress", ["a.pdf"], needs=("gs",))
    assert check_bundle.run_case(case, CLI, tmp_path, tmp_path) == ("skip", "gs not installed")


def test_redact_check_sees_leftover_text(tmp_path):
    leaky = tmp_path / "leaky.pdf"
    with pymupdf.open() as doc:
        doc.new_page().insert_text((72, 72), check_bundle.SECRET)
        doc.save(leaky)
    assert check_bundle.secret_gone([leaky]) == "the redacted text is still in the file"


def run_cli(*args: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run([str(CLI), *args], cwd=cwd, capture_output=True, text=True,
                          timeout=300)


@bundled
def test_bundled_cli_merges(make_pdf, tmp_path):
    make_pdf("a.pdf", pages=2)
    make_pdf("b.pdf", pages=1, text="B{n}")
    done = run_cli("merge", "a.pdf", "b.pdf", "-o", "out.pdf", "--quiet", cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    assert page_texts(tmp_path / "out.pdf") == ["Page 1", "Page 2", "B1"]


@bundled
@requires_program("gs")
def test_bundled_cli_runs_ghostscript(sample_pdf, tmp_path):
    # Ghostscript is a system program: this also proves the bundle's
    # LD_LIBRARY_PATH doesn't leak into it (pdfdesk.frozen).
    done = run_cli("compress", str(sample_pdf), "-o", "small.pdf", "--quiet", cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    assert page_texts(tmp_path / "small.pdf") == ["Page 1", "Page 2", "Page 3"]


@bundled
def test_bundled_cli_reports_errors_cleanly(tmp_path):
    (tmp_path / "broken.pdf").write_text("not a pdf")
    done = run_cli("rotate", "broken.pdf", cwd=tmp_path)
    assert done.returncode not in (0, 3)          # 3 would mean "a bug in PDFDesk"
    assert "Traceback" not in done.stderr
