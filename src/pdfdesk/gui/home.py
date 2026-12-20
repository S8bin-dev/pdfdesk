"""The home page: tool cards grouped by category, a category filter and a search box."""

from __future__ import annotations

from collections.abc import Iterable

from pdfdesk.core.registry import ToolSpec

ALL = "All"     # the category chip that shows every category


def _haystack(spec: ToolSpec) -> str:
    return " ".join((spec.name, spec.description, spec.category, spec.id)).lower()


def filter_tools(tools: Iterable[ToolSpec], category: str = ALL,
                 query: str = "") -> list[ToolSpec]:
    """The tools in `category` (or all) whose text contains every word of `query`.

    Case-insensitive; words can match the name, description, category or id.
    Order is kept.
    """
    words = query.lower().split()
    return [spec for spec in tools
            if (category == ALL or spec.category == category)
            and all(word in _haystack(spec) for word in words)]
