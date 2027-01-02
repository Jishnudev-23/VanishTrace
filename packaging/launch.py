"""Entry point for the packaged desktop app (PyInstaller needs a plain script)."""

import sys

from backend.desktop import main

sys.exit(main())
