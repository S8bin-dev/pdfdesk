"""Tool options: the type hint picks the widget.

A tool declares options as keyword-only parameters. Plain type hints do most
of the work; `Annotated[..., Number(...)]` etc. only add a label, help or limits:

    angle: Annotated[int, Number(min=0, max=270, step=90)] = 90
    level: Literal["low", "recommended", "extreme"] = "recommended"
    password: Annotated[str, Text(secret=True)]          # no default = required

`OptionSpec.from_hint` turns one parameter into an `OptionSpec`; the CLI and
GUI are generated from those.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal, get_args, get_origin

from pdfdesk.core.errors import OptionError
from pdfdesk.core.pages import PageSpec


class _Required:
    """Sentinel: the option has no default and must be given."""

    def __repr__(self) -> str:
        return "REQUIRED"

    def __reduce__(self) -> str:
        # Pickle by name, so a spec sent to a worker process still has
        # `default is REQUIRED` (a copy of the object would not be).
        return "REQUIRED"


REQUIRED: Any = _Required()

SUPPORTED_TYPES = (bool, int, float, str, PageSpec, Path)


# ---- metadata markers used inside Annotated[...] ---------------------------

@dataclass(frozen=True, kw_only=True)
class Option:
    label: str | None = None       # default: "odd_only" → "Odd only"
    help: str = ""                 # CLI --help and GUI tooltip


@dataclass(frozen=True, kw_only=True)
class Number(Option):
    min: float | None = None
    max: float | None = None
    step: float | None = None      # ints must land on min + k*step; floats: GUI increment only


@dataclass(frozen=True, kw_only=True)
class Text(Option):
    secret: bool = False
    multiline: bool = False
    placeholder: str = ""


@dataclass(frozen=True, kw_only=True)
class File(Option):
    kind: str = "pdf"


# Which marker may annotate which type.
_MARKER_TYPES: dict[type[Option], tuple[type, ...]] = {
    Number: (int, float),
    Text: (str,),
    File: (Path,),
}

_TRUE = {"true", "yes", "on", "1"}
_FALSE = {"false", "no", "off", "0"}


def _fmt(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else str(x)


# ---- OptionSpec -------------------------------------------------------------

@dataclass(frozen=True)
class OptionSpec:
    """One option of a tool, as the registry stores it."""

    name: str                                   # "odd_only"
    py_type: type                               # bool | int | float | str | PageSpec | Path
    default: Any = REQUIRED
    choices: tuple[str, ...] | None = None      # from Literal[...]
    meta: Option = Option()

    # -- building from a signature --

    @classmethod
    def from_hint(cls, name: str, hint: Any, default: Any = REQUIRED) -> OptionSpec:
        """Build from a resolved type hint (use get_type_hints(include_extras=True)).

        Raises TypeError for a hint the option table doesn't support: that's a
        programming mistake, caught when the @tool decorator runs.
        """
        meta: Option = Option()
        if get_origin(hint) is Annotated:
            hint, *extras = get_args(hint)
            markers = [e for e in extras if isinstance(e, Option)]
            if len(markers) > 1:
                raise TypeError(f"Option '{name}': use at most one option marker, got {markers}")
            if markers:
                meta = markers[0]

        choices: tuple[str, ...] | None = None
        if get_origin(hint) is Literal:
            choices = get_args(hint)
            if not choices or not all(isinstance(c, str) for c in choices):
                raise TypeError(f"Option '{name}': Literal choices must all be strings")
            hint = str
        elif hint not in SUPPORTED_TYPES:
            supported = ", ".join(t.__name__ for t in SUPPORTED_TYPES)
            raise TypeError(f"Option '{name}': type {hint!r} isn't supported "
                            f"(use {supported} or Literal[...])")

        allowed = _MARKER_TYPES.get(type(meta))
        if allowed is not None and hint not in allowed:
            raise TypeError(f"Option '{name}': {type(meta).__name__}(...) "
                            f"can't annotate {hint.__name__}")
        if choices is not None and type(meta) is not Option:
            raise TypeError(f"Option '{name}': a Literal option only takes Option(label=, help=)")
        if isinstance(meta, Number) and None not in (meta.min, meta.max) and meta.min > meta.max:
            raise TypeError(f"Option '{name}': Number min is greater than max")

        spec = cls(name=name, py_type=hint, default=default, choices=choices, meta=meta)
        if default is not REQUIRED:
            try:
                spec.convert(default)
            except OptionError as exc:
                raise TypeError(f"Option '{name}': bad default {default!r}: {exc}") from None
        return spec

    # -- derived metadata --

    @property
    def label(self) -> str:
        return self.meta.label or self.name.replace("_", " ").capitalize()

    @property
    def help(self) -> str:
        return self.meta.help

    @property
    def cli_flag(self) -> str:
        return "--" + self.name.replace("_", "-")

    @property
    def required(self) -> bool:
        return self.default is REQUIRED

    # -- converting user input --

    def convert(self, raw: Any) -> Any:
        """Turn a raw CLI/GUI value into the typed value; raises OptionError."""
        if raw is None or raw is REQUIRED:
            raise self._error(f"{self.label} is required.")

        if self.choices is not None:
            if raw not in self.choices:
                raise self._error(f"{self.label} must be one of: {', '.join(self.choices)} "
                                  f"(got '{raw}').")
            return raw

        t = self.py_type
        if t is bool:
            return self._to_bool(raw)
        if t is int:
            return self._check_number(self._to_int(raw))
        if t is float:
            return self._check_number(self._to_float(raw))
        if t is str:
            if not isinstance(raw, str):
                raise self._error(f"{self.label} must be text.")
            if self.required and not raw.strip():
                raise self._error(f"{self.label} is required.")
            return raw
        if t is PageSpec:
            if isinstance(raw, PageSpec):
                return raw
            if not isinstance(raw, str):
                raise self._error(f"{self.label} must be a page list like 1-3, 5.")
            try:
                return PageSpec.parse(raw)
            except OptionError as exc:
                raise self._error(exc.message, hint=exc.hint) from None
        if t is Path:
            if not isinstance(raw, (str, Path)) or str(raw).strip() == "":
                raise self._error(f"{self.label} must be a file path.")
            return Path(raw).expanduser()
        raise AssertionError(f"unhandled option type {t!r}")   # from_hint prevents this

    def _error(self, message: str, *, hint: str | None = None) -> OptionError:
        return OptionError(message, option=self.name, hint=hint)

    def _to_bool(self, raw: Any) -> bool:
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, str) and raw.strip().lower() in _TRUE | _FALSE:
            return raw.strip().lower() in _TRUE
        raise self._error(f"{self.label} must be yes or no (got '{raw}').")

    def _to_int(self, raw: Any) -> int:
        if isinstance(raw, bool):
            raise self._error(f"{self.label} must be a whole number (got '{raw}').")
        if isinstance(raw, int):
            return raw
        if isinstance(raw, float) and raw.is_integer():
            return int(raw)
        if isinstance(raw, str):
            try:
                return int(raw.strip())
            except ValueError:
                pass
        raise self._error(f"{self.label} must be a whole number (got '{raw}').")

    def _to_float(self, raw: Any) -> float:
        value: float | None = None
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            value = float(raw)
        elif isinstance(raw, str):
            try:
                value = float(raw.strip())
            except ValueError:
                pass
        if value is None or not math.isfinite(value):
            raise self._error(f"{self.label} must be a number (got '{raw}').")
        return value

    def _check_number(self, value: int | float) -> int | float:
        meta = self.meta
        if not isinstance(meta, Number):
            return value
        lo, hi = meta.min, meta.max
        if (lo is not None and value < lo) or (hi is not None and value > hi):
            if lo is not None and hi is not None:
                limit = f"between {_fmt(lo)} and {_fmt(hi)}"
            elif lo is not None:
                limit = f"at least {_fmt(lo)}"
            else:
                limit = f"at most {_fmt(hi)}"
            raise self._error(f"{self.label} must be {limit} (got {_fmt(value)}).")
        if self.py_type is int and meta.step:
            base = lo if lo is not None else 0
            if (value - base) % meta.step != 0:
                raise self._error(f"{self.label} must go in steps of {_fmt(meta.step)} "
                                  f"from {_fmt(base)} (got {_fmt(value)}).")
        return value
