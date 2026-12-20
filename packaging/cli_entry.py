"""Entry script of the bundled `pdfdesk` command line (see pdfdesk.spec)."""

import sys

from pdfdesk.frozen import prepare_frozen_process

prepare_frozen_process()

from pdfdesk.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
