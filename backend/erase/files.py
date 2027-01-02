"""Full Erase: delete files and folders the user selects.

Refused outright: system folders, drive roots, the home folder and anything above it, whole
top-level personal folders (Desktop, Documents, Downloads ...: pick what is inside instead),
VanishTrace's own data and program folders, links and junctions.

Deleting removes the directory entry. It does not reliably destroy the data:
- on SSDs, USB sticks and memory cards the drive moves data around internally, so even an
  overwrite may not reach the old copy;
- synced folders (OneDrive, Dropbox, Google Drive, iCloud) keep copies online and in their
  own recycle bins;
- backups, restore points and shadow copies can still hold the file.
The optional single overwrite helps only on traditional hard drives. For whole drives, use
the secure erase guides.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from ..paths import _is_link
from .browsers import LocalEnv
from .local_fs import PlannedItem, UnsafeTarget, check_root, measure

PERSONAL_TOP_FOLDERS = {
    "desktop",
    "documents",
    "downloads",
    "pictures",
    "videos",
    "music",
    "appdata",
    "onedrive",
    ".config",
    ".local",
    ".cache",
    ".ssh",
}
SYNC_MARKERS = ("onedrive", "dropbox", "google drive", "googledrive", "icloud", "my drive")
MAX_FILES = 100_000
# The folder VanishTrace runs from, never offered for deletion. In the packaged desktop app that
# is the folder of VanishTrace.exe (its code is unpacked below it, in _internal).
PROGRAM_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parents[2]
)

SSD_WARNING = (
    "Deleting does not reliably destroy data. On SSDs, USB sticks and memory cards, even an "
    "overwrite may not reach the old copy, because the drive moves data around internally. "
    "Backups, restore points and synced copies are not affected. To destroy a whole drive's "
    "data, use the secure erase guide."
)


def _norm(p: Path) -> str:
    return os.path.normcase(str(p.resolve()))


def _is_same_or_above(path: Path, other: Path) -> bool:
    """True if path equals other or contains it."""
    a, b = _norm(path), _norm(other)
    return a == b or b.startswith(a.rstrip(os.sep) + os.sep)


def check_selected(raw: str, env: LocalEnv) -> Path:
    if not raw or "\x00" in raw:
        raise UnsafeTarget("Empty or invalid path.")
    path = Path(raw.strip().strip('"')).expanduser()
    if not path.is_absolute():
        raise UnsafeTarget(f"Use a full path: {raw}")
    if not os.path.lexists(path):
        raise UnsafeTarget(f"Not found: {path}")
    if _is_link(path):
        raise UnsafeTarget(f"Links are not deleted or followed: {path}")
    if path.parent == path or path.resolve().parent == path.resolve():
        raise UnsafeTarget("A whole drive cannot be deleted here. See the secure erase guide.")
    for guarded, why in [
        (env.home, "your home folder"),
        (PROGRAM_DIR, "VanishTrace itself"),
        *[(p, "VanishTrace's data") for p in env.protected],
    ]:
        if guarded and _is_same_or_above(path, guarded):
            raise UnsafeTarget(f"This would delete {why}: {path}")
    if (
        env.home
        and _norm(path.parent) == _norm(env.home)
        and path.name.lower() in PERSONAL_TOP_FOLDERS
    ):
        raise UnsafeTarget(f"Whole '{path.name}' folder refused. Select what is inside it.")
    check_root(path.parent)  # refuses system folders and linked parents
    return path


def plan(paths: list[str], env: LocalEnv) -> tuple[list[PlannedItem], list[str], list[str]]:
    items: list[PlannedItem] = []
    problems: list[str] = []
    warnings: list[str] = [SSD_WARNING]
    seen: list[Path] = []
    for raw in paths:
        try:
            p = check_selected(raw, env)
        except UnsafeTarget as exc:
            problems.append(str(exc))
            continue
        if any(_is_same_or_above(s, p) or _is_same_or_above(p, s) for s in seen):
            problems.append(f"Listed twice or inside another selection: {p}")
            continue
        seen.append(p)
        kind = "file" if p.is_file() else "tree"
        files, size = measure(p)
        items.append(PlannedItem(str(p), kind, "selected", p.name, str(p.parent), files, size))
        if any(m in str(p).lower() for m in SYNC_MARKERS):
            warnings.append(
                f"{p.name} is in a synced folder. Delete it in the cloud service too and empty "
                "its recycle bin, or it may come back."
            )
    if sum(i.files for i in items) > MAX_FILES:
        raise UnsafeTarget(f"More than {MAX_FILES} files. Select smaller folders.")
    return items, problems, warnings
