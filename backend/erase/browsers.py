"""Find browser profiles and temp files, and plan what Vanish Erase would delete.

Chrome and Edge (Chromium) keep history, cookies and cache in separate files, so those files
are deleted while the browser is closed; the browser creates empty ones on next start.
Bookmarks, saved passwords, extensions and settings are separate files and are never touched.

Firefox keeps history and bookmarks in the same database (places.sqlite). Deleting it would
also delete bookmarks, so VanishTrace does not touch it; instead it shows the steps to clear
history inside Firefox. Cookies (cookies.sqlite), saved form entries (formhistory.sqlite) and
the cache are deleted.

All locations come from a LocalEnv, so tests point them at generated test folders.
"""

from __future__ import annotations

import os
import subprocess  # noqa: S404 - fixed commands, no shell
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .local_fs import PlannedItem, UnsafeTarget, check_root, measure

CHROMIUM_FILES = {
    "history": [
        "History",
        "History-journal",
        "Visited Links",
        "Top Sites",
        "Top Sites-journal",
        "Shortcuts",
        "Shortcuts-journal",
    ],
    "cookies": ["Network/Cookies", "Network/Cookies-journal", "Cookies", "Cookies-journal"],
}
CHROMIUM_CACHE_DIRS = ["Cache", "Code Cache", "GPUCache"]
FIREFOX_FILES = {
    "cookies": ["cookies.sqlite", "cookies.sqlite-wal", "cookies.sqlite-shm"],
    "form_history": ["formhistory.sqlite", "formhistory.sqlite-wal", "formhistory.sqlite-shm"],
}
PROCESS_NAMES = {
    "chrome": {"chrome.exe", "chrome", "google-chrome", "google-chrome-stable"},
    "edge": {"msedge.exe", "msedge", "microsoft-edge", "microsoft-edge-stable"},
    "firefox": {"firefox.exe", "firefox", "firefox-bin"},
}
LABELS = {"chrome": "Chrome", "edge": "Edge", "firefox": "Firefox"}
TEMP_MIN_AGE_SECONDS = 24 * 3600

FIREFOX_HISTORY_STEPS = [
    "Open Firefox.",
    'Press Ctrl+Shift+Delete (on Linux too) to open "Clear browsing data".',
    'Choose the time range "Everything".',
    'Tick "Browsing history" (and "Cookies" and "Cache" if you like).',
    "Click Clear. Bookmarks are kept.",
]


def list_processes() -> set[str]:
    """Names of running processes, lower-case."""
    try:
        if sys.platform == "win32":
            out = subprocess.run(  # noqa: S603, S607 - fixed command
                ["tasklist", "/FO", "CSV", "/NH"],  # noqa: S607 - system tool
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
                # The desktop app has no console; without this a black window flashes up.
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ).stdout
            return {line.split('","')[0].strip('"').lower() for line in out.splitlines() if line}
        out = subprocess.run(  # noqa: S603, S607 - fixed command
            ["ps", "-A", "-o", "comm="],  # noqa: S607 - system tool
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        ).stdout
        return {line.strip().lower() for line in out.splitlines() if line.strip()}
    except (OSError, subprocess.SubprocessError):
        return set()


@dataclass
class LocalEnv:
    platform: str = sys.platform
    local_appdata: Path | None = None
    appdata: Path | None = None
    home: Path = field(default_factory=Path.home)
    temp: Path = field(default_factory=lambda: Path(tempfile.gettempdir()))
    processes: Callable[[], set[str]] = list_processes
    now: Callable[[], float] = time.time
    # Paths never planned for deletion even if inside a root (VanishTrace's own data).
    protected: list[Path] = field(default_factory=list)

    @staticmethod
    def from_system(protected: list[Path] | None = None) -> LocalEnv:
        la = os.environ.get("LOCALAPPDATA")
        ad = os.environ.get("APPDATA")
        return LocalEnv(
            local_appdata=Path(la) if la else None,
            appdata=Path(ad) if ad else None,
            protected=protected or [],
        )

    def chromium_user_data(self, browser: str) -> list[tuple[Path, Path | None]]:
        """(profile root, separate cache root or None) candidates."""
        if self.platform == "win32":
            sub = {"chrome": "Google/Chrome/User Data", "edge": "Microsoft/Edge/User Data"}[browser]
            return [(self.local_appdata / sub, None)] if self.local_appdata else []
        sub = {"chrome": "google-chrome", "edge": "microsoft-edge"}[browser]
        return [(self.home / ".config" / sub, self.home / ".cache" / sub)]

    def firefox_profiles_root(self) -> tuple[Path | None, Path | None]:
        if self.platform == "win32":
            prof = self.appdata / "Mozilla/Firefox/Profiles" if self.appdata else None
            cache = self.local_appdata / "Mozilla/Firefox/Profiles" if self.local_appdata else None
            return prof, cache
        return self.home / ".mozilla/firefox", self.home / ".cache/mozilla/firefox"


