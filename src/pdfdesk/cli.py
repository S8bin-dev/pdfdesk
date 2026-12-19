"""The `pdfdesk` command line, generated from the tool registry.

    pdfdesk list                                    # tools grouped by category
    pdfdesk merge a.pdf b.pdf -o out.pdf
    pdfdesk rotate scan.pdf --angle 90 --pages 2-4  # no -o → scan-rotate.pdf
    pdfdesk protect secret.pdf                      # prompts for the password

Exit codes: 0 ok · 1 user-fixable error · 2 usage error · 3 internal bug · 130 Ctrl+C.

Option values reach `run_tool` as the raw strings the user typed; the runner
converts and range-checks them, so the CLI and the GUI give the same messages.
"""

from __future__ import annotations

import argparse
import getpass
import inspect
import sys
import traceback
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from pdfdesk import __version__
from pdfdesk.core.errors import OptionError, PdfDeskError, ToolCancelled
from pdfdesk.core.options import REQUIRED, OptionSpec, Text
from pdfdesk.core.pages import PageSpec
from pdfdesk.core.progress import ProgressFn, noop_progress
from pdfdesk.core.registry import FileSpec, ToolSpec, all_tools, load_tools, tools_by_category
from pdfdesk.core.runner import run_tool

EXIT_OK = 0
EXIT_ERROR = 1          # a PdfDeskError: the user can fix it
EXIT_USAGE = 2          # argparse's own code for bad command lines
EXIT_BUG = 3
EXIT_INTERRUPTED = 130  # 128 + SIGINT, the shell convention

PROG = "pdfdesk"
BUILTIN_COMMANDS = frozenset({"list"})

_METAVARS = {int: "N", float: "X", str: "TEXT", PageSpec: "PAGES", Path: "FILE"}
_BAR_WIDTH = 24


# ---- parser -----------------------------------------------------------------

def _global_flags(*, in_subcommand: bool) -> argparse.ArgumentParser:
    """--debug/--quiet, accepted before *or* after the subcommand.

    In the subcommand copy the default is SUPPRESS, so a flag given before the
    subcommand isn't reset to False by the subparser."""
    default: Any = argparse.SUPPRESS if in_subcommand else False
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument("--debug", action="store_true", default=default,
                        help="show the full traceback for unexpected errors")
    parent.add_argument("--quiet", "-q", action="store_true", default=default,
                        help="no progress bar and no 'Saved …' line")
    return parent


def build_parser(tools: Iterable[ToolSpec]) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="PDFDesk: an offline PDF toolkit.",
        epilog=f"Run '{PROG} list' to see every tool, '{PROG} TOOL --help' for its options.",
        parents=[_global_flags(in_subcommand=False)],
    )
    parser.add_argument("--version", action="version", version=f"{PROG} {__version__}")

    subparsers = parser.add_subparsers(dest="command", metavar="TOOL")
    subparsers.add_parser("list", help="list the available tools",
                          parents=[_global_flags(in_subcommand=True)])
    for spec in tools:
        add_tool_command(subparsers, spec)
    return parser


def _input_metavar(fs: FileSpec) -> str:
    return "PDF" if fs.kind == "pdf" else fs.kind.upper()


