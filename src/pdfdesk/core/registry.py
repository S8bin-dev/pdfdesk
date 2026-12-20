"""The tool registry: every tool is a function decorated with `@tool(...)`.

The CLI and the GUI are generated from what's stored here, so adding a tool
means writing one decorated function plus its tests:

    @tool(name="Merge PDF", category="Organize", inputs="pdf+", output="pdf")
    def merge(srcs: list[Path], output: Path, *, progress: ProgressFn | None = None) -> Path:
        \"\"\"Combine several PDFs into one, in the order given.\"\"\"

Mistakes in a tool's definition raise TypeError/ValueError when its module is
imported, not when a user clicks Run.
"""

from __future__ import annotations

import importlib
import inspect
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar, get_type_hints

from pdfdesk.core.errors import InputError
from pdfdesk.core.options import REQUIRED, OptionSpec

CATEGORIES = ("Organize", "Optimize", "Convert to PDF", "Convert from PDF", "Edit", "Security")

# File kinds and the extensions they accept. Grows as tools need it.
KINDS: dict[str, tuple[str, ...]] = {
    "pdf": (".pdf",),
    "image": (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"),
    "word": (".doc", ".docx", ".odt", ".rtf"),
    "powerpoint": (".ppt", ".pptx", ".odp"),
    "excel": (".xls", ".xlsx", ".ods"),
    "html": (".html", ".htm"),
    # Output kinds with exactly one extension, for tools that write that format.
    "docx": (".docx",),
    "pptx": (".pptx",),
    "xlsx": (".xlsx",),
    "markdown": (".md",),
}

# How a kind is named in messages ("1 Word file"); default: the kind itself.
KIND_NOUNS: dict[str, str] = {
    "pdf": "PDF", "word": "Word", "powerpoint": "PowerPoint", "excel": "Excel",
    "html": "HTML", "docx": "Word", "pptx": "PowerPoint", "xlsx": "Excel",
    "markdown": "Markdown",
}

# Modules that define tools, imported by load_tools(). Add each new one here.
TOOL_MODULES: tuple[str, ...] = (
    "pdfdesk.core.organize",
    "pdfdesk.core.edit",
    "pdfdesk.core.convert_to",
    "pdfdesk.core.convert_from",
    "pdfdesk.core.optimize",
    "pdfdesk.core.security",
)

# Option names that would clash with the runner or with CLI flags.
RESERVED_OPTION_NAMES = frozenset({"output", "force", "help", "debug", "quiet", "version"})

F = TypeVar("F", bound=Callable[..., Any])

_FILESPEC = re.compile(r"([a-z]+)(?:(\+)|\{(\d+)(?:(,)(\d*))?\})?")


# ---- FileSpec ---------------------------------------------------------------

@dataclass(frozen=True)
class FileSpec:
    """How many files of which kind: "pdf", "pdf+", "pdf{2}", "pdf{2,}", "image{1,3}"."""

    kind: str
    min: int
    max: int | None            # None = unlimited

    @classmethod
    def parse(cls, text: str) -> FileSpec:
        match = _FILESPEC.fullmatch(text.strip())
        if not match:
            raise ValueError(f"Bad file spec {text!r} (expected e.g. 'pdf', 'pdf+', 'pdf{{2,}}')")
        kind, plus, lo, comma, hi = match.groups()
        if kind not in KINDS:
            raise ValueError(f"Unknown file kind {kind!r} in {text!r} "
                             f"(known: {', '.join(KINDS)})")
        if plus:
            low, high = 1, None
        elif lo is None:
            low, high = 1, 1
        else:
            low = int(lo)
            high = low if comma is None else (int(hi) if hi else None)
        if low < 1 or (high is not None and high < low):
            raise ValueError(f"Bad file count in {text!r}")
        return cls(kind, low, high)

    @property
    def multiple(self) -> bool:
        return self.max != 1

    def extensions(self) -> tuple[str, ...]:
        return KINDS[self.kind]

    @property
    def noun(self) -> str:
        """ "PDF", "Word", "image": how the kind is named in messages."""
        return KIND_NOUNS.get(self.kind, self.kind)

    def describe_count(self) -> str:
        """For error messages: "1 PDF file", "at least 2 PDF files", "1 or more image files"."""
        noun = self.noun
        if self.max == self.min:
            count = str(self.min)
        elif self.max is None and self.min == 1:
            count = "1 or more"
        elif self.max is None:
            count = f"at least {self.min}"
        else:
            count = f"{self.min} to {self.max}"
        plural = "" if count == "1" else "s"
        return f"{count} {noun} file{plural}"


# ---- ToolSpec ---------------------------------------------------------------

@dataclass(frozen=True)
class ToolSpec:
    id: str                         # "merge", "remove-pages": CLI subcommand and GUI key
    name: str                       # "Merge PDF": GUI card title
    category: str
    description: str                # first line of the docstring
    inputs: FileSpec
    output: FileSpec                # multiple → the output is a folder
    options: tuple[OptionSpec, ...]
    func: Callable[..., Path | list[Path]]

    @property
    def output_is_dir(self) -> bool:
        return self.output.multiple

    def option(self, name: str) -> OptionSpec:
        for opt in self.options:
            if opt.name == name:
                return opt
        raise KeyError(name)


_REGISTRY: dict[str, ToolSpec] = {}


def _options_from_signature(func: Callable[..., Any], where: str) -> tuple[OptionSpec, ...]:
    """Check `(src, output, *, <options…>, progress=None)` and build the OptionSpecs."""
    params = list(inspect.signature(func).parameters.values())
    positional = (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)

    if len(params) < 2 or any(p.kind not in positional or p.default is not p.empty
                              for p in params[:2]):
        raise TypeError(f"{where}: must start with two positional parameters (src, output)")

    try:
        hints = get_type_hints(func, include_extras=True)
    except Exception as exc:
        raise TypeError(f"{where}: can't resolve type hints: {exc}") from exc

    options: list[OptionSpec] = []
    has_progress = False
    for p in params[2:]:
        if p.kind is not inspect.Parameter.KEYWORD_ONLY:
            raise TypeError(f"{where}: '{p.name}' must be keyword-only (put it after '*'); "
                            "*args and **kwargs aren't allowed")
        if p.name == "progress":
            if p.default is not None:
                raise TypeError(f"{where}: 'progress' must default to None")
            has_progress = True
            continue
        if p.name in RESERVED_OPTION_NAMES:
            raise TypeError(f"{where}: option name '{p.name}' is reserved")
        if p.name not in hints:
            raise TypeError(f"{where}: option '{p.name}' needs a type hint")
        default = REQUIRED if p.default is p.empty else p.default
        options.append(OptionSpec.from_hint(p.name, hints[p.name], default))

    if not has_progress:
        raise TypeError(f"{where}: needs a keyword-only 'progress: ProgressFn | None = None'")
    return tuple(options)


def tool(*, name: str, category: str, inputs: str, output: str,
         id: str | None = None) -> Callable[[F], F]:
    """Register a tool. Returns the function unchanged, so tests can call it directly."""
    if category not in CATEGORIES:
        raise ValueError(f"Tool '{name}': unknown category {category!r} "
                         f"(use one of {', '.join(CATEGORIES)})")
    in_spec = FileSpec.parse(inputs)
    out_spec = FileSpec.parse(output)

    def decorate(func: F) -> F:
        tool_id = id or func.__name__.replace("_", "-")
        where = f"Tool '{tool_id}' ({func.__module__}.{func.__qualname__})"

        existing = _REGISTRY.get(tool_id)
        if existing is not None and (existing.func.__module__, existing.func.__qualname__) != (
                func.__module__, func.__qualname__):   # same function re-imported is fine
            raise ValueError(f"{where}: id already used by "
                             f"{existing.func.__module__}.{existing.func.__qualname__}")

        doc = inspect.getdoc(func)
        if not doc:
            raise TypeError(f"{where}: needs a docstring (its first line is the description)")

        _REGISTRY[tool_id] = ToolSpec(
            id=tool_id,
            name=name,
            category=category,
            description=doc.splitlines()[0].strip(),
            inputs=in_spec,
            output=out_spec,
            options=_options_from_signature(func, where),
            func=func,
        )
        return func

    return decorate


# ---- lookup -----------------------------------------------------------------

def get_tool(tool_id: str) -> ToolSpec:
    try:
        return _REGISTRY[tool_id]
    except KeyError:
        raise InputError(f"Unknown tool '{tool_id}'.",
                         hint="Run 'pdfdesk list' to see the available tools.") from None


def all_tools() -> list[ToolSpec]:
    """Every registered tool, ordered by CATEGORIES, then by name."""
    return sorted(_REGISTRY.values(),
                  key=lambda t: (CATEGORIES.index(t.category), t.name.lower()))


def tools_by_category() -> dict[str, list[ToolSpec]]:
    """Categories in CATEGORIES order; categories with no tools are left out."""
    grouped: dict[str, list[ToolSpec]] = {}
    for spec in all_tools():
        grouped.setdefault(spec.category, []).append(spec)
    return grouped


def load_tools() -> None:
    """Import every tool module so its @tool decorators run. Safe to call repeatedly."""
    for module in TOOL_MODULES:
        importlib.import_module(module)
