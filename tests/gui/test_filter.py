"""filter_tools: plain logic, no widgets needed."""

import pytest

from pdfdesk.gui.home import ALL, filter_tools


def ids(tools):
    return [t.id for t in tools]


def test_no_filter_returns_everything_in_order(fake_tools):
    assert ids(filter_tools(fake_tools)) == ids(fake_tools)
    assert ids(filter_tools(fake_tools, ALL, "   ")) == ids(fake_tools)


def test_category_only(fake_tools):
    assert ids(filter_tools(fake_tools, "Organize")) == ["merge", "split"]
    assert ids(filter_tools(fake_tools, "Optimize")) == []


@pytest.mark.parametrize("query, expected", [
    ("merge", ["merge"]),                 # name
    ("MeRgE", ["merge"]),                 # case-insensitive
    ("password", ["protect"]),            # description
    ("security", ["protect"]),            # category
    ("pdf-to", ["pdf-to-images"]),        # id
    ("pdf split", ["split"]),             # every word must match
    ("split password", []),
    ("nothing-like-this", []),
])
def test_query(fake_tools, query, expected):
    assert ids(filter_tools(fake_tools, ALL, query)) == expected


def test_category_and_query_combine(fake_tools):
    assert ids(filter_tools(fake_tools, "Organize", "pdf")) == ["merge", "split"]
    assert ids(filter_tools(fake_tools, "Organize", "several files")) == ["split"]
    assert ids(filter_tools(fake_tools, "Edit", "merge")) == []
