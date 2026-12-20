"""The home page: tool cards grouped by category, a category filter and a search box."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from pdfdesk.core.registry import CATEGORIES, ToolSpec
from pdfdesk.gui.widgets.flow_layout import FlowLayout
from pdfdesk.gui.widgets.menu_button import MenuButton
from pdfdesk.gui.widgets.tool_card import ToolCard

ALL = "All"     # the category chip that shows every category

HOME_QSS = """
QLabel#homeTitle { font-size: 18pt; font-weight: bold; }
QLabel#homeSubtitle { color: palette(placeholder-text); }
QLabel#sectionHeader { font-size: 12pt; font-weight: bold; }
QLabel#emptyState { color: palette(placeholder-text); font-size: 11pt; padding: 40px; }
QPushButton#chip {
    border: 1px solid palette(mid);
    border-radius: 13px;            /* Qt ignores a radius over half the height: */
    min-height: 24px;               /* 24 + 2 px border = 26 = 2 × 13 */
    max-height: 24px;
    padding: 0 14px;
    background: palette(button);
}
QPushButton#chip:hover { border-color: palette(highlight); }
QPushButton#chip:checked {
    background: palette(highlight);
    color: palette(highlighted-text);
    border-color: palette(highlight);
}
"""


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


class HomePage(QWidget):
    """Every tool as a card, grouped by category. Emits `tool_chosen(tool_id)`.

    Built once from `tools` (normally `registry.all_tools()`); filtering only
    shows and hides cards, so the chosen filter survives a trip to a tool page.
    """

    tool_chosen = Signal(str)

    def __init__(self, tools: Sequence[ToolSpec], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setStyleSheet(HOME_QSS)
        self._tools = list(tools)
        categories = [c for c in CATEGORIES if any(t.category == c for t in self._tools)]

        # ---- header: title + search ----
        title = QLabel("PDFDesk")
        title.setObjectName("homeTitle")
        subtitle = QLabel("Every tool works offline, on this computer.")
        subtitle.setObjectName("homeSubtitle")
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText("Search tools…  (Ctrl+F)")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(280)
        self.search.textChanged.connect(self._apply_filter)

        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(title)
        titles.addWidget(subtitle)
        self.menu_button = MenuButton()          # the main window sets its menu
        header = QHBoxLayout()
        header.addLayout(titles, 1)
        header.addWidget(self.search, 0, Qt.AlignmentFlag.AlignBottom)
        header.addWidget(self.menu_button, 0, Qt.AlignmentFlag.AlignTop)

        # ---- category chips ----
        self.chip_group = QButtonGroup(self)
        self.chip_group.setExclusive(True)
        self.chips: dict[str, QPushButton] = {}
        chip_bar = QHBoxLayout()
        chip_bar.setSpacing(8)
        for name in (ALL, *categories):
            chip = QPushButton(name)
            chip.setObjectName("chip")
            chip.setCheckable(True)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            self.chip_group.addButton(chip)
            self.chips[name] = chip
            chip_bar.addWidget(chip)
        chip_bar.addStretch(1)
        self.chips[ALL].setChecked(True)
        self.chip_group.buttonToggled.connect(self._chip_toggled)

        # ---- sections of cards, in a scroll area ----
        self.cards: dict[str, ToolCard] = {}
        self.sections: dict[str, QWidget] = {}
        content = QWidget()
        sections = QVBoxLayout(content)
        sections.setContentsMargins(0, 0, 0, 0)
        sections.setSpacing(24)
        for category in categories:
            section = QWidget()
            column = QVBoxLayout(section)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(10)
            heading = QLabel(category)
            heading.setObjectName("sectionHeader")
            column.addWidget(heading)
            grid = QWidget()
            flow = FlowLayout(grid, spacing=12)
            for spec in (t for t in self._tools if t.category == category):
                card = ToolCard(spec)
                card.activated.connect(self.tool_chosen)
                flow.addWidget(card)
                self.cards[spec.id] = card
            column.addWidget(grid)
            sections.addWidget(section)
            self.sections[category] = section

        self.empty_state = QLabel()
        self.empty_state.setObjectName("emptyState")
        self.empty_state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_state.setWordWrap(True)
        self.empty_state.hide()
        sections.addWidget(self.empty_state)
        sections.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidget(content)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        page = QVBoxLayout(self)
        page.setContentsMargins(24, 20, 24, 0)
        page.setSpacing(16)
        page.addLayout(header)
        page.addLayout(chip_bar)
        page.addWidget(scroll, 1)

        QShortcut(QKeySequence.StandardKey.Find, self, self.focus_search)

    # ---- public ----
    def category(self) -> str:
        checked = self.chip_group.checkedButton()
        return checked.text() if checked else ALL

    def set_category(self, name: str) -> None:
        self.chips[name].setChecked(True)          # triggers _apply_filter

    def visible_tool_ids(self) -> list[str]:
        """Ids of the cards the current filter shows, in page order."""
        return [tool_id for tool_id, card in self.cards.items() if not card.isHidden()]

    def focus_search(self) -> None:
        self.search.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search.selectAll()

    # ---- filtering ----
    def _chip_toggled(self, button: QAbstractButton, checked: bool) -> None:
        if checked:
            self._apply_filter()

    def _apply_filter(self) -> None:
        category, query = self.category(), self.search.text().strip()
        shown = {spec.id for spec in filter_tools(self._tools, category, query)}
        for tool_id, card in self.cards.items():
            card.setHidden(tool_id not in shown)
        for name, section in self.sections.items():
            section.setHidden(not any(card.spec.category == name and tool_id in shown
                                      for tool_id, card in self.cards.items()))
        if shown:
            self.empty_state.hide()
        else:
            where = "" if category == ALL else f" in {category}"
            self.empty_state.setText(f"No tools{where} match \u201c{query}\u201d.")
            self.empty_state.show()
