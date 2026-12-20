"""Build the self-contained PDFDesk folder: dist/pdfdesk/.

    .venv/bin/pip install -e ".[build]"      # PyInstaller, once
    .venv/bin/python scripts/build_bundle.py

It holds two programs, `pdfdesk-gui` and `pdfdesk` (the CLI), plus Python, Qt
and every library they need. Next: scripts/check_bundle.py to try every tool,
scripts/install_desktop.py to add it to the app menu.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "packaging" / "pdfdesk.spec"
DIST = ROOT / "dist"
BUNDLE = DIST / "pdfdesk"


def build() -> Path:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        sys.exit('PyInstaller isn\'t installed. Run: .venv/bin/pip install -e ".[build]"')
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", str(SPEC), "--noconfirm", "--clean",
         "--log-level", "WARN", "--distpath", str(DIST),
         "--workpath", str(ROOT / "build" / "pyinstaller")],
        check=True, cwd=ROOT)
    return BUNDLE


def folder_size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file() and not f.is_symlink())


def main() -> int:
    bundle = build()
    print(f"Built {bundle} ({folder_size(bundle) / 1e6:.0f} MB)")
    print("Programs:", ", ".join(p.name for p in sorted(bundle.iterdir())
                                 if p.is_file() and p.stat().st_mode & 0o111))
    return 0


if __name__ == "__main__":
    sys.exit(main())
