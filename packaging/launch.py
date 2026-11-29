"""PyInstaller entry script (keeps the package importable as ``werepair``)."""
import sys

from werepair.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
