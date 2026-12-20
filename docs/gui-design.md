# GUI design: Phase 3 (PySide6)

> Status: **approved 2026-12-20**; 3a–3d built the same day (3c changed the worker from a thread to a process, G16). Source of truth for how the GUI in `src/pdfdesk/gui/` is put together. Change this file when the design changes.

## Context
Phase 2 left 6 registered tools and a CLI generated from the registry. The GUI is generated from the same registry (`core/registry.py`), so a new tool never needs its own GUI code. Dependencies point one way only: `gui/` → `core/`. Tools run only through `runner.run_tool`, the same path the CLI uses.

## Sub-steps

| Step | Builds | Main pieces |
|---|---|---|
| **3a** ✓ | Window, home grid, filter and search, placeholder page, launchers, pytest-qt | `app.py`, `home.py`, `widgets/tool_card.py`, `widgets/flow_layout.py`, `tool_page.py` (placeholder) |
| **3b** ✓ | Generic tool page | `option_widgets.py`, `widgets/file_list.py`, `widgets/output_picker.py`, `messages.py`, `tool_page.py`. Run works, synchronously with a busy cursor |
| **3c** ✓ | Worker + result bar | `worker.py` (a QThread relaying a child process), `core/process.py`, `desktop.py`, `widgets/result_bar.py`. Progress bar, Cancel, "Stop?" on leaving, result bar with Open / Show in folder / Use in |
| **3d** ✓ | Theme | `theme.py`, `widgets/menu_button.py`. System/Light/Dark in a ☰ menu, saved with `QSettings`, applied via `QStyleHints.setColorScheme` on the Fusion style; stylesheets re-applied on every palette change |
| **3e** ✓ | Polish + screenshot debugging | `style.py`: `PdfDeskStyle` (Fusion + a palette-coloured ✕ clear button). Every page reviewed in both themes from screenshots |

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

## 3c: worker, progress and the result bar

Running a tool: Run → (`confirm_overwrite` if the output exists) → `ToolWorker` → a QThread → a **child process** running `run_tool` → messages back over a pipe → Qt signals on the GUI thread → the page.

| File | Contents |
|---|---|
| `core/process.py` | Child side, no Qt. `child_main(conn, cancel, spec, inputs, output, options, overwrite)` sends `("progress", done, total, msg)`*, then `("result", ToolResult)` or `("error", exc)`. Its progress callback raises `ToolCancelled` once the `cancel` Event is set, or if the GUI process went away (re-parented). `ToolCrashed(type_name, message, traceback_text)`: a bug in the child, which travels as text because the original exception may not pickle |
| `gui/worker.py` | `ToolWorker(QObject)`: signals `progress(int,int,str)`, `finished(ToolResult)`, `failed(Exception)`; `cancel()`, `is_cancelled()`. `run()` (on the QThread) starts a `spawn` child, waits on the pipe (which releases the GIL), and relays. A child that dies without a final message → `ToolCrashed("ProcessExit", "… exit code N")`. `start_worker(worker, on_stopped)`: `thread.quit` connected **directly**, `on_stopped` connected **before** `start()` |
| `gui/tool_page.py` | Bottom row: status, `progress_bar` (busy until the first report), `cancel_button` instead of Run while running. `run() -> bool`, `cancel()`, `is_running()`, `request_back()` (Back/Esc/Alt+Left), `stop_then(action)` (ask "Stop?"; on Yes cancel and call `action` after the run), `load_files(paths)`. Signals `run_started`, `run_done(result or None)` (after the thread has stopped), `use_output(tool_id, paths)`. The form is disabled and drops are ignored while running. "Cancelled." in the status line after a cancel |
| `gui/app.py` | `closeEvent`: while running, ignore the close, `stop_then(self.close)`. `use_output_in(tool_id, paths)` → `open_tool` + `load_files` |
| `gui/widgets/result_bar.py` | `ResultBar(tools)`: ✓ "Saved …" + Open, Show in folder, "Use in ▾". `show_result(text, output, files, kind)`. `compatible_tools(tools, kind, count)` (pure). Hidden by any change to files, options or output, by a new run, and by another tool |
| `gui/desktop.py` | `open_path(path)` (`QDesktopServices.openUrl`), `show_in_folder(path)`: async D-Bus `org.freedesktop.FileManager1.ShowItems` (argument type `as`), falling back to opening the parent folder |
| `gui/messages.py` | `confirm_stop(parent, tool_name)` (default No); `error_box` shows a `ToolCrashed`'s own type, message and child traceback |
| `gui/__main__.py` | `if __name__ == "__main__":` guard (spawn children re-import the main module) |

