"""Tray icon, notifications and "keep running" for the desktop app.

- Off by default: closing the window quits VanishTrace, unless the user switches "keep running
  in the tray" on. Even then the app always quits when Windows shuts down, when its data was
  deleted, or when the tray icon could not be shown (there would be no way to get back).
- Notifications can be read by anyone near the screen, so they hold counts only: never an
  email address, a site or any scanned text.
- Settings live in <data dir>/desktop.json. They are not secret.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from .startup import Startup

APP_NAME = "VanishTrace"
FILE_NAME = "desktop.json"


@dataclass
class Prefs:
    background: bool = False  # closing the window hides it instead of quitting
    notify: bool = True  # tell the user about scheduled re-scans


def load_prefs(data_dir: Path) -> Prefs:
    try:
        data = json.loads((data_dir / FILE_NAME).read_text(encoding="utf-8"))
        return Prefs(background=data["background"] is True, notify=data["notify"] is True)
    except (OSError, ValueError, KeyError, TypeError):
        return Prefs()  # missing or broken file: the safe defaults


def save_prefs(data_dir: Path, prefs: Prefs) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / FILE_NAME).write_text(json.dumps(asdict(prefs)), encoding="utf-8")


def event_text(event: dict) -> str | None:
    """The notification for a scheduler event: counts only, no personal data."""
    kind = event.get("kind")
    if kind == "paused":
        return "A scheduled re-scan was paused. Open VanishTrace to see why."
    if kind == "failed":
        return "A scheduled re-scan did not finish. Open VanishTrace for details."
    if kind != "finished":
        return None
    parts = [
        f"{int(event.get(key) or 0)} {label}"
        for key, label in (
            ("returned", "came back"),
            ("new", "new"),
            ("still_found", "still found"),
            ("verified_erased", "verified erased"),
        )
        if event.get(key)
    ]
    return "Scheduled re-scan finished: " + (", ".join(parts) or "nothing new or returned") + "."


def draw_icon(size: int = 64):
    """The app icon: a shield with a trace that fades out."""
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size / 256
    shield = [(128, 12), (228, 48), (220, 152), (128, 244), (36, 152), (28, 48)]
    d.polygon([(x * s, y * s) for x, y in shield], fill=(59, 111, 181, 255))
    for x, r, alpha in ((88, 24, 255), (138, 19, 170), (180, 14, 95)):
        dot = Image.new("RGBA", img.size, (0, 0, 0, 0))
        box = [(x - r) * s, (128 - r) * s, (x + r) * s, (128 + r) * s]
        ImageDraw.Draw(dot).ellipse(box, fill=(255, 255, 255, alpha))
        img = Image.alpha_composite(img, dot)
    return img


class Tray:
    """The icon near the clock. Everything here runs outside the window's thread."""

    def __init__(self, on_open: Callable[[], None], on_quit: Callable[[], None]) -> None:
        self.on_open, self.on_quit = on_open, on_quit
        self.ready = False
        self._icon = None
        self._waiting: list[str] = []
        self._lock = threading.Lock()

    def start(self) -> None:
        try:
            import pystray
        except Exception:  # noqa: BLE001 - no tray support here: the app works without it
            return
        menu = pystray.Menu(
            pystray.MenuItem("Open VanishTrace", lambda: self.on_open(), default=True),
            pystray.MenuItem("Quit", lambda: self.on_quit()),
        )
        self._icon = pystray.Icon(APP_NAME, draw_icon(), APP_NAME, menu)
        threading.Thread(target=self._run, daemon=True, name="vt-tray").start()

    def _run(self) -> None:
        try:
            self._icon.run(setup=self._on_ready)
        finally:
            self.ready = False

    def _on_ready(self, icon) -> None:
        icon.visible = True
        with self._lock:
            self.ready = True
            waiting, self._waiting = self._waiting, []
        for text in waiting:
            self._show(text)

    def notify(self, text: str) -> None:
        with self._lock:
            if not self.ready:
                self._waiting.append(text)  # shown once the icon is there
                return
        self._show(text)

    def _show(self, text: str) -> None:
        with contextlib.suppress(Exception):  # a missed notification must not stop a scan
            self._icon.notify(text, APP_NAME)

    def stop(self) -> None:
        if self._icon is not None:
            with contextlib.suppress(Exception):
                self._icon.stop()


