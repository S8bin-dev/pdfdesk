import pickle
from pathlib import Path
from typing import Annotated, Literal

import pytest

from pdfdesk.core.errors import OptionError
from pdfdesk.core.options import REQUIRED, File, Number, Option, OptionSpec, Text
from pdfdesk.core.pages import ALL, PageSpec

# ---- from_hint: the type hint picks the option kind -------------------------


def test_plain_bool():
    spec = OptionSpec.from_hint("flatten", bool, False)
    assert (spec.py_type, spec.default, spec.required) == (bool, False, False)
    assert spec.cli_flag == "--flatten"
    assert spec.label == "Flatten"


def test_literal_becomes_choices():
    spec = OptionSpec.from_hint("level", Literal["low", "recommended", "extreme"], "recommended")
    assert spec.py_type is str
    assert spec.choices == ("low", "recommended", "extreme")


def test_annotated_number_keeps_meta():
    spec = OptionSpec.from_hint("angle", Annotated[int, Number(min=0, max=270, step=90)], 90)
    assert spec.py_type is int
    assert spec.meta == Number(min=0, max=270, step=90)


def test_no_default_is_required():
    spec = OptionSpec.from_hint("password", Annotated[str, Text(secret=True)])
    assert spec.required
    assert spec.default is REQUIRED
    assert spec.meta.secret


def test_label_and_flag_derived_from_name():
    spec = OptionSpec.from_hint("odd_only", bool, False)
    assert spec.label == "Odd only"
    assert spec.cli_flag == "--odd-only"


def test_explicit_label_and_help():
    spec = OptionSpec.from_hint("dpi", Annotated[int, Number(label="Resolution", help="Dots per inch")], 150)
    assert spec.label == "Resolution"
    assert spec.help == "Dots per inch"


def test_pagespec_and_path_types():
    assert OptionSpec.from_hint("pages", PageSpec, ALL).py_type is PageSpec
    assert OptionSpec.from_hint("image", Annotated[Path, File(kind="image")]).meta.kind == "image"


@pytest.mark.parametrize(("hint", "default", "fragment"), [
    (list, REQUIRED, "isn't supported"),
    (int | None, None, "isn't supported"),
    (Literal[1, 2], 1, "must all be strings"),
    (Annotated[str, Number(min=0)], "x", "can't annotate str"),
    (Annotated[int, Text()], 1, "can't annotate int"),
    (Annotated[str, File()], "x", "can't annotate str"),
    (Annotated[int, Number(), Number()], 1, "at most one"),
    (Annotated[int, Number(min=5, max=1)], 3, "min is greater than max"),
    (Literal["a", "b"], "c", "bad default"),
    (Annotated[int, Number(min=1)], 0, "bad default"),
])
def test_bad_hints_fail_with_type_error(hint, default, fragment):
    with pytest.raises(TypeError, match=fragment):
        OptionSpec.from_hint("opt", hint, default)


# ---- convert: raw CLI/GUI value → typed value -------------------------------

ANGLE = OptionSpec.from_hint("angle", Annotated[int, Number(min=0, max=270, step=90)], 90)
OPACITY = OptionSpec.from_hint("opacity", Annotated[float, Number(min=0, max=1)], 0.3)
LEVEL = OptionSpec.from_hint("level", Literal["low", "high"], "low")
FLAG = OptionSpec.from_hint("flatten", bool, False)
TEXT = OptionSpec.from_hint("text", str)
PAGES = OptionSpec.from_hint("pages", PageSpec, ALL)
IMAGE = OptionSpec.from_hint("image", Annotated[Path, File(kind="image")])


@pytest.mark.parametrize(("spec", "raw", "expected"), [
    (ANGLE, 90, 90),
    (ANGLE, "180", 180),
    (ANGLE, " 0 ", 0),
    (ANGLE, 270.0, 270),
    (OPACITY, 0.5, 0.5),
    (OPACITY, "1", 1.0),
    (OPACITY, 0, 0.0),
    (LEVEL, "high", "high"),
    (FLAG, True, True),
    (FLAG, "yes", True),
    (FLAG, "OFF", False),
    (FLAG, "0", False),
    (TEXT, "CONFIDENTIAL", "CONFIDENTIAL"),
    (PAGES, "1-3, 5", PageSpec("1-3, 5")),
    (PAGES, ALL, ALL),
    (IMAGE, "logo.png", Path("logo.png")),
])
def test_convert_ok(spec, raw, expected):
    assert spec.convert(raw) == expected


@pytest.mark.parametrize(("spec", "raw", "message"), [
    (ANGLE, 300, "Angle must be between 0 and 270 (got 300)."),
    (ANGLE, -90, "Angle must be between 0 and 270 (got -90)."),
    (ANGLE, 45, "Angle must go in steps of 90 from 0 (got 45)."),
    (ANGLE, "ninety", "Angle must be a whole number (got 'ninety')."),
    (ANGLE, "9.5", "Angle must be a whole number (got '9.5')."),
    (ANGLE, True, "Angle must be a whole number (got 'True')."),
    (OPACITY, 1.5, "Opacity must be between 0 and 1 (got 1.5)."),
    (OPACITY, "nan", "Opacity must be a number (got 'nan')."),
    (OPACITY, "abc", "Opacity must be a number (got 'abc')."),
    (LEVEL, "medium", "Level must be one of: low, high (got 'medium')."),
    (FLAG, "maybe", "Flatten must be yes or no (got 'maybe')."),
    (TEXT, "", "Text is required."),
    (TEXT, "   ", "Text is required."),
    (TEXT, None, "Text is required."),
    (TEXT, 5, "Text must be text."),
    (PAGES, "5-2", "'5-2' goes backwards; write it as 2-5."),
    (IMAGE, "", "Image must be a file path."),
])
def test_convert_errors(spec, raw, message):
    with pytest.raises(OptionError) as exc:
        spec.convert(raw)
    assert str(exc.value) == message
    assert exc.value.option == spec.name


def test_one_sided_limits():
    at_least = OptionSpec.from_hint("every", Annotated[int, Number(min=1)], 1)
    at_most = OptionSpec.from_hint("quality", Annotated[int, Number(max=100)], 80)
    with pytest.raises(OptionError, match="Every must be at least 1"):
        at_least.convert(0)
    with pytest.raises(OptionError, match="Quality must be at most 100"):
        at_most.convert(101)


def test_float_step_is_only_a_gui_hint():
    spec = OptionSpec.from_hint("opacity", Annotated[float, Number(min=0, max=1, step=0.1)], 0.3)
    assert spec.convert(0.33) == 0.33


def test_markers_are_keyword_only():
    with pytest.raises(TypeError):
        Number(0, 270)  # type: ignore[misc]
    assert Option().label is None


def test_required_survives_pickling():
    """Specs go to the GUI's worker process by pickle; `is REQUIRED` must still hold."""
    assert pickle.loads(pickle.dumps(REQUIRED)) is REQUIRED
    spec = OptionSpec.from_hint("pages", PageSpec)
    assert pickle.loads(pickle.dumps(spec)).required
