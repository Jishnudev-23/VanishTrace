"""The last step of Full Erase: delete VanishTrace's own data.

Removes the database (findings, consents, requests, and the audit log), the dev outbox, any
erase backups, the email and desktop settings, the stored email password, and the data
encryption key in the OS keyring. The desktop window's browser profile is removed when the app
closes, because it is in use until then. With the key gone, encrypted
leftovers (for example in a deleted database file a recovery tool finds) cannot be read.
Plain-text parts of the database (email addresses, scan scope) are only as gone as any other
deleted file, so the usual SSD caveat applies.

A dry run lists what would go. The real run needs the phrase DELETE MY VANISHTRACE DATA.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from pathlib import Path

from .. import email_setup, tray
from ..config import KEYRING_SERVICE, Settings, _flag
from ..crypto import DATA_KEY_NAME
from . import local_fs

PHRASE = "DELETE MY VANISHTRACE DATA"


def default_key_remover() -> str:
    """Delete the data key and the email password from the OS keyring; say what happened."""
    return f"{_remove_email_password()}{_remove_data_key()}"


def _remove_email_password() -> str:
    if _flag("VT_DEV_MODE"):
        return ""  # a test copy sends no email; the stored password belongs to the real app
    try:
        import keyring

        if keyring.get_password(KEYRING_SERVICE, email_setup.PASSWORD_NAME) is None:
            return ""
        keyring.delete_password(KEYRING_SERVICE, email_setup.PASSWORD_NAME)
        return "The email password was deleted from the OS keyring. "
    except Exception as exc:  # noqa: BLE001 - report, do not crash
        return f"Could not delete the email password from the OS keyring ({type(exc).__name__}). "


def remove_window_profile(settings: Settings, attempts: int = 20) -> bool:
    """Delete the desktop window's profile (its cookie and cache) after the window closed.
    WebView2 lets go of the files a moment later, so this tries for a few seconds."""
    root = settings.data_dir.resolve()
    path = root / "webview"
    for _ in range(attempts):
        if not os.path.lexists(path):
            return True
        item = local_fs.PlannedItem(
            str(path), "tree", "vanishtrace_data", path.name, str(root), 0, 0
        )
        try:
            local_fs.delete_item(item, local_fs.DeleteResult())
        except (OSError, local_fs.UnsafeTarget):
            pass
        if os.path.lexists(path):
            time.sleep(0.25)
    return not os.path.lexists(path)


def remove_program_files(settings: Settings) -> bool:
    """After the app has closed: its log and lock file, then the folder itself if it is empty."""
    root = settings.data_dir.resolve()
    for name in ("vanishtrace.log", "vanishtrace.lock"):
        path = root / name
        item = local_fs.PlannedItem(str(path), "file", "vanishtrace_data", name, str(root), 0, 0)
        try:
            local_fs.delete_item(item, local_fs.DeleteResult())
        except (OSError, local_fs.UnsafeTarget):
            pass
        if os.path.lexists(path):
            return False
    try:
        root.rmdir()  # refuses if anything the user put there is left
    except OSError:
        pass
    return True


def _remove_data_key() -> str:
    if os.environ.get(DATA_KEY_NAME):
        return (
            f"The data key comes from the {DATA_KEY_NAME} environment variable. Remove it "
            "from your environment yourself."
        )
    try:
        import keyring

        if keyring.get_password(KEYRING_SERVICE, DATA_KEY_NAME) is None:
            return "No data key was stored in the OS keyring."
        keyring.delete_password(KEYRING_SERVICE, DATA_KEY_NAME)
        return "The data key was deleted from the OS keyring."
    except Exception as exc:  # noqa: BLE001 - report, do not crash
        return f"Could not delete the data key from the OS keyring ({type(exc).__name__})."


def targets(settings: Settings) -> list[Path]:
    db = settings.db_path.resolve()  # absolute: the safe-delete checks refuse relative paths
    return [
        db,
        Path(f"{db}-wal"),
        Path(f"{db}-shm"),
        Path(f"{db}-journal"),
        settings.outbox_dir.resolve(),
        (settings.data_dir / "backups").resolve(),
        (settings.data_dir / email_setup.FILE_NAME).resolve(),
        (settings.data_dir / tray.FILE_NAME).resolve(),
    ]


def preview(settings: Settings) -> dict:
    items = []
    for p in targets(settings):
        if os.path.lexists(p):
            files, size = local_fs.measure(p)
            items.append({"path": str(p), "files": files, "bytes": size})
    return {
        "items": items,
        "files": sum(i["files"] for i in items),
        "bytes": sum(i["bytes"] for i in items),
        "phrase": PHRASE,
        "key": "The data encryption key and the email password in the OS keyring will be deleted "
        "too.",
        "warning": (
            "This cannot be undone. Your findings, consents, erasure request letters, tracker "
            "entries and the audit log are deleted. Save any letters you still need first."
        ),
    }


def run(settings: Settings, key_remover: Callable[[], str]) -> dict:
    data_root = settings.data_dir.resolve()
    res = local_fs.DeleteResult()
    plan = []
    for p in targets(settings):
        if not os.path.lexists(p):
            continue
        kind = "file" if p.is_file() or p.is_symlink() else "tree"
        plan.append(
            local_fs.PlannedItem(str(p), kind, "vanishtrace_data", p.name, str(data_root), 0, 0)
        )
    for attempt in range(5):  # another request may briefly hold the database open
        for item in plan:
            try:
                local_fs.delete_item(item, res)
            except local_fs.UnsafeTarget as exc:
                res.failed.append(str(exc))
        if local_fs.verify_gone(plan) == 0:
            break
        res.failed.clear()
        time.sleep(0.2 * (attempt + 1))
    remaining = local_fs.verify_gone(plan)
    key_message = key_remover()
    try:
        settings.data_dir.rmdir()  # only if empty
    except OSError:
        pass
    return {
        "deleted_files": res.deleted_files,
        "remaining": remaining,
        "failed": res.failed[:20],
        "key": key_message,
        "ok": remaining == 0,
        "note": (
            "Deleted files can be recoverable until overwritten, but the encrypted parts are "
            "unreadable without the key. Uninstall VanishTrace by deleting its folder."
        ),
    }