### Lessons from building 3c
- **The GIL decides thread vs process.** PyMuPDF holds the GIL while saving a page (PNG at 300 DPI: 75 ms each; rendering itself is 10 ms). With the tool on a thread, every Python slot on the GUI side (progress, timers, button clicks) waited for it: a 200 ms timer fired **once** in a 4.6 s run. Throttling progress didn't help. In a child process, the same run keeps a 20 ms timer on time (worst 1–11 ms late), and the job is no slower. Starting a process costs about 115 ms per run. Measure responsiveness with a timer running in `QEventLoop.exec()`, not with `processEvents()` (which doesn't return while new events keep arriving).
- **Queued `thread.quit` can hang.** Connected normally, `worker.finished → thread.quit` runs through the GUI event loop; a `thread.wait()` on the GUI thread before that never returns. Connect it with `DirectConnection` (`quit()` is thread-safe). A test reproduces the hang by waiting without processing events.
- **Connect before starting.** A fast run can finish before a signal connected after `start()`, so `on_stopped` is connected first. Keep Python references to the QThread until it has stopped and been `wait()`ed.
- **Pickling surprises:** a sentinel (`REQUIRED`) must pickle by name or `is REQUIRED` fails in the child; exceptions with required keyword arguments need `__reduce__`; tool functions must be importable (no lambdas or closures), so test fakes live in `tests/gui/fake_tools.py` and talk to tests through files.
- **pytest-qt closes widgets before fixture teardown.** A test that leaves a run going gets its window closed (our `closeEvent` then asks "Stop?") and deleted, and `run_done` never comes. Tests must end their own runs; fixtures only wait for the thread.
- **A spawn child re-imports `__main__`.** An unguarded script (ours, or a throwaway experiment) starts the whole program again in every child.
- **`QPushButton.setMenu`** gives "Use in ▾" the same size as its neighbours; a `QToolButton` with InstantPopup drew its arrow over the text.

## 3d: light/dark theme

