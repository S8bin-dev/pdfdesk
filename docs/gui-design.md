# GUI design: Phase 3 (PySide6)

> Status: **approved 2026-12-20**; 3a and 3b built the same day. Source of truth for how the GUI in `src/pdfdesk/gui/` is put together. Change this file when the design changes.

## Context
Phase 2 left 6 registered tools and a CLI generated from the registry. The GUI is generated from the same registry (`core/registry.py`), so a new tool never needs its own GUI code. Dependencies point one way only: `gui/` → `core/`. Tools run only through `runner.run_tool`, the same path the CLI uses.

## Sub-steps

| Step | Builds | Main pieces |
|---|---|---|
| **3a** ✓ | Window, home grid, filter and search, placeholder page, launchers, pytest-qt | `app.py`, `home.py`, `widgets/tool_card.py`, `widgets/flow_layout.py`, `tool_page.py` (placeholder) |
| **3b** ✓ | Generic tool page | `option_widgets.py`, `widgets/file_list.py`, `widgets/output_picker.py`, `messages.py`, `tool_page.py`. Run works, synchronously with a busy cursor |
| 3c | `worker.py` + result screen | Move `ToolPage.run` onto a QObject worker on a QThread calling `run_tool`. Its progress callback emits `progress(int,int,str)` and raises `ToolCancelled` on Cancel (engine D6). `finished(ToolResult)` / `failed(Exception)`, shown with the existing `messages.show_error`. Result screen: Open, Show in folder, Use output in another tool |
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
| `gui/tool_page.py` | `ToolPage` (grown in 3b, below): Back button, category, name, description, "Takes …". `set_tool(spec)`. Signal `back_requested` (button, Esc, Alt+Left) |

Launch: `pdfdesk-gui` (`[project.gui-scripts]`; needs `pip install -e .` after changing `pyproject.toml`) or `python -m pdfdesk.gui`.

### Behaviour
- **Filtering:** chips are "All" plus every category that has tools. Search is live and case-insensitive, and every word must match the name, description, category or id. Chip and search combine. Cards are built once; filtering only hides them, and a section hides when it has no visible cards. With no match: "No tools [in Category] match "xyz"".
- **Navigation:** card → `tool_chosen(id)` → `MainWindow.open_tool` → stack shows the tool page. Window title: "Merge PDF — PDFDesk". Back returns home with the filter unchanged and focus on the card that was opened.
- **Keyboard:** Ctrl+F search, Tab through cards, Enter/Space open, Esc/Alt+Left back.
- **Style:** each page sets its own small stylesheet using palette roles (`palette(base)`, `palette(highlight)`, `palette(placeholder-text)`), so it follows light/dark.

### Lessons from building it
- **Window title:** with an application *display name* set, X11/Wayland add " — PDFDesk" to every title themselves, but the offscreen platform used by tests doesn't. So no display name is set; `MainWindow` writes the full title itself, and it's the same everywhere.
- **Stylesheet radius:** Qt ignores a `border-radius` larger than half the widget's height, so the chips have a fixed height (24 px + 2 px border = 2 × 13 px radius).
- **pytest-qt keeps weak references:** `qtbot.addWidget(w)` doesn't keep `w` alive. A fixture must also keep a reference to any parent widget it creates, or Qt deletes the parent and its children. The same applies to `make_widget(...).editor`: keep the parent in a variable.

## 3b: the generic tool page

Page layout, top to bottom: header → **Files** → **Options** (only if the tool has any) → **Save to** → status line + **Run**. Everything is built from the `ToolSpec`; no tool has page code of its own.