def windows_shutting_down() -> bool:
    if sys.platform != "win32":
        return False
    import ctypes

    return bool(ctypes.windll.user32.GetSystemMetrics(0x2000))  # SM_SHUTTINGDOWN


class Controller:
    """Decides what closing the window does, and passes scheduler events to the tray."""

    def __init__(
        self,
        data_dir: Path,
        wiped: Callable[[], bool] = lambda: False,
        shutting_down: Callable[[], bool] = windows_shutting_down,
    ) -> None:
        self.data_dir, self.wiped, self.shutting_down = data_dir, wiped, shutting_down
        self.prefs = load_prefs(data_dir)
        self.tray = Tray(self.open, self.quit)
        self.startup = Startup()
        self.window = None
        self.quitting = False
        self._told = False

    def set(self, background: bool, notify: bool) -> None:
        self.prefs = Prefs(background, notify)
        save_prefs(self.data_dir, self.prefs)

    def on_event(self, event: dict) -> None:
        text = event_text(event)
        if text and self.prefs.notify and not self.wiped():
            self.tray.notify(text)

    def keeps_running(self) -> bool:
        return (
            self.prefs.background
            and self.tray.ready
            and not self.quitting
            and not self.wiped()
            and not self.shutting_down()
        )

    def on_closing(self) -> bool:
        """pywebview's closing event: False cancels the close."""
        if not self.keeps_running():
            return True
        # Hiding needs the window's own thread, which is busy until this returns.
        threading.Timer(0.05, self.hide).start()
        return False

    def hide(self) -> None:
        if self.window is not None:
            self.window.hide()
        if not self._told:
            self._told = True
            self.tray.notify("Still running here. Right-click this icon to quit.")

    def open(self) -> None:
        if self.window is not None:
            with contextlib.suppress(Exception):  # the window may be closing right now
                self.window.restore()
                self.window.show()

    def open_if_no_tray(self, seconds: float = 10.0) -> None:
        """After a hidden start: without an icon the user could not reach the app."""
        deadline = time.monotonic() + seconds
        while not self.tray.ready and time.monotonic() < deadline:
            time.sleep(0.1)
        if not self.tray.ready:
            self.open()

    def quit(self) -> None:
        self.quitting = True
        if self.window is not None:
            with contextlib.suppress(Exception):
                self.window.destroy()


class ShowSignal:
    """Lets a second start bring the running copy's window back (a named Windows event).

    It carries no data. The name is per user session and data folder."""

    def __init__(self, data_dir: Path) -> None:
        digest = hashlib.sha256(str(data_dir.resolve()).lower().encode()).hexdigest()[:16]
        self.name = f"Local\\VanishTrace-show-{digest}"
        self._stop = threading.Event()

    @staticmethod
    def _api():
        import ctypes
        from ctypes import wintypes

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateEventW.restype = k.OpenEventW.restype = wintypes.HANDLE
        k.CreateEventW.argtypes = [
            wintypes.LPVOID,
            wintypes.BOOL,
            wintypes.BOOL,
            wintypes.LPCWSTR,
        ]
        k.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k.SetEvent.argtypes = k.CloseHandle.argtypes = [wintypes.HANDLE]
        return k

    def listen(self, on_show: Callable[[], None]) -> None:
        if sys.platform != "win32":
            return
        k = self._api()
        handle = k.CreateEventW(None, False, False, self.name)
        if not handle:
            return

        def loop() -> None:
            while not self._stop.is_set():
                if k.WaitForSingleObject(handle, 500) == 0 and not self._stop.is_set():
                    on_show()
            k.CloseHandle(handle)

        threading.Thread(target=loop, daemon=True, name="vt-show").start()

    def send(self) -> bool:
        """True if a running copy was told to show its window."""
        if sys.platform != "win32":
            return False
        import ctypes

        k = self._api()
        handle = k.OpenEventW(0x0002, False, self.name)  # EVENT_MODIFY_STATE
        if not handle:
            return False
        ctypes.windll.user32.AllowSetForegroundWindow(-1)  # let the other copy come forward
        ok = bool(k.SetEvent(handle))
        k.CloseHandle(handle)
        return ok

    def stop(self) -> None:
        self._stop.set()
