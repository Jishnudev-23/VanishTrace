"""VanishTrace as a Windows desktop app: the same local server, shown in its own window.

- Data lives in %LOCALAPPDATA%\\VanishTrace\\data (VT_DATA_DIR overrides it). The data key
  stays in the Windows keyring, as before.
- The server still binds to 127.0.0.1 only, on port 8765 or, if that is busy, a free port.
- One copy at a time: a second start brings the first one's window back and exits.
- Closing the window stops the server and the re-scan scheduler, unless the user chose to keep
  VanishTrace running in the tray (see tray.py).

Options: --background starts hidden in the tray (used by "start with Windows");
--remove-data "<phrase>" deletes VanishTrace's own data (used by the uninstaller).

Run from source with: .venv/Scripts/python -m backend.desktop
"""

from __future__ import annotations

import contextlib
import os
import socket
import sys
import threading
import time
from pathlib import Path

from .config import BIND_HOST, Settings
from .startup import BACKGROUND_ARG
from .tray import Controller, ShowSignal

APP_NAME = "VanishTrace"
LOCK_NAME = "vanishtrace.lock"
WINDOW_SIZE = (1280, 860)
MIN_SIZE = (900, 600)


def default_data_dir(env: dict | None = None) -> Path:
    env = os.environ if env is None else env
    if env.get("VT_DATA_DIR"):
        return Path(env["VT_DATA_DIR"])
    base = env.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / APP_NAME / "data"


def pick_port(preferred: int) -> int:
    """The preferred port if it is free on 127.0.0.1, otherwise one the system picks."""
    for port in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((BIND_HOST, port))
            except OSError:
                continue
            return s.getsockname()[1]
    raise RuntimeError("No free local port.")


class SingleInstance:
    """An exclusive lock on a file in the data folder, held while the app runs."""

    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / LOCK_NAME
        self._fh = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+b")  # noqa: SIM115 - held open for the app's lifetime
        try:
            if sys.platform == "win32":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        self._fh = fh
        return True

    def release(self) -> None:
        if self._fh is not None:
            with contextlib.suppress(OSError):
                if sys.platform == "win32":
                    import msvcrt

                    self._fh.seek(0)
                    msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            self._fh.close()
            self._fh = None


def message_box(text: str) -> None:
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, 0x40)  # MB_ICONINFORMATION
    else:
        print(text, file=sys.stderr)  # noqa: T201


def redirect_output(data_dir: Path) -> None:
    """A windowed exe has no console (sys.stdout is None); log to a file instead."""
    if sys.stdout is None or sys.stderr is None:
        log = open(data_dir / "vanishtrace.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
        sys.stdout = sys.stdout or log
        sys.stderr = sys.stderr or log


class Server:
    """uvicorn in a background thread."""

    def __init__(self, app, port: int) -> None:
        import uvicorn

        config = uvicorn.Config(
            app, host=BIND_HOST, port=port, log_level="warning", log_config=None, access_log=False
        )
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True, name="vt-server")

    def start(self, timeout: float = 20.0) -> None:
        self.thread.start()
        deadline = time.monotonic() + timeout
        while not self.server.started:
            if not self.thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError("The local server did not start.")
            time.sleep(0.05)

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=10)


def announce_running() -> None:
    """A named mutex, so the installer and uninstaller can tell that the app is open."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.kernel32.CreateMutexW(None, False, "VanishTraceRunning")  # held until exit


def remove_data(data_dir: Path, phrase: str, key_remover=None) -> int:
    """For the uninstaller. 0: deleted, 1: something is left, 2: wrong phrase, 3: app is open."""
    from .erase import self_delete

    if phrase != self_delete.PHRASE:
        return 2
    if not data_dir.exists():
        return 0
    lock = SingleInstance(data_dir)
    if not lock.acquire():
        return 3
    settings = Settings(data_dir=data_dir)
    try:
        ok = self_delete.run(settings, key_remover or self_delete.default_key_remover)["ok"]
        ok = self_delete.remove_window_profile(settings) and ok
    finally:
        lock.release()
    return 0 if self_delete.remove_program_files(settings) and ok else 1


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    data_dir = default_data_dir()
    if argv[:1] == ["--remove-data"]:
        return remove_data(data_dir, " ".join(argv[1:]))
    hidden = BACKGROUND_ARG in argv
    data_dir.mkdir(parents=True, exist_ok=True)
    redirect_output(data_dir)
    lock = SingleInstance(data_dir)
    signal = ShowSignal(data_dir)
    if not lock.acquire():
        if not hidden and not signal.send():
            message_box("VanishTrace is already running. Look for its icon near the clock.")
        return 0
    announce_running()
    try:
        from .main import create_app

        settings = Settings(data_dir=data_dir)
        settings.port = pick_port(settings.port)
        app = create_app(settings)
        server = Server(app, settings.port)
        server.start()
        control = Controller(data_dir, wiped=lambda: app.state.wiped)
        app.state.desktop = control
        try:
            import webview

            control.tray.start()
            app.state.scheduler.notify = control.on_event
            app.state.scheduler.start_background()  # scheduled re-scans run while the app runs

            webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True  # platform pages, guides
            webview.settings["ALLOW_DOWNLOADS"] = True  # reports (HTML/PDF)
            window = webview.create_window(
                APP_NAME,
                f"http://{BIND_HOST}:{settings.port}/",
                width=WINDOW_SIZE[0],
                height=WINDOW_SIZE[1],
                min_size=MIN_SIZE,
                hidden=hidden,
            )
            window.events.closing += control.on_closing
            control.window = window
            signal.listen(control.open)
            webview.start(
                control.open_if_no_tray if hidden else None,
                private_mode=False,
                storage_path=str(data_dir / "webview"),
            )
        finally:
            signal.stop()
            control.tray.stop()
            app.state.scheduler.stop()
            server.stop()
            if app.state.wiped:  # "delete my data": the window's own profile goes last
                from .erase.self_delete import remove_window_profile

                remove_window_profile(settings)
    except Exception as exc:  # noqa: BLE001 - show the reason instead of vanishing silently
        message_box(f"VanishTrace could not start:\n\n{exc}")
        raise
    finally:
        lock.release()
    return 0


if __name__ == "__main__":
    sys.exit(main())
