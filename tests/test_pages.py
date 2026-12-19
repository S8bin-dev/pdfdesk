"""PageSpec: parsing (syntax only) and resolving against a page count.

User-facing pages are 1-based; resolve() returns 0-based indexes.
"""

import pytest

from pdfdesk.core.errors import OptionError
from pdfdesk.core.pages import ALL, PageSpec

# (text, page_count, expected 0-based indexes)
RESOLVE_CASES = [
    # single pages
    ("1", 3, [0]),
    ("3", 3, [2]),
    # ranges
    ("1-3", 5, [0, 1, 2]),
    ("2-2", 5, [1]),
    ("8-", 10, [7, 8, 9]),
    ("3-", 3, [2]),
    # keywords
    ("all", 3, [0, 1, 2]),
    ("last", 4, [3]),
    ("odd", 5, [0, 2, 4]),
    ("even", 5, [1, 3]),
    ("ALL", 2, [0, 1]),       # keywords are case-insensitive
    (" Odd ", 4, [0, 2]),
    # lists keep the user's order
    ("1-3,5", 6, [0, 1, 2, 4]),
    ("5,1", 6, [4, 0]),
    ("last,1", 3, [2, 0]),
    ("8-,1-2", 9, [7, 8, 0, 1]),
    # duplicates are dropped (first occurrence wins)
    ("1,1,2", 3, [0, 1]),
    ("1-3,2", 3, [0, 1, 2]),
    ("3,1-3", 3, [2, 0, 1]),
    ("odd,all", 4, [0, 2, 1, 3]),
    # spaces are ignored everywhere; empty items are skipped
    (" 1 - 3 , 5 ", 5, [0, 1, 2, 4]),
    ("1,3,", 3, [0, 2]),
]


@pytest.mark.parametrize(("text", "count", "expected"), RESOLVE_CASES)
def test_resolve(text, count, expected):
    assert PageSpec.parse(text).resolve(count) == expected


# Syntax errors: caught by parse(), before the page count is known.
# (text, a fragment the message must contain)
PARSE_ERRORS = [
    ("", "at least one page"),
    ("   ", "at least one page"),
    (",", "at least one page"),
    ("0", "start at 1"),
    ("0-3", "start at 1"),
    ("5-2", "backwards"),
    ("abc", "'abc'"),
    ("-3", "'-3'"),
    ("1-2-3", "'1-2-3'"),
    ("1.5", "'1.5'"),
    ("first", "'first'"),
    ("2-last", "'2-last'"),
    ("1,x", "'x'"),
]


@pytest.mark.parametrize(("text", "fragment"), PARSE_ERRORS)
def test_parse_errors(text, fragment):
    with pytest.raises(OptionError) as exc:
        PageSpec.parse(text)
    assert fragment in str(exc.value)


# Errors that depend on the document: caught by resolve().
# (text, page_count, exact message)
RESOLVE_ERRORS = [
    ("10", 3, "Page 10 doesn't exist, the PDF has 3 pages"),
    ("2-10", 3, "Page 10 doesn't exist, the PDF has 3 pages"),
    ("8-", 3, "Page 8 doesn't exist, the PDF has 3 pages"),
    ("1,4", 3, "Page 4 doesn't exist, the PDF has 3 pages"),
    ("2", 1, "Page 2 doesn't exist, the PDF has 1 page"),
    ("even", 1, "'even' selects no pages in this PDF (it has 1 page)"),
    ("last", 0, "'last' selects no pages in this PDF (it has 0 pages)"),
]


@pytest.mark.parametrize(("text", "count", "message"), RESOLVE_ERRORS)
def test_resolve_errors(text, count, message):
    spec = PageSpec.parse(text)          # syntax is fine...
    with pytest.raises(OptionError) as exc:
        spec.resolve(count)              # ...but the document doesn't have those pages
    assert str(exc.value) == message


def test_parse_keeps_text_and_compares_by_value():
    spec = PageSpec.parse("  1-3, 5 ")
    assert spec.text == "1-3, 5"
    assert str(spec) == "1-3, 5"
    assert spec == PageSpec.parse("1-3, 5")


def test_constructor_validates_too():
    """Every PageSpec is valid, however it was built."""
    with pytest.raises(OptionError):
        PageSpec("5-2")


def test_all_constant():
    assert ALL == PageSpec.parse("all")
    assert ALL.resolve(4) == [0, 1, 2, 3]


def test_is_hashable_and_frozen():
    spec = PageSpec.parse("1-3")
    assert {spec: "ok"}[PageSpec.parse("1-3")] == "ok"
    with pytest.raises(AttributeError):
        spec.text = "5"  # type: ignore[misc]
