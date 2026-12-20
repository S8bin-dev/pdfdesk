"""Install the built PDFDesk for this user: app menu entry, icon, `pdfdesk` command.

    .venv/bin/python scripts/build_bundle.py        # first: dist/pdfdesk/
    .venv/bin/python scripts/install_desktop.py
    .venv/bin/python scripts/install_desktop.py --uninstall

Everything goes under your home folder (no sudo):

    ~/.local/lib/pdfdesk/                                     the app (a copy of dist/pdfdesk)
    ~/.local/share/applications/pdfdesk.desktop               the app menu entry
    ~/.local/share/icons/hicolor/scalable/apps/pdfdesk.svg    its icon
    ~/.local/bin/pdfdesk                                      link to the command line

The copy means the launcher keeps working if the repository or its .venv moves.
--uninstall removes exactly these, and only if they are PDFDesk's.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BUNDLE = ROOT / "dist" / "pdfdesk"
GUI = "pdfdesk-gui"
CLI = "pdfdesk"
APP_ID = "pdfdesk"                 # = QGuiApplication.setDesktopFileName in gui/app.py
WM_CLASS = "PDFDesk"               # the window's X11 class (Qt uses the application name)
BUNDLED_ICON = Path("_internal") / "pdfdesk" / "gui" / "resources" / "pdfdesk.svg"
SOURCE_ICON = ROOT / "src" / "pdfdesk" / "gui" / "resources" / "pdfdesk.svg"

# Characters that make the Desktop Entry spec require quoting an Exec argument.
_RESERVED = set(" \t\n\"'\\><~|&;$*?#()`")


@dataclass(frozen=True)
class Places:
    """Where an install puts each file, under `home`."""
    home: Path

    @property
    def app(self) -> Path:
        return self.home / ".local" / "lib" / "pdfdesk"

    @property
    def desktop_file(self) -> Path:
        return self.home / ".local" / "share" / "applications" / f"{APP_ID}.desktop"

    @property
    def icon_theme(self) -> Path:
        return self.home / ".local" / "share" / "icons" / "hicolor"

    @property
    def icon(self) -> Path:
        return self.icon_theme / "scalable" / "apps" / f"{APP_ID}.svg"

    @property
    def command(self) -> Path:
        return self.home / ".local" / "bin" / CLI


def exec_argument(path: Path) -> str:
    """`path` as an Exec= argument: quoted (with \\ " ` $ escaped) only if needed.
    In the file a backslash is itself escaped again, hence the doubling."""
    text = str(path)
    if not _RESERVED.intersection(text):
        return text
    for char in "\\\"`$":
        text = text.replace(char, "\\" + char)
    return '"' + text.replace("\\", "\\\\") + '"'


def desktop_entry(gui: Path) -> str:
    """The pdfdesk.desktop file for the app at `gui`."""
    return "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        "Version=1.4",             # the newest Pop!_OS 22.04's validator knows; we need no more
        "Name=PDFDesk",
        "GenericName=PDF Toolkit",
        "Comment=Merge, split, compress, convert, sign and redact PDFs, offline",
        f"Exec={exec_argument(gui)}",
        f"Icon={APP_ID}",
        "Terminal=false",
        "Categories=Office;",      # one main category, or menus may list it twice
        "Keywords=pdf;merge;split;compress;convert;ocr;redact;sign;watermark;",
        "StartupNotify=true",
        f"StartupWMClass={WM_CLASS}",
        "",
    ])


def is_pdfdesk_app(folder: Path) -> bool:
    """A folder our install made (so it's safe to replace or remove)."""
    return (folder / GUI).is_file() and (folder / CLI).is_file() and (folder / "_internal").is_dir()


def install(bundle: Path, places: Places, *, refresh: bool = True) -> list[str]:
    """Copy `bundle` and write the launcher, icon and command link. Returns
    notes for the user (things skipped)."""
    if not is_pdfdesk_app(bundle):
        raise SystemExit(f"No built app at {bundle}. Build it first: "
                         ".venv/bin/python scripts/build_bundle.py")
    if places.app.exists() and not is_pdfdesk_app(places.app):
        raise SystemExit(f"{places.app} exists but isn't a PDFDesk install; not touching it.")
    notes: list[str] = []

    # Copy next to the old version, then swap: a failed copy leaves the old one working.
    places.app.parent.mkdir(parents=True, exist_ok=True)
    fresh = places.app.with_name(places.app.name + ".new")
    shutil.rmtree(fresh, ignore_errors=True)
    shutil.copytree(bundle, fresh, symlinks=True)
    if places.app.exists():
        shutil.rmtree(places.app)
    fresh.rename(places.app)

    places.desktop_file.parent.mkdir(parents=True, exist_ok=True)
    places.desktop_file.write_text(desktop_entry(places.app / GUI), encoding="utf-8")

    places.icon.parent.mkdir(parents=True, exist_ok=True)
    icon = places.app / BUNDLED_ICON
    shutil.copyfile(icon if icon.is_file() else SOURCE_ICON, places.icon)

    places.command.parent.mkdir(parents=True, exist_ok=True)
    target = places.app / CLI
    if places.command.is_symlink() or not places.command.exists():
        places.command.unlink(missing_ok=True)
        places.command.symlink_to(target)
    else:
        notes.append(f"{places.command} already exists and isn't a link; left it alone "
                     f"(the command line is {target}).")

    if refresh:
        refresh_menus(places)
    return notes


def uninstall(places: Places, *, refresh: bool = True) -> list[Path]:
    """Remove what install() made. Returns the paths removed."""
    removed: list[Path] = []
    if places.command.is_symlink() and places.command.readlink() == places.app / CLI:
        places.command.unlink()
        removed.append(places.command)
    for path in (places.desktop_file, places.icon):
        if path.is_file():
            path.unlink()
            removed.append(path)
    if is_pdfdesk_app(places.app):
        shutil.rmtree(places.app)
        removed.append(places.app)
    if refresh and removed:
        refresh_menus(places)
    return removed


def refresh_menus(places: Places) -> None:
    """Ask the desktop to notice the new launcher and icon right away. Both
    tools are optional (GNOME also notices on its own, a little later)."""
    for command in (["update-desktop-database", str(places.desktop_file.parent)],
                    ["gtk-update-icon-cache", "-f", "-t", "-q", str(places.icon_theme)]):
        if shutil.which(command[0]):
            subprocess.run(command, capture_output=True, timeout=60)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--uninstall", action="store_true", help="remove PDFDesk again")
    parser.add_argument("--bundle", type=Path, default=DEFAULT_BUNDLE,
                        help="the built app folder (default: dist/pdfdesk)")
    parser.add_argument("--prefix", type=Path, default=Path.home(),
                        help="install under this folder instead of your home (for testing)")
    args = parser.parse_args(argv)
    places = Places(args.prefix.expanduser().resolve())

    if args.uninstall:
        removed = uninstall(places)
        for path in removed:
            print(f"Removed {path}")
        print("PDFDesk is uninstalled." if removed else "PDFDesk wasn't installed.")
        return 0

    notes = install(args.bundle.resolve(), places)
    print(f"Installed PDFDesk in {places.app}")
    print(f"App menu entry: {places.desktop_file}")
    print(f"Command line: {places.command}")
    for note in notes:
        print(f"Note: {note}")
    print("Open it from the app menu: press Super and type PDFDesk.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
