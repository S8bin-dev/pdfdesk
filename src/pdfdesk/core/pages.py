"""Page ranges: "1-3, 5, 8-", "last", "all", "odd", "even".

User-facing pages are 1-based; everything returned to code is 0-based.
`PageSpec.parse` checks syntax only (the page count isn't known yet);
`resolve(page_count)` checks the pages exist and returns indexes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from pdfdesk.core.errors import OptionError

KEYWORDS = ("all", "odd", "even", "last")
_RANGE = re.compile(r"(\d+)(?:-(\d*))?")   # "5", "1-3", "8-"
_SYNTAX_HELP = "Use numbers like 5, ranges like 1-3 or 8-, or all, odd, even, last."

# One parsed item: a keyword, or (start, end) 1-based inclusive, end None = to the end.
_Item = str | tuple[int, int | None]


def _plural(n: int) -> str:
    return f"{n} page" if n == 1 else f"{n} pages"


def _parse_items(text: str) -> list[_Item]:
    compact = re.sub(r"\s+", "", text).lower()
    items: list[_Item] = []
    for part in compact.split(","):
        if not part:
            continue                              # "1,3," → skip the empty item
        if part in KEYWORDS:
            items.append(part)
            continue
        match = _RANGE.fullmatch(part)
        if not match:
            raise OptionError(f"'{part}' isn't a page or a page range.", hint=_SYNTAX_HELP)
        start = int(match.group(1))
        if match.group(2) is None:                # "5"
            end: int | None = start
        elif match.group(2) == "":                # "8-"
            end = None
        else:                                     # "1-3"
            end = int(match.group(2))
        if start == 0 or end == 0:
            raise OptionError(f"'{part}': pages start at 1.")
        if end is not None and end < start:
            raise OptionError(f"'{part}' goes backwards; write it as {end}-{start}.")
        items.append((start, end))
    if not items:
        raise OptionError("Enter at least one page, e.g. 1-3, 5.", hint=_SYNTAX_HELP)
    return items


@dataclass(frozen=True)
class PageSpec:
    """A validated page selection. Build it with `PageSpec.parse(text)`."""

    text: str

    def __post_init__(self) -> None:
        _parse_items(self.text)                   # every PageSpec is valid syntax

    @classmethod
    def parse(cls, text: str) -> PageSpec:
        return cls(text.strip())

    def __str__(self) -> str:
        return self.text

    def resolve(self, page_count: int) -> list[int]:
        """0-based indexes in the user's order, duplicates dropped."""
        chosen: dict[int, None] = {}              # dict keeps insertion order
        for item in _parse_items(self.text):
            if item == "all":
                pages = range(1, page_count + 1)
            elif item == "odd":
                pages = range(1, page_count + 1, 2)
            elif item == "even":
                pages = range(2, page_count + 1, 2)
            elif item == "last":
                pages = range(page_count, page_count + 1) if page_count else range(0)
            else:
                start, end = item
                last_wanted = start if end is None else end
                if last_wanted > page_count:
                    raise OptionError(
                        f"Page {last_wanted} doesn't exist, the PDF has {_plural(page_count)}")
                pages = range(start, (page_count if end is None else end) + 1)
            for page in pages:
                chosen.setdefault(page - 1)
        if not chosen:
            raise OptionError(
                f"'{self.text}' selects no pages in this PDF (it has {_plural(page_count)})")
        return list(chosen)


ALL = PageSpec("all")
