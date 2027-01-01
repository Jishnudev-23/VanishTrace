"""Build a generated test computer for trying Vanish Erase safely.

Creates fake Chrome, Edge and Firefox profiles and a temp folder with dummy files. Run the
app against it with VT_DEV_MODE=1 and VT_TEST_COMPUTER=<folder>; nothing real is touched.

    python -m tools.make_test_computer C:\\path\\to\\test-computer
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

CHROMIUM = [
    "Preferences",
    "Bookmarks",
    "Login Data",
    "History",
    "History-journal",
    "Visited Links",
    "Network/Cookies",
    "Cache/Cache_Data/f_000001",
    "Cache/Cache_Data/index",
    "Code Cache/js/abc",
    "GPUCache/data_0",
]
FIREFOX = [
    "prefs.js",
    "places.sqlite",
    "key4.db",
    "logins.json",
    "cookies.sqlite",
    "formhistory.sqlite",
]


def _write(path: Path, size: int = 2048) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"VANISHTRACE-TEST-DATA " * (size // 22))


def build(root: Path) -> None:
    la, ad, temp = root / "LocalAppData", root / "AppData", root / "Temp"
    for sub in ("Google/Chrome/User Data/Default", "Microsoft/Edge/User Data/Default"):
        for name in CHROMIUM:
            _write(la / sub / name)
    prof = ad / "Mozilla/Firefox/Profiles/test.default-release"
    for name in FIREFOX:
        _write(prof / name)
    _write(la / "Mozilla/Firefox/Profiles/test.default-release/cache2/entries/ABC")
    old = time.time() - 3 * 86400
    for name in ("old-installer.tmp", "old-folder/a.bin", "old-folder/b.bin"):
        _write(temp / name)
    for p in [temp / "old-installer.tmp", temp / "old-folder", *(temp / "old-folder").iterdir()]:
        os.utime(p, (old, old))
    _write(temp / "fresh.tmp")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    target = Path(sys.argv[1]).resolve()
    build(target)
    print(f"Test computer ready: {target}")