| File | Contents |
|---|---|
| `gui/theme.py` | `THEMES` ("system", "light", "dark"). `load_theme()` / `save_theme()`: `QSettings("PDFDesk", "PDFDesk")`, key `appearance/theme`, anything unknown → "system". `apply_theme(name)` → `_set_color_scheme` → `QStyleHints.setColorScheme` (Unknown = follow the desktop). `COLORS`: name → (light, dark) variants; `CATEGORY_COLORS`: category → colour name ("neutral" if missing). `is_dark()` (window lightness < 128), `color()`, `category_color()`, `fill(qss)` (`$name` → the current variant, via `string.Template`). `set_style(widget, qss)` keeps the template in a dynamic property; `refresh_styles(root)` re-fills templates and re-sets every other stylesheet under `root` |
| `gui/widgets/menu_button.py` | `MenuButton`: a "☰" `QToolButton` (text, so it takes the palette's text colour), InstantPopup, menu indicator hidden |
| `gui/app.py` | `main_menu` with Theme ▸ System / Light / Dark (an exclusive `QActionGroup`, `theme_actions`), shared by `home.menu_button` and `tool_page.menu_button`. `set_theme(name)`: save, apply, check. `changeEvent(PaletteChange)` → `refresh_styles(self)`. `main()` applies the saved theme before building the window |

Fixed colours: cards' accent bar, the tool page's category label, inline option errors (`$error`), the result bar's ✓ (`$success`). Each pair is Radix "step 11" (light ones for green, orange, blue and teal darkened a little); every variant is ≥ 4.5:1 on Fusion's window, base and alternate base in its scheme.

### Lessons from building 3d
- **Stylesheets don't follow the palette.** `palette(base)` in a stylesheet is resolved when it's set; after a scheme switch, the window background changed but the cards stayed dark. Setting the *same* stylesheet text again re-resolves it (as does unpolish/polish). The main window does that on `PaletteChange`: one event per real switch, also when "System" follows the desktop.
- **`setColorScheme` depends on the platform.** On X11 under Pop!_OS GNOME it switches Fusion's whole palette (light: window `#efefef`, dark: `#323232`); on `offscreen` it does nothing. Tests therefore record the scheme asked for (`color_schemes` fixture) and switch *palettes* themselves (`light_palette` / `dark_palette`).
- **`PaletteChange` is posted.** After `app.setPalette(...)` the window hears of it on the next event-loop turn, so tests `waitUntil` the restyle.
- **The start palette is the desktop's.** On a dark desktop, xcb starts dark, and even `QStyleFactory.create("Fusion").standardPalette()` is dark. Tests that need a known palette set one; contrast checks use the measured colours (`LIGHT_COLORS`, `DARK_COLORS` in `tests/gui/conftest.py`).
- **Tests must not touch real settings.** The autouse `settings_dir` fixture points `QSettings` at a fresh folder per test (`QSettings.setPath`); `~/.config/PDFDesk` is never written by tests.

## 3e: polish

- `gui/style.py`: `PdfDeskStyle(QProxyStyle)` wraps Fusion and replaces only `SP_LineEditClearButton` with `CrossIconEngine`, a ✕ painted in the palette's placeholder-text colour **at draw time**, so it follows a theme switch with no restyling. `main()` sets it instead of plain `"Fusion"`.
- Screenshot review (home + every tool page, light and dark, `QT_QPA_PLATFORM=xcb` and `QWidget.grab()`): nothing else needed changing.
- **G21 Clear icon (3e):** our own ✕ rather than the desktop's `edit-clear` (a broom on Pop!_OS, drawn in a fixed dark colour). Reason: it must be visible in both themes, and an icon engine that reads the palette when painting needs no restyle hook.

## Testing
- `.venv/bin/pytest tests/gui -v` runs headless: `tests/gui/conftest.py` sets `QT_QPA_PLATFORM=offscreen` unless it's already set. To watch the tests run on screen: `QT_QPA_PLATFORM=xcb .venv/bin/pytest tests/gui -v`.
- Fixtures `make_tool` / `fake_tools` give unregistered `ToolSpec`s, so GUI tests don't break as real tools are added; one test per page also builds from the real registry.
- `test_filter.py` (logic), `test_widgets.py` (card + flow layout), `test_home.py`, `test_app.py` (navigation, entry point, and a `python -m pdfdesk.gui` smoke run in a subprocess).
- 3b: `test_option_widgets.py` (each option kind; a form for every registered tool), `test_file_list.py` (filtering, reordering, a synthetic `QDropEvent`), `test_output_picker.py`, `test_tool_page.py` (when Run is allowed; a page for every registered tool), `test_run.py` (each of the 6 tools end to end through the GUI, replace prompt, user errors and bugs). Dialogs are never opened in tests: `QFileDialog.*` and `messages.show_error` / `confirm_overwrite` are monkeypatched.
- 3c: `test_worker.py` (progress, results, user errors, bugs as `ToolCrashed`, a dying child, cancel with no leftover files, the `quit` regression), `test_result_bar.py` (Open / Show in folder, when the bar hides, `compatible_tools`, the Use in menu), plus running/Cancel/"Stop?" tests in `test_run.py` and close/Use in tests in `test_app.py`. Fixtures in `tests/gui/conftest.py`: `dialogs` (records `show_error`, `confirm_overwrite`, `confirm_stop`), `slow_tool` (reports "Half way" until `slow_tool.release.set()`), and the autouse `desktop_calls` (no test ever opens a real app or file manager). Each GUI run starts a process, so `tests/gui` takes ~8 s.
- 3d: `test_theme.py` (saved choice, scheme asked for, contrast of every colour pair, `fill`, `refresh_styles`, and a pixel test showing `palette(...)` stays stale until refreshed), plus menu, restyle-on-palette-change and `main()` tests in `test_app.py`. Autouse fixtures `settings_dir` and `color_schemes`. The theme tests also pass with `QT_QPA_PLATFORM=xcb`.
- 3e: `test_style.py` (the ✕ takes the light and the dark palette's colour; Fusion underneath).
- `tests/test_core_no_qt.py` imports all of `pdfdesk.core` and `pdfdesk.cli` in a fresh process and fails if PySide6 or `pdfdesk.gui` got loaded.
- To see the layout without a display: render a widget with `QWidget.grab().save("shot.png")` under `QT_QPA_PLATFORM=offscreen` and look at the PNG.

## Decisions (approved 2026-12-20)
- **G1 Navigation:** one window with a `QStackedWidget`, not a window or dialog per tool.
- **G2 Card layout:** a wrapping flow layout, not a fixed column grid.
- **G3 Chips:** only categories that have tools.
- **G4 Search + chip:** combined (AND), live, multi-word; matches name, description, category and id.
- **G5 Card content:** text + category accent colour; icons wait for Phase 8.
- **G6 Look:** Fusion + palette-based stylesheets; the light/dark switch comes in 3d (G20).
- **G7 Launch:** `pdfdesk-gui` + `python -m pdfdesk.gui`; no `pdfdesk gui` CLI subcommand, so the CLI never loads Qt.
- **G8 Placeholder:** `ToolPage` is the real class in minimal form, grown in 3b.
- **G9 Tests:** pytest-qt as a dev dependency, offscreen by default.
- **G10 Rule enforcement:** an automated "core and CLI never import Qt" test.
- **G11 Docs:** this file.
- **G12 Run in 3b:** works now, synchronously with a busy cursor; 3c moves it to a worker thread.
- **G13 Output:** a pre-filled field that follows the inputs until the user edits it, plus Change…. The replace question is asked once, at Run.
- **G14 Validation:** inline as you type, with the CLI's messages; Run stays disabled until fixed. A blank required field isn't shown in red until it's touched (the status line still says what's missing).
- **G15 Reopening a tool:** the same tool keeps its files and options (Esc goes back even while typing in a field); a different tool starts fresh.
- **G16 Worker (3c, replaces G12's "worker thread"):** each run happens in a `spawn` child process, relayed by a QThread; one run at a time. Cancel stays cooperative (D6), with no hard kill, so `safe_output` always cleans up.
- **G17 Result:** a bar above the Run row; the form stays visible; any change hides the bar.
- **G18 Leaving while running:** Back/Esc/Alt+Left and closing the window ask "Stop <tool>?" (default No); Yes cancels and leaves once the run has stopped. The form is locked during a run.
- **G19 Use in:** a menu of only the tools whose input kind and count fit the output; picking one opens it with the files loaded (the same tool keeps its options).
- **G20 Theme (3d):** System / Light / Dark in a ☰ menu at the top right of every page (it can later hold About and other settings); default System; switching is live. Our fixed colours come in light/dark pairs at ≥ 4.5:1 contrast.
