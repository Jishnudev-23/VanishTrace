"""Write the app icon (packaging/vanishtrace.ico). The drawing is shared with the tray icon."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.tray import draw_icon  # noqa: E402

OUT = Path(__file__).with_name("vanishtrace.ico")

if __name__ == "__main__":
    draw_icon(256).save(
        OUT, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    )
    print(f"wrote {OUT}")  # noqa: T201
