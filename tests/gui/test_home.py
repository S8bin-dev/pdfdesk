"""HomePage: cards from the registry, category chips, search, choosing a tool."""

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402

from pdfdesk.core.registry import all_tools  # noqa: E402
from pdfdesk.gui.home import ALL, HomePage  # noqa: E402


@pytest.fixture
def home(qtbot, fake_tools):
    page = HomePage(fake_tools)
    qtbot.addWidget(page)
    page.resize(900, 700)
    page.show()
    qtbot.waitExposed(page)
    return page


def visible_sections(home):
    return [name for name, section in home.sections.items() if not section.isHidden()]


def test_one_card_per_tool_in_order(home, fake_tools):
    assert list(home.cards) == [t.id for t in fake_tools]
    assert home.visible_tool_ids() == [t.id for t in fake_tools]


def test_sections_and_chips_follow_category_order(home):
    expected = ["Organize", "Convert from PDF", "Edit", "Security"]   # no empty categories
    assert list(home.sections) == expected
    assert list(home.chips) == [ALL, *expected]
    assert home.category() == ALL


def test_built_from_the_real_registry(qtbot):
    tools = all_tools()
    page = HomePage(tools)
    qtbot.addWidget(page)
    assert len(page.cards) == len(tools) >= 6
    assert set(page.sections) == {t.category for t in tools}


def test_category_chip_filters(qtbot, home):
    qtbot.mouseClick(home.chips["Edit"], Qt.MouseButton.LeftButton)
    assert home.category() == "Edit"
    assert home.visible_tool_ids() == ["rotate"]
    assert visible_sections(home) == ["Edit"]

    qtbot.mouseClick(home.chips[ALL], Qt.MouseButton.LeftButton)
    assert len(home.visible_tool_ids()) == 5
    assert len(visible_sections(home)) == 4


def test_chips_are_exclusive(qtbot, home):
    qtbot.mouseClick(home.chips["Edit"], Qt.MouseButton.LeftButton)
    qtbot.mouseClick(home.chips["Organize"], Qt.MouseButton.LeftButton)
    assert [n for n, c in home.chips.items() if c.isChecked()] == ["Organize"]
    assert home.visible_tool_ids() == ["merge", "split"]


def test_search_filters_live(qtbot, home):
    qtbot.keyClicks(home.search, "merge")
    assert home.visible_tool_ids() == ["merge"]
    assert visible_sections(home) == ["Organize"]
    assert home.empty_state.isHidden()

    home.search.clear()
    assert len(home.visible_tool_ids()) == 5


def test_no_match_shows_empty_state(qtbot, home):
    qtbot.keyClicks(home.search, "xyzzy")
    assert home.visible_tool_ids() == []
    assert visible_sections(home) == []
    assert not home.empty_state.isHidden()
    assert "xyzzy" in home.empty_state.text()


def test_chip_and_search_combine(qtbot, home):
    home.set_category("Organize")
    qtbot.keyClicks(home.search, "several files")
    assert home.visible_tool_ids() == ["split"]

    home.search.setText("rotate")                       # exists, but not in Organize
    assert home.visible_tool_ids() == []
    assert "in Organize" in home.empty_state.text()


def test_clicking_a_card_chooses_the_tool(qtbot, home):
    with qtbot.waitSignal(home.tool_chosen, timeout=1000) as signal:
        qtbot.mouseClick(home.cards["merge"], Qt.MouseButton.LeftButton)
    assert signal.args == ["merge"]


def test_enter_on_a_focused_card_chooses_the_tool(qtbot, home):
    home.cards["rotate"].setFocus()
    with qtbot.waitSignal(home.tool_chosen, timeout=1000) as signal:
        qtbot.keyClick(home.cards["rotate"], Qt.Key.Key_Return)
    assert signal.args == ["rotate"]


def test_ctrl_f_focuses_search(qtbot, home):
    home.activateWindow()
    qtbot.waitActive(home)
    home.cards["merge"].setFocus()
    qtbot.keyClick(home.cards["merge"], Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert home.search.hasFocus()