def add_tool_command(subparsers: argparse._SubParsersAction, spec: ToolSpec) -> None:
    """One subcommand per tool: inputs, -o, --force, then the tool's options."""
    if spec.id in BUILTIN_COMMANDS:
        raise ValueError(f"Tool id '{spec.id}' clashes with the built-in '{PROG} {spec.id}' command")

    sub = subparsers.add_parser(
        spec.id,
        help=spec.description,
        description=inspect.getdoc(spec.func) or spec.description,
        parents=[_global_flags(in_subcommand=True)],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub.set_defaults(spec=spec)

    # The runner checks the exact count, with a clearer message than argparse.
    fs = spec.inputs
    sub.add_argument("inputs", nargs="+" if fs.multiple else None,
                     metavar=_input_metavar(fs), type=Path,
                     help=f"input: {fs.describe_count()}")

    what = "folder" if spec.output_is_dir else "file"
    sub.add_argument("-o", "--output", type=Path, metavar=what.upper(),
                     help=f"output {what} (default: derived from the first input's name)")
    sub.add_argument("--force", action="store_true",
                     help=f"overwrite the output {what} if it already exists")

    for opt in spec.options:
        add_option_argument(sub, opt)


def _option_help(opt: OptionSpec) -> str:
    parts = [opt.help] if opt.help else []
    if opt.required:
        if isinstance(opt.meta, Text) and opt.meta.secret:
            parts.append("asked for if left out")
        else:
            parts.append("required")
    elif opt.py_type is not bool and opt.default not in (None, ""):
        default = opt.default.text if isinstance(opt.default, PageSpec) else opt.default
        parts.append(f"default: {default}")
    return "; ".join(parts) or None  # type: ignore[return-value]


def add_option_argument(parser: argparse.ArgumentParser, opt: OptionSpec) -> None:
    """Map one OptionSpec to argparse, following the table in engine-design §3.

    Values stay strings (None = not given) and are converted by the runner."""
    kwargs: dict[str, Any] = {"dest": opt.name, "default": None, "help": _option_help(opt)}

    if opt.py_type is bool:
        kwargs["action"] = argparse.BooleanOptionalAction
        if opt.default is not REQUIRED:
            kwargs["help"] = ((opt.help + "; ") if opt.help else "") + (
                f"default: {'on' if opt.default else 'off'}")
    elif opt.choices is not None:
        kwargs["choices"] = opt.choices
    else:
        kwargs["metavar"] = _METAVARS[opt.py_type]

    secret = isinstance(opt.meta, Text) and opt.meta.secret
    if opt.required and not secret:
        kwargs["required"] = True

    parser.add_argument(opt.cli_flag, **kwargs)


# ---- progress ---------------------------------------------------------------

def cli_progress(done: int, total: int, message: str) -> None:
    """A one-line bar on stderr, redrawn in place. total == 0 → no percentage."""
    if total > 0:
        frac = min(max(done / total, 0.0), 1.0)
        filled = round(frac * _BAR_WIDTH)
        line = f"[{'#' * filled}{'-' * (_BAR_WIDTH - filled)}] {frac:4.0%}  {message}"
    else:
        line = f"[working…] {message}"
    sys.stderr.write("\r" + line + "\x1b[K")    # \x1b[K clears the rest of the line
    sys.stderr.flush()


def _clear_progress_line() -> None:
    sys.stderr.write("\r\x1b[K")
    sys.stderr.flush()


def _progress_for(args: argparse.Namespace) -> tuple[ProgressFn, bool]:
    """(callback, draws_on_terminal)"""
    if args.quiet or not sys.stderr.isatty():
        return noop_progress, False
    return cli_progress, True


# ---- commands ---------------------------------------------------------------

def _print_list() -> None:
    grouped = tools_by_category()
    if not grouped:
        print("No tools are installed yet.")
        return
    width = max(len(spec.id) for specs in grouped.values() for spec in specs)
    for i, (category, specs) in enumerate(grouped.items()):
        if i:
            print()
        print(f"{category}:")
        for spec in specs:
            print(f"  {spec.id:<{width}}  {spec.description}")


def _raw_options(spec: ToolSpec, args: argparse.Namespace) -> dict[str, Any]:
    """Option values as typed; secret required ones are prompted for when missing."""
    raw: dict[str, Any] = {}
    for opt in spec.options:
        value = getattr(args, opt.name)
        if value is None and opt.required and isinstance(opt.meta, Text) and opt.meta.secret:
            if not sys.stdin.isatty():
                raise OptionError(f"{opt.label} is required.", option=opt.name,
                                  hint=f"Pass it with {opt.cli_flag}, or run in a terminal "
                                       "to be asked for it.")
            value = getpass.getpass(f"{opt.label}: ")
        if value is not None:
            raw[opt.name] = value
    return raw


def _run(spec: ToolSpec, args: argparse.Namespace) -> int:
    inputs = args.inputs if isinstance(args.inputs, list) else [args.inputs]
    options = _raw_options(spec, args)
    progress, drawing = _progress_for(args)
    try:
        result = run_tool(spec, inputs, args.output, options,
                          progress=progress, overwrite=args.force)
    finally:
        if drawing:
            _clear_progress_line()

    if not args.quiet:
        if spec.output_is_dir:
            folder = result.outputs[0].parent
            n = len(result.outputs)
            print(f"Saved {n} file{'s' if n != 1 else ''} in {folder} ({result.seconds:.1f} s)")
        else:
            print(f"Saved {result.outputs[0]} ({result.seconds:.1f} s)")
    return EXIT_OK


def _report_error(exc: PdfDeskError) -> None:
    print(f"{PROG}: error: {exc.message}", file=sys.stderr)
    if exc.hint:
        print(f"hint: {exc.hint}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    """Entry point of the `pdfdesk` script; returns the exit code."""
    try:
        load_tools()
        parser = build_parser(all_tools())
        args = parser.parse_args(argv)
    except SystemExit as exc:          # --help, --version and usage errors
        return exc.code if isinstance(exc.code, int) else (EXIT_OK if exc.code is None else EXIT_USAGE)

    debug = args.debug
    try:
        if args.command is None:
            parser.print_help(sys.stderr)
            return EXIT_USAGE
        if args.command == "list":
            _print_list()
            return EXIT_OK
        return _run(args.spec, args)
    except ToolCancelled as exc:
        _report_error(exc)
        return EXIT_INTERRUPTED
    except PdfDeskError as exc:
        _report_error(exc)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print(f"\n{PROG}: cancelled.", file=sys.stderr)
        return EXIT_INTERRUPTED
    except Exception as exc:
        if debug:
            traceback.print_exc()
        else:
            print(f"{PROG}: Unexpected error: {type(exc).__name__}: {exc}", file=sys.stderr)
            print("This is a bug in PDFDesk. Run again with --debug for the full "
                  "traceback.", file=sys.stderr)
        return EXIT_BUG


if __name__ == "__main__":
    sys.exit(main())
