"""The CLI, tested through dummy tools registered in an empty registry."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Annotated, Literal

import pytest

from pdfdesk import __version__, cli
from pdfdesk.core.errors import ToolCancelled
from pdfdesk.core.options import Number, Text
from pdfdesk.core.pages import ALL, PageSpec
from pdfdesk.core.progress import ProgressFn
from pdfdesk.core.registry import all_tools, tool

# What the last dummy run received, so tests can check option conversion.
CALLS: list[dict] = []


@pytest.fixture
def dummy_tools(clean_registry):
    """Registers 'stamp' (one PDF in, every option type), 'join' (pdf+ in) and
    'boom' (raises a bug) in an empty registry."""
    CALLS.clear()

    @tool(name="Stamp PDF", category="Edit", inputs="pdf", output="pdf")
    def stamp(src: Path, output: Path, *,
              text: str,
              angle: Annotated[int, Number(min=0, max=270, step=90,
                                           help="rotation in degrees")] = 90,
              opacity: Annotated[float, Number(min=0, max=1)] = 0.3,
              flatten: bool = False,
              level: Literal["low", "high"] = "low",
              pages: PageSpec = ALL,
              progress: ProgressFn | None = None) -> Path:
        """Stamp text on pages.

        A longer explanation that only shows up in --help."""
        CALLS.append(dict(src=src, text=text, angle=angle, opacity=opacity,
                          flatten=flatten, level=level, pages=pages))
        progress(1, 1, "Page 1 of 1")
        shutil.copyfile(src, output)
        return output

    @tool(name="Join PDF", category="Organize", inputs="pdf+", output="pdf")
    def join(srcs: list[Path], output: Path, *,
             password: Annotated[str, Text(secret=True)],
             progress: ProgressFn | None = None) -> Path:
        """Join PDFs."""
        CALLS.append(dict(srcs=srcs, password=password))
        shutil.copyfile(srcs[0], output)
        return output

    @tool(name="Boom", category="Edit", inputs="pdf", output="pdf")
    def boom(src: Path, output: Path, *, progress: ProgressFn | None = None) -> Path:
        """Always fails with a bug."""
        raise RuntimeError("kaboom")


def run(capsys, *argv: str) -> tuple[int, str, str]:
    code = cli.main(list(argv))
    out, err = capsys.readouterr()
    return code, out, err


# ---- parser -----------------------------------------------------------------

def test_parser_maps_option_types(dummy_tools):
    parser = cli.build_parser(all_tools())
    args = parser.parse_args(["stamp", "a.pdf", "--text", "hi", "--angle", "180",
                              "--flatten", "--level", "high", "--pages", "1-2"])
    assert args.spec.id == "stamp"
    assert args.inputs == Path("a.pdf")
    assert (args.text, args.angle, args.flatten, args.level, args.pages) == (
        "hi", "180", True, "high", "1-2")       # raw strings: the runner converts
    assert args.opacity is None                 # not given → runner uses the default

    args = parser.parse_args(["stamp", "a.pdf", "--text", "x", "--no-flatten"])
    assert args.flatten is False


def test_parser_multiple_inputs(dummy_tools):
    args = cli.build_parser(all_tools()).parse_args(["join", "a.pdf", "b.pdf", "--password", "p"])
    assert args.inputs == [Path("a.pdf"), Path("b.pdf")]


def test_tool_id_clashing_with_builtin_command_is_refused(clean_registry):
    @tool(name="List", category="Edit", inputs="pdf", output="pdf", id="list")
    def lister(src: Path, output: Path, *, progress: ProgressFn | None = None) -> Path:
        """Nope."""

    with pytest.raises(ValueError, match="clashes"):
        cli.build_parser(all_tools())


# ---- global commands --------------------------------------------------------

def test_version(capsys):
    code, out, _ = run(capsys, "--version")
    assert code == 0
    assert out.strip() == f"pdfdesk {__version__}"


def test_no_command_prints_help_and_is_a_usage_error(capsys, dummy_tools):
    code, _, err = run(capsys)
    assert code == 2
    assert "usage: pdfdesk" in err


def test_list_groups_by_category(capsys, dummy_tools):
    code, out, _ = run(capsys, "list")
    assert code == 0
    assert out.index("Organize:") < out.index("Edit:")       # CATEGORIES order
    assert "join   Join PDFs." in out
    assert "stamp  Stamp text on pages." in out


def test_list_empty(capsys, clean_registry):
    code, out, _ = run(capsys, "list")
    assert code == 0
    assert "No tools" in out


def test_tool_help_shows_docstring_and_options(capsys, dummy_tools):
    code, out, _ = run(capsys, "stamp", "--help")
    assert code == 0
    assert "A longer explanation" in out
    assert "rotation in degrees" in out and "default: 90" in out
    assert "--flatten, --no-flatten" in out
    assert "{low,high}" in out


def test_unknown_tool_is_usage_error(capsys, dummy_tools):
    code, _, err = run(capsys, "frobnicate", "a.pdf")
    assert code == 2
    assert "invalid choice" in err


# ---- running a tool ---------------------------------------------------------

def test_run_with_default_output(capsys, dummy_tools, sample_pdf):
    code, out, err = run(capsys, "stamp", str(sample_pdf), "--text", "hi", "--angle", "180",
                         "--opacity", "0.5", "--flatten", "--level", "high", "--pages", "2-3")
    assert code == 0, err
    expected = sample_pdf.with_name("sample-stamp.pdf")
    assert expected.exists()
    assert f"Saved {expected}" in out
    assert CALLS == [dict(src=sample_pdf, text="hi", angle=180, opacity=0.5, flatten=True,
                          level="high", pages=PageSpec.parse("2-3"))]


def test_run_uses_defaults(capsys, dummy_tools, sample_pdf):
    assert run(capsys, "stamp", str(sample_pdf), "--text", "hi")[0] == 0
    assert CALLS[0] | {"src": None} == dict(src=None, text="hi", angle=90, opacity=0.3,
                                            flatten=False, level="low", pages=ALL)


def test_run_with_explicit_output_and_force(capsys, dummy_tools, sample_pdf, tmp_path):
    out_pdf = tmp_path / "out.pdf"
    assert run(capsys, "stamp", str(sample_pdf), "--text", "x", "-o", str(out_pdf))[0] == 0
    assert out_pdf.exists()

    code, _, err = run(capsys, "stamp", str(sample_pdf), "--text", "x", "-o", str(out_pdf))
    assert code == 1
    assert "already exists" in err and "hint:" in err and "--force" in err

    code, _, _ = run(capsys, "stamp", str(sample_pdf), "--text", "x", "-o", str(out_pdf),
                     "--force")
    assert code == 0


def test_quiet_prints_nothing(capsys, dummy_tools, sample_pdf):
    code, out, err = run(capsys, "stamp", str(sample_pdf), "--text", "x", "--quiet")
    assert (code, out, err) == (0, "", "")


def test_global_flags_work_before_and_after_the_tool(capsys, dummy_tools, sample_pdf, tmp_path):
    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    assert run(capsys, "--quiet", "stamp", str(sample_pdf), "--text", "x", "-o", str(a)) == (0, "", "")
    assert run(capsys, "stamp", str(sample_pdf), "--text", "x", "-o", str(b), "-q") == (0, "", "")


def test_bad_option_value_is_user_error(capsys, dummy_tools, sample_pdf):
    code, _, err = run(capsys, "stamp", str(sample_pdf), "--text", "x", "--angle", "45")
    assert code == 1
    assert "pdfdesk: error: Angle must go in steps of 90" in err
    assert not sample_pdf.with_name("sample-stamp.pdf").exists()


def test_bad_choice_is_usage_error(capsys, dummy_tools, sample_pdf):
    code, _, err = run(capsys, "stamp", str(sample_pdf), "--text", "x", "--level", "max")
    assert code == 2
    assert "invalid choice" in err


def test_missing_required_option_is_usage_error(capsys, dummy_tools, sample_pdf):
    code, _, err = run(capsys, "stamp", str(sample_pdf))
    assert code == 2
    assert "--text" in err


def test_missing_input_file(capsys, dummy_tools, tmp_path):
    code, _, err = run(capsys, "stamp", str(tmp_path / "nope.pdf"), "--text", "x")
    assert code == 1
    assert "File not found" in err


def test_fake_pdf_is_refused(capsys, dummy_tools, tmp_path):
    fake = tmp_path / "fake.pdf"
    fake.write_text("hello")
    code, _, err = run(capsys, "stamp", str(fake), "--text", "x")
    assert code == 1
    assert "isn't really a PDF" in err


# ---- secret options ---------------------------------------------------------

def test_secret_option_from_flag(capsys, dummy_tools, make_pdf):
    a, b = make_pdf("a.pdf"), make_pdf("b.pdf")
    assert run(capsys, "join", str(a), str(b), "--password", "s3cret")[0] == 0
    assert CALLS == [dict(srcs=[a, b], password="s3cret")]


def test_secret_option_prompts_in_a_terminal(capsys, monkeypatch, dummy_tools, sample_pdf):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    prompts = []
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt: prompts.append(prompt) or "typed")
    assert run(capsys, "join", str(sample_pdf))[0] == 0
    assert prompts == ["Password: "]
    assert CALLS[0]["password"] == "typed"


def test_secret_option_without_terminal_is_user_error(capsys, monkeypatch, dummy_tools,
                                                      sample_pdf):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    code, _, err = run(capsys, "join", str(sample_pdf))
    assert code == 1
    assert "Password is required" in err and "--password" in err


# ---- failures ---------------------------------------------------------------

def test_bug_is_exit_3_without_traceback(capsys, dummy_tools, sample_pdf):
    code, _, err = run(capsys, "boom", str(sample_pdf))
    assert code == 3
    assert "Unexpected error: RuntimeError: kaboom" in err
    assert "Traceback" not in err


@pytest.mark.parametrize("where", ["before", "after"])
def test_bug_with_debug_shows_traceback(capsys, dummy_tools, sample_pdf, where):
    argv = ["boom", str(sample_pdf)]
    argv = ["--debug", *argv] if where == "before" else [*argv, "--debug"]
    code, _, err = run(capsys, *argv)
    assert code == 3
    assert "Traceback" in err and "kaboom" in err


def test_cancel_and_ctrl_c_exit_130(capsys, monkeypatch, dummy_tools, sample_pdf):
    def cancelled(*a, **k):
        raise ToolCancelled()

    monkeypatch.setattr(cli, "run_tool", cancelled)
    assert run(capsys, "stamp", str(sample_pdf), "--text", "x")[0] == 130

    def interrupted(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "run_tool", interrupted)
    code, _, err = run(capsys, "stamp", str(sample_pdf), "--text", "x")
    assert code == 130
    assert "cancelled" in err


# ---- progress bar -----------------------------------------------------------

def test_cli_progress_draws_a_bar(capsys):
    cli.cli_progress(1, 4, "Page 1 of 4")
    err = capsys.readouterr().err
    assert err.startswith("\r[######------------------]  25%  Page 1 of 4")
    cli.cli_progress(0, 0, "Compressing")
    assert "[working…] Compressing" in capsys.readouterr().err


# ---- python -m pdfdesk ------------------------------------------------------

def test_python_dash_m():
    result = subprocess.run([sys.executable, "-m", "pdfdesk", "--version"],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0
    assert result.stdout.strip() == f"pdfdesk {__version__}"
