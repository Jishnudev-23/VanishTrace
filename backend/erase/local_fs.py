"""Safe deletion of local files inside allowed roots.

Rules, checked when the preview is built AND again right before each deletion:
- Every path must sit inside one of the allowed roots for this job (a browser profile folder
  or the user's temp folder), after resolving.
- No link or junction is ever followed or deleted: a link inside a cache folder is skipped,
  so whatever it points to is never touched.
- Allowed roots themselves must not be links and must not be system folders.
- Folders are emptied, not removed: browsers expect the cache folder itself to exist.

After deletion each path is checked again. Only paths that are really gone count as deleted.
"""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass, field
from pathlib import Path

from ..paths import _is_link, _system_roots, _within


class UnsafeTarget(ValueError):
    pass


@dataclass
class PlannedItem:
    path: str
    kind: str  # 'file', 'dir_contents' (empty a folder) or 'tree' (remove a folder)
    category: str  # history | cookies | cache | form_history | temp | metadata
    label: str  # e.g. "Chrome / Default"
    root: str  # the allowed root this item must stay inside
    files: int = 0
    bytes: int = 0

    def to_json(self) -> dict:
        return self.__dict__.copy()


@dataclass
class DeleteResult:
    deleted_files: int = 0
    deleted_bytes: int = 0
    failed: list[str] = field(default_factory=list)  # in use or no permission
    skipped_links: list[str] = field(default_factory=list)
    remaining_files: int = 0  # found again by the check after deletion
    overwritten_files: int = 0


def _norm(p: Path) -> Path:
    return Path(os.path.normcase(str(p)))


def is_system_path(path: Path) -> bool:
    resolved = _norm(path.resolve())
    for root in _system_roots():
        r = root.resolve() if root.exists() else root
        if _within(resolved, _norm(r)):
            return True
    return False


def check_root(root: Path) -> Path:
    if not root.is_absolute():
        raise UnsafeTarget(f"Root is not absolute: {root}")
    if not root.exists():
        raise UnsafeTarget(f"Root does not exist: {root}")
    if _is_link(root):
        raise UnsafeTarget(f"Root is a link: {root}")
    if is_system_path(root):
        raise UnsafeTarget(f"Root is a system folder: {root}")
    return root.resolve()


def check_target(path: Path, root: Path) -> Path:
    """Raise UnsafeTarget unless `path` is a real (non-link) entry inside `root`."""
    root_r = check_root(root)
    if not path.is_absolute():
        raise UnsafeTarget(f"Not absolute: {path}")
    # No link between the root and the target (inclusive).
    current = path
    while True:
        if _is_link(current):
            raise UnsafeTarget(f"Link in path: {current}")
        if _norm(current) == _norm(root) or current.parent == current:
            break
        current = current.parent
    resolved = path.resolve()
    if not _within(_norm(resolved), _norm(root_r)) or _norm(resolved) == _norm(root_r):
        raise UnsafeTarget(f"Outside the allowed folder: {path}")
    return resolved


def _entry_is_link(entry: os.DirEntry) -> bool:
    if entry.is_symlink():
        return True
    is_junction = getattr(entry, "is_junction", None)  # Python 3.12+
    return bool(is_junction and is_junction())


def walk(path: Path):
    """Yield ('file'|'dir'|'link', Path) bottom-up without ever entering a link or junction.
    os.walk is not used: on Windows it can descend into junctions."""
    try:
        entries = list(os.scandir(path))
    except OSError:
        return
    for entry in entries:
        p = Path(entry.path)
        if _entry_is_link(entry):
            yield "link", p
        elif entry.is_dir(follow_symlinks=False):
            yield from walk(p)
            yield "dir", p
        else:
            yield "file", p


def measure(path: Path) -> tuple[int, int]:
    """(files, bytes) under path, without following links."""
    if _is_link(path):
        return 0, 0
    if path.is_file():
        return 1, path.stat().st_size
    files = size = 0
    for kind, p in walk(path):
        if kind == "file":
            try:
                size += p.lstat().st_size
                files += 1
            except OSError:
                continue
    return files, size


OVERWRITE_CHUNK = 1024 * 1024


def _overwrite(p: Path, size: int) -> None:
    """One pass of random bytes, flushed to disk. Best effort only: on SSDs, flash memory,
    copy-on-write file systems and synced folders the old data can survive elsewhere."""
    with open(p, "r+b", buffering=0) as fh:
        left = size
        while left > 0:
            n = min(OVERWRITE_CHUNK, left)
            fh.write(os.urandom(n))
            left -= n
        os.fsync(fh.fileno())


def _remove_file(p: Path, result: DeleteResult, overwrite: bool = False) -> None:
    try:
        size = p.stat().st_size
        if overwrite and size:
            try:
                _overwrite(p, size)
                result.overwritten_files += 1
            except PermissionError:
                os.chmod(p, stat.S_IWRITE)
                _overwrite(p, size)
                result.overwritten_files += 1
        try:
            os.remove(p)
        except PermissionError:
            os.chmod(p, stat.S_IWRITE)  # read-only files on Windows
            os.remove(p)
        result.deleted_files += 1
        result.deleted_bytes += size
    except FileNotFoundError:
        pass
    except OSError:
        result.failed.append(str(p))


def delete_item(item: PlannedItem, result: DeleteResult, overwrite: bool = False) -> None:
    root = Path(item.root)
    path = Path(item.path)
    if not os.path.lexists(path):
        return
    check_target(path, root)  # re-check right before deleting

    if item.kind == "file":
        if _is_link(path):
            result.skipped_links.append(str(path))
            return
        _remove_file(path, result, overwrite)
        return

    # dir_contents: delete files bottom-up, never entering, following or deleting links.
    if _is_link(path):
        result.skipped_links.append(str(path))
        return
    for kind, p in walk(path):
        if kind == "link":
            result.skipped_links.append(str(p))
        elif kind == "file":
            _remove_file(p, result, overwrite)
        else:
            try:
                p.rmdir()  # only succeeds when empty (a skipped link keeps its folder)
            except OSError:
                pass
    if item.category == "temp" or item.kind == "tree":
        try:
            path.rmdir()  # a temp folder itself can go once empty
        except OSError:
            pass


def verify_gone(items: list[PlannedItem]) -> int:
    """Count regular files still present under the planned paths."""
    remaining = 0
    for item in items:
        p = Path(item.path)
        if not os.path.lexists(p):
            continue
        if item.kind == "file":
            remaining += 0 if _is_link(p) else 1
        else:
            remaining += measure(p)[0]
    return remaining
