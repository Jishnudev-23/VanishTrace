"""Start with Windows: one value under the user's own Run key (no administrator rights).

Off by default. Only the built app can switch it on: a copy run from source or in dev mode would
start in the wrong state. If the user disabled the entry in Task Manager, that choice is shown
and never overridden.
"""

from __future__ import annotations

import sys
from contextlib import suppress

from .config import _flag

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
VALUE_NAME = "VanishTrace"
BACKGROUND_ARG = "--background"


class Registry:
    """The few registry operations needed, on HKEY_CURRENT_USER only."""

    def get(self, key: str, name: str):
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                return winreg.QueryValueEx(k, name)[0]
        except OSError:
            return None

    def set(self, key: str, name: str, value: str) -> None:
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)

    def delete(self, key: str, name: str) -> None:
        import winreg

        with (
            suppress(FileNotFoundError),
            winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k,
        ):
            winreg.DeleteValue(k, name)


class Startup:
    def __init__(self, registry=None, available: bool | None = None, exe: str | None = None):
        self.registry = registry or Registry()
        self.command = f'"{exe or sys.executable}" {BACKGROUND_ARG}'
        if available is None:
            available = (
                sys.platform == "win32"
                and bool(getattr(sys, "frozen", False))
                and not _flag("VT_DEV_MODE")
            )
        self.available = available

    def view(self) -> dict:
        if not self.available:
            return {"available": False, "enabled": False, "blocked": False}
        enabled = self.registry.get(RUN_KEY, VALUE_NAME) == self.command
        # Windows stores a Task Manager "Disabled" as an odd first byte.
        approved = self.registry.get(APPROVED_KEY, VALUE_NAME)
        blocked = isinstance(approved, bytes) and bool(approved) and approved[0] % 2 == 1
        return {"available": True, "enabled": enabled, "blocked": enabled and blocked}

    def set(self, enabled: bool) -> None:
        if not self.available:
            return
        if enabled:
            self.registry.set(RUN_KEY, VALUE_NAME, self.command)
        else:
            self.registry.delete(RUN_KEY, VALUE_NAME)
