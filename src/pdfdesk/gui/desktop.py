"""Hand files to the desktop: open them in their default app, or show them in
the file manager. Both work offline (local D-Bus / xdg-open, no network).

Tests never call the real desktop: `tests/gui/conftest.py` replaces
`QDesktopServices.openUrl` and `_show_items` for every GUI test.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtDBus import QDBusConnection, QDBusMessage, QDBusPendingCallWatcher
from PySide6.QtGui import QDesktopServices

# The freedesktop.org file manager interface (Files/Nautilus, Dolphin, Nemo, …).
FILE_MANAGER = ("org.freedesktop.FileManager1", "/org/freedesktop/FileManager1",
                "org.freedesktop.FileManager1")
_DBUS_TIMEOUT_MS = 10_000      # the file manager may have to start first
_pending: set[QDBusPendingCallWatcher] = set()     # keep watchers alive until they finish


def open_path(path: Path) -> bool:
    """Open a file in its default app, or a folder in the file manager."""
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def show_in_folder(path: Path) -> None:
    """Open the folder containing `path` with `path` selected. If the file
    manager can't do that, open the containing folder instead."""
    path = Path(path)
    _show_items(QUrl.fromLocalFile(str(path)).toString(), lambda: open_path(path.parent))


def _show_items(uri: str, fallback: Callable[[], object]) -> None:
    """Ask the file manager over D-Bus (without blocking); `fallback()` on any error."""
    bus = QDBusConnection.sessionBus()
    if not bus.isConnected():
        fallback()
        return
    message = QDBusMessage.createMethodCall(*FILE_MANAGER, "ShowItems")
    message.setArguments([[uri], ""])            # (as uris, s startup-id)
    watcher = QDBusPendingCallWatcher(bus.asyncCall(message, _DBUS_TIMEOUT_MS))
    _pending.add(watcher)

    def finished(done: QDBusPendingCallWatcher) -> None:
        _pending.discard(done)
        if done.isError():
            fallback()
        done.deleteLater()

    watcher.finished.connect(finished)
