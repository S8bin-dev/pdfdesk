"""ToolCard and FlowLayout."""

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtCore import QRect, Qt  # noqa: E402
from PySide6.QtWidgets import QWidget  # noqa: E402

from pdfdesk.gui.widgets.flow_layout import FlowLayout  # noqa: E402
from pdfdesk.gui.widgets.tool_card import ToolCard, input_hint  # noqa: E402

# ---- ToolCard ---------------------------------------------------------------


@pytest.fixture
def merge_card(qtbot, make_tool):
    card = ToolCard(make_tool("merge", "Merge PDF", "Organize", "Combine PDFs.",
                              inputs="pdf{2,}"))
    qtbot.addWidget(card)
    card.show()
    return card


def test_card_shows_name_description_and_input_hint(merge_card):
    assert merge_card.title.text() == "Merge PDF"
    assert merge_card.description.text() == "Combine PDFs."
    assert merge_card.hint.text() == "At least 2 PDF files"
    assert merge_card.toolTip() == "Combine PDFs."
    assert merge_card.accessibleName() == "Merge PDF"


@pytest.mark.parametrize("inputs, expected", [
    ("pdf", "1 PDF file"),
    ("image+", "1 or more image files"),
])
def test_input_hint(make_tool, inputs, expected):
    assert input_hint(make_tool("x", "X", "Edit", inputs=inputs)) == expected


def test_click_emits_tool_id(qtbot, merge_card):
    with qtbot.waitSignal(merge_card.activated, timeout=1000) as signal:
        qtbot.mouseClick(merge_card, Qt.MouseButton.LeftButton)
    assert signal.args == ["merge"]


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space],
                         ids=["return", "enter", "space"])
def test_keyboard_activates(qtbot, merge_card, key):
    with qtbot.waitSignal(merge_card.activated, timeout=1000) as signal:
        qtbot.keyClick(merge_card, key)
    assert signal.args == ["merge"]


def test_right_click_and_other_keys_do_nothing(qtbot, merge_card):
    with qtbot.assertNotEmitted(merge_card.activated):
        qtbot.mouseClick(merge_card, Qt.MouseButton.RightButton)
        qtbot.keyClick(merge_card, Qt.Key.Key_A)


def test_card_takes_keyboard_focus(merge_card):
    assert merge_card.focusPolicy() == Qt.FocusPolicy.StrongFocus


# ---- FlowLayout -------------------------------------------------------------


@pytest.fixture
def flow(qtbot):
    """A FlowLayout with five 100×50 boxes and 10 px spacing.

    `container` is yielded too: qtbot only holds a weak reference, and if Python
    dropped the container, Qt would delete it together with the boxes.
    """
    container = QWidget()
    qtbot.addWidget(container)
    layout = FlowLayout(container, spacing=10)
    boxes = []
    for _ in range(5):
        box = QWidget()
        box.setFixedSize(100, 50)
        layout.addWidget(box)
        boxes.append(box)
    container.show()
    yield layout, boxes
    del container


def test_flow_wraps_to_width(flow):
    layout, boxes = flow
    layout.setGeometry(QRect(0, 0, 350, 200))           # room for 3 per row
    assert [b.pos().toTuple() for b in boxes] == [(0, 0), (110, 0), (220, 0), (0, 60), (110, 60)]
    assert layout.heightForWidth(350) == 110
    assert layout.heightForWidth(1000) == 50             # all on one row
    assert layout.heightForWidth(100) == 5 * 50 + 4 * 10  # one per row


def test_flow_skips_hidden_widgets(flow):
    layout, boxes = flow
    boxes[0].hide()
    boxes[1].hide()
    layout.setGeometry(QRect(0, 0, 350, 200))
    assert [b.pos().toTuple() for b in boxes[2:]] == [(0, 0), (110, 0), (220, 0)]
    assert layout.heightForWidth(350) == 50


def test_flow_item_access(flow):
    layout, boxes = flow
    assert layout.count() == 5
    assert layout.itemAt(0).widget() is boxes[0]
    assert layout.itemAt(5) is None
    assert layout.takeAt(0).widget() is boxes[0]
    assert layout.count() == 4
