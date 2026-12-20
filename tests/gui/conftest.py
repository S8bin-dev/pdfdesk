"""GUI test setup.

Qt draws to an invisible "offscreen" screen by default, so GUI tests run without
a display and don't pop windows up. To watch them run on your real screen:

    QT_QPA_PLATFORM=xcb .venv/bin/pytest tests/gui -v

The variable must be set before pytest-qt creates the QApplication (on the
first test that uses `qtbot`); a conftest is imported before any test runs.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
