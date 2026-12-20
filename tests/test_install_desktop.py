"""scripts/install_desktop.py: the app menu launcher (Phase 8). Installs into
tmp_path, never into the real home folder."""

from __future__ import annotations

import configparser
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("install_desktop",
                                               ROOT / "scripts" / "install_desktop.py")
installer = importlib.util.module_from_spec(_spec)
sys.modules["install_desktop"] = installer       # its dataclass looks itself up there
_spec.loader.exec_module(installer)

validate = pytest.mark.skipif(shutil.which("desktop-file-validate") is None,
                              reason="desktop-file-validate is not installed")


@pytest.fixture
def bundle(tmp_path):
    """Just enough of dist/pdfdesk/ to look like a build."""
    folder = tmp_path / "dist" / "pdfdesk"
    (folder / "_internal" / "pdfdesk" / "gui" / "resources").mkdir(parents=True)
    for name in ("pdfdesk-gui", "pdfdesk"):
        (folder / name).write_text("#!/bin/sh\n")
        (folder / name).chmod(0o755)
    shutil.copyfile(installer.SOURCE_ICON, folder / installer.BUNDLED_ICON)
    return folder


@pytest.fixture
def places(tmp_path):
    return installer.Places(tmp_path / "home")


def read_entry(path: Path) -> dict[str, str]:
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str                       # keys are case-sensitive
    parser.read(path, encoding="utf-8")
    return dict(parser["Desktop Entry"])


DESKTOP_CACHES = {"mimeinfo.cache", "icon-theme.cache"}   # the desktop's own, written on refresh


def all_files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*")
                  if (p.is_file() or p.is_symlink()) and p.name not in DESKTOP_CACHES)


def test_desktop_entry():
    entry = installer.desktop_entry(Path("/home/me/.local/lib/pdfdesk/pdfdesk-gui"))
    assert entry.startswith("[Desktop Entry]\n") and entry.endswith("\n")
    lines = dict(line.split("=", 1) for line in entry.splitlines()[1:] if line)
    assert lines["Name"] == "PDFDesk"
    assert lines["Exec"] == "/home/me/.local/lib/pdfdesk/pdfdesk-gui"
    assert lines["Icon"] == installer.APP_ID == "pdfdesk"
    assert lines["Terminal"] == "false"
    assert lines["StartupWMClass"] == "PDFDesk"
    assert lines["Categories"] == "Office;"


def test_app_id_matches_the_gui():
    # The window says which launcher it belongs to with setDesktopFileName.
    source = (ROOT / "src" / "pdfdesk" / "gui" / "app.py").read_text()
    assert f'setDesktopFileName("{installer.APP_ID}")' in source
    assert 'APP_NAME = "PDFDesk"' in source       # Qt's X11 window class


@pytest.mark.parametrize("path, expected", [
    ("/opt/pdfdesk/pdfdesk-gui", "/opt/pdfdesk/pdfdesk-gui"),
    ("/home/me/My Apps/pdfdesk-gui", '"/home/me/My Apps/pdfdesk-gui"'),
    ('/x/a"b$c/gui', r'"/x/a\\"b\\$c/gui"'),
])
def test_exec_quoting(path, expected):
    assert installer.exec_argument(Path(path)) == expected


@validate
@pytest.mark.parametrize("gui", ["/home/me/.local/lib/pdfdesk/pdfdesk-gui",
                                 "/home/me/My Apps/pdfdesk-gui"])
def test_desktop_file_validates(tmp_path, gui):
    path = tmp_path / "pdfdesk.desktop"
    path.write_text(installer.desktop_entry(Path(gui)))
    done = subprocess.run(["desktop-file-validate", str(path)], capture_output=True, text=True)
    assert done.returncode == 0 and done.stdout == "", done.stdout


def test_install(bundle, places):
    assert installer.install(bundle, places, refresh=False) == []
    assert installer.is_pdfdesk_app(places.app)
    entry = read_entry(places.desktop_file)
    assert entry["Exec"] == str(places.app / "pdfdesk-gui")
    assert places.icon.read_bytes() == installer.SOURCE_ICON.read_bytes()
    assert places.command.is_symlink() and places.command.readlink() == places.app / "pdfdesk"
    assert not places.app.with_name("pdfdesk.new").exists()


def test_reinstall_replaces_the_old_copy(bundle, places):
    installer.install(bundle, places, refresh=False)
    (places.app / "leftover.txt").write_text("from an older version")
    installer.install(bundle, places, refresh=False)
    assert not (places.app / "leftover.txt").exists()


def test_uninstall_removes_everything(bundle, places):
    installer.install(bundle, places, refresh=False)
    removed = installer.uninstall(places, refresh=False)
    assert set(removed) == {places.app, places.desktop_file, places.icon, places.command}
    assert all_files(places.home) == []
    assert installer.uninstall(places, refresh=False) == []       # twice is fine


def test_no_bundle(tmp_path, places):
    with pytest.raises(SystemExit, match="Build it first"):
        installer.install(tmp_path / "nothing", places, refresh=False)
    assert not places.home.exists()


def test_never_replaces_a_folder_it_didnt_make(bundle, places):
    places.app.mkdir(parents=True)
    (places.app / "important.txt").write_text("someone else's")
    with pytest.raises(SystemExit, match="isn't a PDFDesk install"):
        installer.install(bundle, places, refresh=False)
    installer.uninstall(places, refresh=False)
    assert (places.app / "important.txt").read_text() == "someone else's"


def test_keeps_an_existing_command(bundle, places):
    places.command.parent.mkdir(parents=True)
    places.command.write_text("#!/bin/sh\necho mine\n")
    notes = installer.install(bundle, places, refresh=False)
    assert notes and "left it alone" in notes[0]
    assert places.command.read_text() == "#!/bin/sh\necho mine\n"
    installer.uninstall(places, refresh=False)
    assert places.command.read_text() == "#!/bin/sh\necho mine\n"


def test_command_line(bundle, places, capsys):
    assert installer.main(["--bundle", str(bundle), "--prefix", str(places.home)]) == 0
    assert "Installed PDFDesk" in capsys.readouterr().out
    assert installer.main(["--uninstall", "--prefix", str(places.home)]) == 0
    assert "PDFDesk is uninstalled." in capsys.readouterr().out
    assert all_files(places.home) == []
