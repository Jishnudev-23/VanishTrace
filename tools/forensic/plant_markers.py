"""Plant known marker data for the forensic test. Use only inside a test VM or a generated
test folder.

Each marker is a unique string (VTMARK-<16 hex>) placed in a different kind of trace:
a text file, a photo's EXIF artist field, a Word document's author, a browser-like History
file and a temp file. The manifest (marker ids, where each was planted, file hashes) is
written to a separate path, outside the target folder, so erasing the folder does not erase
the manifest.

    python -m tools.forensic.plant_markers <target_folder> <manifest.json>
"""

from __future__ import annotations

import hashlib
import json
import secrets
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path

TOOL = "vanishtrace-plant-markers"
VERSION = "1.0"


def new_marker() -> str:
    return f"VTMARK-{secrets.token_hex(8).upper()}"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _jpeg_with_artist(path: Path, artist: str) -> None:
    from PIL import Image

    img = Image.new("RGB", (32, 32), (120, 80, 40))
    exif = Image.Exif()
    exif[0x013B] = artist
    img.save(path, exif=exif)


def _docx_with_author(path: Path, author: str) -> None:
    core = (
        '<?xml version="1.0" encoding="UTF-8"?><cp:coreProperties xmlns:cp="http://'
        'schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc='
        f'"http://purl.org/dc/elements/1.1/"><dc:creator>{author}</dc:creator>'
        "</cp:coreProperties>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("docProps/core.xml", core)
        zf.writestr("word/document.xml", "<w:document/>")


def plant(target: Path, manifest_path: Path) -> dict:
    target = target.resolve()
    manifest_path = manifest_path.resolve()
    if manifest_path.is_relative_to(target):
        raise SystemExit("Write the manifest outside the target folder.")
    target.mkdir(parents=True, exist_ok=True)
    markers = []

    def record(label: str, path: Path, marker: str, erase_with: str) -> None:
        markers.append(
            {
                "id": marker,
                "label": label,
                "path": str(path),
                "erase_with": erase_with,
                "sha256": _sha256(path),
            }
        )

    m = new_marker()
    p = target / "notes" / "private-notes.txt"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"My private note. Reference {m}. Phone 555-0100.\n", encoding="utf-8")
    record("text file", p, m, "Full Erase: delete files and folders")

    m = new_marker()
    p = target / "notes" / "private-notes-utf16.txt"
    p.write_text(f"Same note saved as UTF-16: {m}\n", encoding="utf-16")
    record("UTF-16 text file", p, m, "Full Erase: delete files and folders")

    m = new_marker()
    p = target / "photos" / "holiday.jpg"
    p.parent.mkdir(parents=True, exist_ok=True)
    _jpeg_with_artist(p, m)
    record("photo EXIF artist", p, m, "Vanish Erase: remove file metadata")

    m = new_marker()
    p = target / "documents" / "cv.docx"
    p.parent.mkdir(parents=True, exist_ok=True)
    _docx_with_author(p, m)
    record("Word document author", p, m, "Vanish Erase: remove file metadata")

    m = new_marker()
    p = target / "LocalAppData/Google/Chrome/User Data/Default/History"
    p.parent.mkdir(parents=True, exist_ok=True)
    (p.parent / "Preferences").write_text("{}")
    p.write_bytes(b"SQLite format 3\x00" + f"https://example.com/?q={m}".encode() * 50)
    record("browser history", p, m, "Vanish Erase: clean this PC (Chrome history)")

    m = new_marker()
    p = target / "Temp" / "installer.log"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"temp log {m}\n")
    record("temp file", p, m, "Vanish Erase: temp files (older than 24 h)")

    manifest = {
        "tool": TOOL,
        "version": VERSION,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "target": str(target),
        "markers": markers,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    result = plant(Path(sys.argv[1]), Path(sys.argv[2]))
    print(f"Planted {len(result['markers'])} markers. Manifest: {sys.argv[2]}")