@dataclass
class Profile:
    browser: str
    name: str
    path: Path
    cache_path: Path | None

    @property
    def label(self) -> str:
        return f"{LABELS[self.browser]} / {self.name}"


def find_profiles(env: LocalEnv) -> list[Profile]:
    profiles: list[Profile] = []
    for browser in ("chrome", "edge"):
        for user_data, cache_root in env.chromium_user_data(browser):
            if not user_data.is_dir():
                continue
            for entry in sorted(user_data.iterdir()):
                if entry.is_dir() and (entry / "Preferences").is_file():
                    cache = cache_root / entry.name if cache_root else None
                    profiles.append(Profile(browser, entry.name, entry, cache))
    prof_root, cache_root = env.firefox_profiles_root()
    if prof_root and prof_root.is_dir():
        for entry in sorted(prof_root.iterdir()):
            if entry.is_dir() and (entry / "prefs.js").is_file():
                cache = cache_root / entry.name if cache_root else None
                profiles.append(Profile("firefox", entry.name, entry, cache))
    return profiles


def running_browsers(env: LocalEnv) -> set[str]:
    names = env.processes()
    return {b for b, procs in PROCESS_NAMES.items() if names & procs}


def _protected(path: Path, env: LocalEnv) -> bool:
    p = os.path.normcase(str(path.resolve()))
    for prot in env.protected:
        q = os.path.normcase(str(prot.resolve()))
        if p == q or p.startswith(q + os.sep) or q.startswith(p + os.sep):
            return True
    return False


def _add(
    items: list[PlannedItem],
    path: Path,
    kind: str,
    category: str,
    label: str,
    root: Path,
    env: LocalEnv,
) -> None:
    if not os.path.lexists(path) or _protected(path, env):
        return
    try:
        check_root(root)
    except UnsafeTarget:
        return
    files, size = measure(path)
    if kind == "dir_contents" and files == 0:
        return
    items.append(PlannedItem(str(path), kind, category, label, str(root), files, size))


def plan_browser(profile: Profile, categories: set[str], env: LocalEnv) -> list[PlannedItem]:
    items: list[PlannedItem] = []
    p = profile.path
    if profile.browser in ("chrome", "edge"):
        for cat in ("history", "cookies"):
            if cat in categories:
                for rel in CHROMIUM_FILES[cat]:
                    _add(items, p / rel, "file", cat, profile.label, p, env)
        if "cache" in categories:
            for d in CHROMIUM_CACHE_DIRS:
                _add(items, p / d, "dir_contents", "cache", profile.label, p, env)
                if profile.cache_path:
                    _add(
                        items,
                        profile.cache_path / d,
                        "dir_contents",
                        "cache",
                        profile.label,
                        profile.cache_path,
                        env,
                    )
    else:
        for cat in ("cookies", "form_history"):
            if cat in categories or (cat == "form_history" and "history" in categories):
                for rel in FIREFOX_FILES[cat]:
                    _add(items, p / rel, "file", cat, profile.label, p, env)
        if "cache" in categories:
            if profile.cache_path:
                _add(
                    items,
                    profile.cache_path / "cache2",
                    "dir_contents",
                    "cache",
                    profile.label,
                    profile.cache_path,
                    env,
                )
            _add(items, p / "cache2", "dir_contents", "cache", profile.label, p, env)
    return items


def plan_temp(env: LocalEnv) -> list[PlannedItem]:
    """Top-level entries of the user's temp folder not changed for 24 hours."""
    items: list[PlannedItem] = []
    root = env.temp
    try:
        check_root(root)
    except UnsafeTarget:
        return items
    cutoff = env.now() - TEMP_MIN_AGE_SECONDS
    for entry in sorted(root.iterdir()):
        try:
            if entry.is_symlink() or entry.lstat().st_mtime > cutoff:
                continue
        except OSError:
            continue
        kind = "file" if entry.is_file() else "dir_contents"
        _add(items, entry, kind, "temp", "Temp files", root, env)
    return items