| File | Contents |
|---|---|
| `gui/option_widgets.py` | `create_option_widget(opt)` picks the widget from the type hint (engine-design §3 table): bool→QCheckBox, Literal→QComboBox, int/float→Q(Double)SpinBox with `Number` limits (±1 000 000 if none), str→QLineEdit / QPlainTextEdit / password, PageSpec→QLineEdit, Path→QLineEdit + Browse…. Every widget: `editor`, `raw_value()` (None = blank = "not given"), `set_raw_value()`, `changed`. `option_error(opt, raw)` = the CLI's message via `OptionSpec.convert`. `OptionForm(options)`: rows of label + widget + help + inline error; `raw_values()`, `errors()`, `is_valid()`, `show_error(name, msg)`, `changed`, `validity_changed(bool)`. `file_filter(kind)` |
| `gui/widgets/file_list.py` | `FileList(FileSpec)`: list + Add files…/Choose file…, Remove, Move up/down (multi only), Clear, and a "Skipped: …" note. `add_paths()` skips the wrong kind, folders, missing files, duplicates and files over the maximum; a single-file tool replaces its file. Drops from outside add files; dragging inside reorders. `paths()`, `count_ok()`, `files_changed`. `local_paths(mime)` |
| `gui/widgets/output_picker.py` | `OutputPicker(spec)`: field + Change… (Save dialog with `DontConfirmOverwrite`, or a folder picker that keeps the folder name). `suggest(path)` is ignored once `user_chosen` (typed or picked); `path()`, `reset()`, `changed` |
| `gui/messages.py` | `error_box` / `show_error(parent, exc)`: a `PdfDeskError` as message + hint; anything else as "Unexpected error" with the traceback in Details. `confirm_overwrite(parent, path, is_dir)` (default No) |
| `gui/tool_page.py` | `set_tool(spec)` builds the body (reopening the **same** tool keeps what was entered). `problems()` lists what blocks Run (file count, option errors, blank output); Run's tooltip shows them all, and the status line shows the first one, else the last result, else "Ready.". Files changing → `output.suggest(default_output(...))`. Drops anywhere on the page go to the file list. `run()` (button or Ctrl+Enter): `confirm_overwrite` if the output exists → busy cursor → `run_tool` → "Saved x.pdf (0.1 s)." and the next free name suggested; on error `show_error`, plus the inline message when it's an `OptionError` naming a field |

### Lessons from building 3b
- **External drops vs internal reordering:** `QListWidget`'s `InternalMove` mode rejects drops from the file manager, so `_DropList` checks `event.source()`: drops from outside carry `file://` URLs and are added, anything else goes to Qt's own move.
- **`textEdited` vs `textChanged`:** `textEdited` fires only for the user's typing, never for `setText()`. That's how the output field tells "the user chose this" from "we suggested this".
- **Short values don't stretch:** numbers and choices keep their natural width (`_set_editor(stretch=False)`). A single-file list is one row high.
- **Labels are tool metadata:** a bad label ("Dpi") is fixed in the tool's signature (`Number(label="DPI")`), which also fixes the CLI's messages.
- **Images to PDF turns A4 sideways for landscape images** (`convert_to.py`), so tests compare orientation-aware sizes.

## Testing
- `.venv/bin/pytest tests/gui -v` runs headless: `tests/gui/conftest.py` sets `QT_QPA_PLATFORM=offscreen` unless it's already set. To watch the tests run on screen: `QT_QPA_PLATFORM=xcb .venv/bin/pytest tests/gui -v`.
- Fixtures `make_tool` / `fake_tools` give unregistered `ToolSpec`s, so GUI tests don't break as real tools are added; one test per page also builds from the real registry.
- `test_filter.py` (logic), `test_widgets.py` (card + flow layout), `test_home.py`, `test_app.py` (navigation, entry point, and a `python -m pdfdesk.gui` smoke run in a subprocess).
- 3b: `test_option_widgets.py` (each option kind; a form for every registered tool), `test_file_list.py` (filtering, reordering, a synthetic `QDropEvent`), `test_output_picker.py`, `test_tool_page.py` (when Run is allowed; a page for every registered tool), `test_run.py` (each of the 6 tools end to end through the GUI, replace prompt, user errors and bugs). Dialogs are never opened in tests: `QFileDialog.*` and `messages.show_error` / `confirm_overwrite` are monkeypatched.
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
- **G12 Run in 3b:** works now, synchronously with a busy cursor; 3c moves it to a worker thread.
- **G13 Output:** a pre-filled field that follows the inputs until the user edits it, plus Change…. The replace question is asked once, at Run.
- **G14 Validation:** inline as you type, with the CLI's messages; Run stays disabled until fixed. A blank required field isn't shown in red until it's touched (the status line still says what's missing).
- **G15 Reopening a tool:** the same tool keeps its files and options (Esc goes back even while typing in a field); a different tool starts fresh.
