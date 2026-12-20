"""`python -m pdfdesk.gui` opens the PDFDesk window."""

import sys

from pdfdesk.gui.app import main

# The guard matters: tools run in "spawn" worker processes, which re-import the
# main module; without it every tool run would open another window.
if __name__ == "__main__":
    sys.exit(main())
