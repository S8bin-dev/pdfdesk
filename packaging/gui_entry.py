"""Entry script of the bundled `pdfdesk-gui` (see pdfdesk.spec)."""

import sys

from pdfdesk.frozen import prepare_frozen_process

# First: a tool worker is this same program started by multiprocessing.
prepare_frozen_process()

from pdfdesk.gui.app import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
