"""pdfdesk.frozen: undoing the PyInstaller launcher's LD_LIBRARY_PATH."""

import os
import sys

from pdfdesk import frozen


def test_restores_the_users_value():
    env = {"LD_LIBRARY_PATH": "/bundle/_internal", "LD_LIBRARY_PATH_ORIG": "/opt/mine", "HOME": "/h"}
    frozen.restore_library_path(env)
    assert env == {"LD_LIBRARY_PATH": "/opt/mine", "HOME": "/h"}


def test_removes_it_when_the_user_had_none():
    env = {"LD_LIBRARY_PATH": "/bundle/_internal", "HOME": "/h"}
    frozen.restore_library_path(env)
    assert env == {"HOME": "/h"}


def test_nothing_set_stays_unset():
    env = {"HOME": "/h"}
    frozen.restore_library_path(env)
    assert env == {"HOME": "/h"}


def test_from_source_nothing_changes(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/dev/libs")
    assert not frozen.is_frozen()
    frozen.prepare_frozen_process()
    assert os.environ["LD_LIBRARY_PATH"] == "/dev/libs"


def test_frozen_restores_and_supports_spawn(monkeypatch):
    calls = []
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr("multiprocessing.freeze_support", lambda: calls.append("freeze"))
    monkeypatch.setenv("LD_LIBRARY_PATH", "/bundle/_internal")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/opt/mine")
    frozen.prepare_frozen_process()
    assert calls == ["freeze"]
    assert os.environ["LD_LIBRARY_PATH"] == "/opt/mine"
    assert "LD_LIBRARY_PATH_ORIG" not in os.environ


def test_no_qt():
    # The CLI entry script imports it; it must stay as Qt-free as core/.
    source = open(frozen.__file__, encoding="utf-8").read()
    assert "import PySide6" not in source and "from PySide6" not in source
