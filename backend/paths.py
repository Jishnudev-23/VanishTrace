"""Path safety for files the user selects.

Refuses: missing paths, links (symlinks and Windows junctions, anywhere in the path), anything
that resolves outside what was typed, system folders, folders when a file is expected, wrong
extensions, and files over the size limit. Later phases (erase) reuse this module.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


class UnsafePath(ValueError):
    pass


def _system_roots() -> list[Path]:
    if sys.platform == "win32":
        env = [
            os.environ.get("SystemRoot", r"C:\Windows"),
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
            os.environ.get("ProgramData", r"C:\ProgramData"),
        ]
        return [Path(p) for p in env if p]
    return [
        Path(p)
        for p in (
            "/bin",
            "/boot",
            "/dev",
            "/etc",
            "/lib",
            "/lib64",
            "/proc",
            "/root",
            "/run",
            "/sbin",
            "/sys",
            "/usr",
            "/var/lib",
            "/System",
            "/Library",
        )
    ]


def _is_link(path: Path) -> bool:
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)  # Python 3.12+
    return bool(is_junction and is_junction())


def _within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def check_file(raw: str, suffixes: set[str], max_bytes: int) -> Path:
    """Return a safe, absolute path to a regular file, or raise UnsafePath."""
    if not raw or "\x00" in raw:
        raise UnsafePath("Empty or invalid path.")
    given = Path(raw.strip().strip('"')).expanduser()
    if not given.is_absolute():
        raise UnsafePath(f"Use a full path: {raw}")
    if not given.exists():
        raise UnsafePath(f"Not found: {given}")

    # No link anywhere from the drive root down to the file.
    for part in [given, *given.parents]:
        if _is_link(part):
            raise UnsafePath(f"Links are not followed: {part}")

    resolved = given.resolve(strict=True)
    if os.path.normcase(str(resolved)) != os.path.normcase(str(given.absolute())):
        raise UnsafePath(f"Path resolves somewhere else: {given}")

    for root in _system_roots():
        root_resolved = root.resolve() if root.exists() else root
        if _within(
            Path(os.path.normcase(str(resolved))), Path(os.path.normcase(str(root_resolved)))
        ):
            raise UnsafePath(f"System folders are refused: {resolved}")

    if not resolved.is_file():
        raise UnsafePath(f"Not a regular file: {resolved}")
    if resolved.suffix.lower() not in suffixes:
        raise UnsafePath(f"Unsupported file type {resolved.suffix!r}: {resolved.name}")
    if resolved.stat().st_size > max_bytes:
        raise UnsafePath(f"File is larger than {max_bytes // (1024 * 1024)} MB: {resolved.name}")
    return resolved
