# GUI design: Phase 3 (PySide6)

> Status: **approved 2026-12-20**; 3a built the same day. Source of truth for how the GUI in `src/pdfdesk/gui/` is put together. Change this file when the design changes.

## Context
Phase 2 left 6 registered tools and a CLI generated from the registry. The GUI is generated from the same registry (`core/registry.py`), so a new tool never needs its own GUI code. Dependencies point one way only: `gui/` → `core/`. Tools run only through `runner.run_tool`, the same path the CLI uses.

## Sub-steps

| Step | Builds | Main pieces |
|---|---|---|
| **3a** ✓ | Window, home grid, filter and search, placeholder page, launchers, pytest-qt | `app.py`, `home.py`, `widgets/tool_card.py`, `widgets/flow_layout.py`, `tool_page.py` (placeholder) |
| 3b | Generic tool page | File list with drag-and-drop, reordering for multi-file tools, and a file dialog filtered by `FileSpec.extensions()`, checked by `runner.check_inputs`. Options form built from `OptionSpec` (the widget table in engine-design §3). Output field pre-filled by `runner.default_output`. Run stays disabled until required options are filled |
| 3c | `worker.py` + result screen | A QObject worker on a QThread calls `run_tool`. Its progress callback emits `progress(int,int,str)` and raises `ToolCancelled` on Cancel (engine D6). `finished(ToolResult)` / `failed(Exception)`. A `PdfDeskError` shows message + hint; anything else shows a details box. Overwriting asks first (engine D4). Result screen: Open, Show in folder, Use output in another tool |
| 3d | Theme | System/Light/Dark switch saved with `QSettings`, applied via `QStyleHints.setColorScheme` on the Fusion style |
| 3e | Polish + screenshot debugging | Done when all Phase 2 tools work from the GUI with drag-and-drop |

## 3a: what exists

| File | Contents |
|---|---|
| `gui/app.py` | `MainWindow(tools)`: a `QStackedWidget` with `home` and `tool_page`; `open_tool(id)`, `show_home()`. `build_main_window(tools=None)` (default: the whole registry). `main(argv=None)`: reuses or creates the `QApplication`, sets name/organisation "PDFDesk", desktop file name `pdfdesk`, Fusion style |
| `gui/__main__.py` | `python -m pdfdesk.gui` |
| `gui/home.py` | `filter_tools(tools, category, query)` (pure logic). `HomePage(tools)`: title + search, category chips (`chips`, `chip_group`), one section per category (`sections`) of cards (`cards`), `empty_state` label. Signal `tool_chosen(str)`. `category()`, `set_category()`, `visible_tool_ids()`, `focus_search()` |
| `gui/widgets/tool_card.py` | `ToolCard(spec)`: name, description, input hint, category accent colour (`CATEGORY_COLORS`). Fixed 240×124. Signal `activated(str)` on left click, Enter, Return or Space |
| `gui/widgets/flow_layout.py` | `FlowLayout`: wraps widgets into rows, skips hidden ones, supports height-for-width |
| `gui/tool_page.py` | `ToolPage`: Back button, category, name, description, "Takes …", placeholder text. `set_tool(spec)`. Signal `back_requested` (button, Esc, Alt+Left) |

Launch: `pdfdesk-gui` (`[project.gui-scripts]`; needs `pip install -e .` after changing `pyproject.toml`) or `python -m pdfdesk.gui`.

### Behaviour
- **Filtering:** chips are "All" plus every category that has tools. Search is live and case-insensitive, and every word must match the name, description, category or id. Chip and search combine. Cards are built once; filtering only hides them, and a section hides when it has no visible cards. With no match: "No tools [in Category] match "xyz"".
- **Navigation:** card → `tool_chosen(id)` → `MainWindow.open_tool` → stack shows the tool page. Window title: "Merge PDF — PDFDesk". Back returns home with the filter unchanged and focus on the card that was opened.
- **Keyboard:** Ctrl+F search, Tab through cards, Enter/Space open, Esc/Alt+Left back.
- **Style:** each page sets its own small stylesheet using palette roles (`palette(base)`, `palette(highlight)`, `palette(placeholder-text)`), so it follows light/dark.

### Lessons from building it
- **Window title:** with an application *display name* set, X11/Wayland add " — PDFDesk" to every title themselves, but the offscreen platform used by tests doesn't. So no display name is set; `MainWindow` writes the full title itself, and it's the same everywhere.
- **Stylesheet radius:** Qt ignores a `border-radius` larger than half the widget's height, so the chips have a fixed height (24 px + 2 px border = 2 × 13 px radius).
- **pytest-qt keeps weak references:** `qtbot.addWidget(w)` doesn't keep `w` alive. A fixture must also keep a reference to any parent widget it creates, or Qt deletes the parent and its children.

## Testing
- `.venv/bin/pytest tests/gui -v` runs headless: `tests/gui/conftest.py` sets `QT_QPA_PLATFORM=offscreen` unless it's already set. To watch the tests run on screen: `QT_QPA_PLATFORM=xcb .venv/bin/pytest tests/gui -v`.
- Fixtures `make_tool` / `fake_tools` give unregistered `ToolSpec`s, so GUI tests don't break as real tools are added; one test per page also builds from the real registry.
- `test_filter.py` (logic), `test_widgets.py` (card + flow layout), `test_home.py`, `test_app.py` (navigation, entry point, and a `python -m pdfdesk.gui` smoke run in a subprocess).
- `tests/test_core_no_qt.py` imports all of `pdfdesk.core` and `pdfdesk.cli` in a fresh process and fails if PySide6 or `pdfdesk.gui` got loaded.
- To see the layout without a display: render a widget with `QWidget.grab().save("shot.png")` under `QT_QPA_PLATFORM=offscreen` and look at the PNG.

## Decisions (approved 2026-12-20)
- **G1 Navigation:** one window with a `QStackedWidget`, not a window or dialog per tool.
- **G2 Card layout:** a wrapping flow layout, not a fixed column grid.
- **G3 Chips:** only categories that have tools.
- **G4 Search + chip:** combined (AND), live, multi-word; matches name, description, category and id.
- **G5 Card content:** text + category accent colour; icons wait for Phase 8.
- **G6 Look:** Fusion + palette-based stylesheets; the light/dark switch comes in 3d.
- **G7 Launch:** `pdfdesk-gui` + `python -m pdfdesk.gui`; no `pdfdesk gui` CLI subcommand, so the CLI never loads Qt.
- **G8 Placeholder:** `ToolPage` is the real class in minimal form, grown in 3b.
- **G9 Tests:** pytest-qt as a dev dependency, offscreen by default.
- **G10 Rule enforcement:** an automated "core and CLI never import Qt" test.
- **G11 Docs:** this file.
