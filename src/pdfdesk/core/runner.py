"""run_tool: the one entry point the CLI and the GUI both call.

It checks the inputs, converts the options, picks or checks the output path,
then calls the tool function. Tools themselves can assume their arguments are
valid (existing files of the right kind, typed options, a safe output path).
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pdfdesk.core.errors import InputError, OptionError, OutputError
from pdfdesk.core.progress import ProgressFn, noop_progress
from pdfdesk.core.registry import ToolSpec

_PDF_MAGIC = b"%PDF-"
_SNIFF_BYTES = 1024           # the PDF spec lets the header start a little late


@dataclass
class ToolResult:
    outputs: list[Path]       # always a list, even for single-file tools
    seconds: float


# ---- inputs -----------------------------------------------------------------

def check_inputs(spec: ToolSpec, inputs: Sequence[Path]) -> None:
    """Count, existence, extension and (for PDFs) the "%PDF-" header."""
    fs = spec.inputs
    n = len(inputs)
    if n < fs.min or (fs.max is not None and n > fs.max):
        raise InputError(f"{spec.name} needs {fs.describe_count()}, got {n}.")

    allowed = fs.extensions()
    for path in inputs:
        path = Path(path)
        if not path.exists():
            raise InputError(f"File not found: {path}")
        if not path.is_file():
            raise InputError(f"{path} is a folder, not a file.")
        if path.suffix.lower() not in allowed:
            noun = "PDF" if fs.kind == "pdf" else fs.kind
            raise InputError(f"{path.name} isn't a {noun} file.",
                             hint=f"{spec.name} accepts: {', '.join(allowed)}")
        if fs.kind == "pdf":
            try:
                with path.open("rb") as fh:
                    head = fh.read(_SNIFF_BYTES)
            except OSError as exc:
                raise InputError(f"Can't read {path.name}: {exc.strerror}.") from exc
            if _PDF_MAGIC not in head:
                raise InputError(f"{path.name} isn't really a PDF (its contents don't start "
                                 "like one), even though its name ends in .pdf.")


# ---- output -----------------------------------------------------------------

def default_output(spec: ToolSpec, inputs: Sequence[Path]) -> Path:
    """report.pdf → report-compress.pdf, or report-split/ for folder outputs.
    Adds " (2)", " (3)", … if that name is taken."""
    first = Path(inputs[0])
    stem = f"{first.stem}-{spec.id}"
    suffix = "" if spec.output_is_dir else spec.output.extensions()[0]
    candidate = first.with_name(stem + suffix)
    n = 2
    while candidate.exists():
        candidate = first.with_name(f"{stem} ({n}){suffix}")
        n += 1
    return candidate


def _same_file(a: Path, b: Path) -> bool:
    if a.resolve() == b.resolve():
        return True
    try:
        return a.exists() and b.exists() and a.samefile(b)   # hard links
    except OSError:
        return False


def check_output(spec: ToolSpec, inputs: Sequence[Path], output: Path, *,
                 overwrite: bool) -> None:
    """Refuse an output that is an input, sits in a missing folder, has the
    wrong type, or already exists (unless overwrite)."""
    output = Path(output)
    for src in inputs:
        if _same_file(Path(src), output):
            raise OutputError(f"The output can't be the same file as the input ({output.name}).",
                              hint="Choose a different output name.")

    parent = output.parent
    if not parent.is_dir():
        raise OutputError(f"The folder {parent} doesn't exist.")

    if spec.output_is_dir:
        if output.exists() and not output.is_dir():
            raise OutputError(f"{output} is a file, but {spec.name} writes a folder.")
        if output.is_dir() and not overwrite:
            raise OutputError(f"The folder {output} already exists.",
                              hint="Choose another name, or allow overwriting (--force); "
                                   "files with the same names are replaced.")
        return

    if output.is_dir():
        raise OutputError(f"{output} is a folder; give a file name.")
    allowed = spec.output.extensions()
    if output.suffix.lower() not in allowed:
        raise OutputError(f"The output name {output.name} should end in {allowed[0]}.")
    if output.exists() and not overwrite:
        raise OutputError(f"{output.name} already exists.",
                          hint="Choose another name, or allow overwriting (--force).")


# ---- options ----------------------------------------------------------------

def coerce_options(spec: ToolSpec, raw: Mapping[str, Any]) -> dict[str, Any]:
    """Convert raw CLI/GUI values to typed ones, fill defaults, reject unknown names.
    A value of None means "not given" (use the default)."""
    known = {opt.name for opt in spec.options}
    for name in raw:
        if name not in known:
            raise OptionError(f"{spec.name} has no option '{name}'.", option=name)

    values: dict[str, Any] = {}
    for opt in spec.options:
        given = raw.get(opt.name)
        if given is not None:
            values[opt.name] = opt.convert(given)
        elif opt.required:
            raise OptionError(f"{opt.label} is required.", option=opt.name)
        else:
            values[opt.name] = opt.default
    return values


# ---- run --------------------------------------------------------------------

def run_tool(spec: ToolSpec, inputs: Sequence[Path], output: Path | None = None,
             options: Mapping[str, Any] | None = None, *,
             progress: ProgressFn | None = None, overwrite: bool = False) -> ToolResult:
    """Validate everything, then run the tool. Raises PdfDeskError subclasses
    for anything the user can fix (including ToolCancelled)."""
    paths = [Path(p).expanduser() for p in inputs]
    check_inputs(spec, paths)
    values = coerce_options(spec, options or {})
    out = default_output(spec, paths) if output is None else Path(output).expanduser()
    check_output(spec, paths, out, overwrite=overwrite)

    src: Path | list[Path] = paths if spec.inputs.multiple else paths[0]
    start = time.perf_counter()
    result = spec.func(src, out, **values, progress=progress or noop_progress)
    seconds = time.perf_counter() - start

    outputs = [result] if isinstance(result, Path) else list(result)
    if not outputs or not all(isinstance(p, Path) for p in outputs):
        raise TypeError(f"Tool '{spec.id}' must return a Path or a list of Paths, got {result!r}")
    return ToolResult(outputs=outputs, seconds=seconds)
