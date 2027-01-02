"""Start with Windows, the uninstaller's data removal, and the update check."""

import json
import os
import re
import sys
import tomllib
import uuid
from pathlib import Path

import pytest

import backend
from backend import desktop, startup
from backend.erase import self_delete
from tests.conftest import Harness
from tests.test_tray import FakeRegistry, controller

ROOT = Path(__file__).resolve().parent.parent
RUN = (startup.RUN_KEY, startup.VALUE_NAME)


@pytest.fixture
def h(tmp_path):
    h = Harness(tmp_path)
    h.sign_in()
    return h


def make(registry=None):
    return startup.Startup(registry or FakeRegistry(), available=True, exe=r"C:\A b\VT.exe")


def test_startup_writes_one_quoted_entry_and_removes_it():
    s = make()
    assert s.view()["enabled"] is False
    s.set(True)
    assert s.registry.values == {RUN: r'"C:\A b\VT.exe" --background'}
    assert s.view() == {"available": True, "enabled": True, "blocked": False}
    s.set(False)
    s.set(False)
    assert s.registry.values == {}


def test_startup_shows_that_task_manager_disabled_it_and_leaves_that_alone():
    s = make()
    key = (startup.APPROVED_KEY, startup.VALUE_NAME)
    s.registry.values[key] = b"\x03" + bytes(11)
    s.set(True)
    assert s.view()["blocked"] is True
    assert s.registry.values[key][0] == 3


def test_startup_is_unavailable_from_source(monkeypatch):
    s = startup.Startup(FakeRegistry())
    assert s.available is False
    s.set(True)
    assert s.registry.values == {}
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("VT_DEV_MODE", "1")
    assert startup.Startup(FakeRegistry()).available is False


@pytest.mark.skipif(
    sys.platform != "win32" or not os.environ.get("CI"), reason="real registry: only on CI"
)
def test_registry_operations_on_a_test_key():
    import winreg

    r, key = startup.Registry(), rf"Software\VanishTraceTest-{uuid.uuid4().hex}"
    assert r.get(key, "x") is None
    r.delete(key, "x")
    r.set(key, "x", "value")
    assert r.get(key, "x") == "value"
    r.delete(key, "x")
    assert r.get(key, "x") is None
    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)


def test_startup_through_the_api_and_cleared_with_the_data(h):
    c = controller(h.settings.data_dir)
    c.startup = make()
    h.app.state.desktop = c
    body = {"background": False, "notify": True}
    assert h.client.post("/api/desktop", json={**body, "startup": True}).json()["startup"][
        "enabled"
    ]
    # Changing another switch leaves it alone.
    assert h.client.post("/api/desktop", json=body).json()["startup"]["enabled"]
    r = h.client.post(
        "/api/full/self-delete", json={"dry_run": False, "confirm_text": self_delete.PHRASE}
    )
    assert r.json()["ok"] and c.startup.registry.values == {}


def test_hidden_start_without_a_tray_icon_shows_the_window(tmp_path):
    c = controller(tmp_path)
    c.open_if_no_tray(0)
    assert c.window.calls == []
    c.tray.ready = False
    c.open_if_no_tray(0)
    assert c.window.calls == ["restore", "show"]


def filled(tmp_path):
    d = tmp_path / "vt" / "data"
    (d / "webview").mkdir(parents=True)
    for name in ("vanishtrace.db", "email.json", "vanishtrace.log", "webview/Cookies"):
        (d / name).write_text("x")
    return d


def test_remove_data_needs_the_exact_phrase(tmp_path):
    d, calls = filled(tmp_path), []
    for phrase in ("", "delete my vanishtrace data", "yes"):
        assert desktop.remove_data(d, phrase, lambda: calls.append(1)) == 2
    assert len(list(d.iterdir())) == 4 and calls == []


def test_remove_data_deletes_only_vanishtrace_files(tmp_path):
    d, calls = filled(tmp_path), []
    (d / "mine.txt").write_text("x")
    assert desktop.remove_data(d, self_delete.PHRASE, lambda: calls.append(1) or "ok") == 0
    assert [p.name for p in d.iterdir()] == ["mine.txt"] and calls == [1]
    (d / "mine.txt").unlink()
    assert desktop.remove_data(d, self_delete.PHRASE, lambda: "ok") == 0
    assert not d.exists() and d.parent.exists()


def test_remove_data_refuses_while_the_app_is_open(tmp_path):
    d = filled(tmp_path)
    lock = desktop.SingleInstance(d)
    assert lock.acquire()
    try:
        assert desktop.remove_data(d, self_delete.PHRASE, lambda: "ok") == 3
    finally:
        lock.release()
    assert (d / "vanishtrace.db").exists()


LATEST = "https://api.github.com/repos/Jishnudev-23/VanishTrace/releases/latest"


def test_update_check(h, monkeypatch):
    monkeypatch.setattr("backend.updates.__version__", "0.9.0")
    url = "/api/updates/check"
    assert h.web.requests == []  # never asked by itself
    assert h.client.post(url).json() == {
        "current": "0.9.0",
        "latest": None,
        "newer": False,
        "url": None,
    }
    h.web.routes[LATEST] = (200, {"tag_name": "v0.10.0", "html_url": "https://evil.example"})
    r = h.client.post(url).json()
    assert r["newer"] is True and r["latest"] == "0.10.0"
    assert r["url"] == "https://github.com/Jishnudev-23/VanishTrace/releases/tag/v0.10.0"
    h.web.routes[LATEST] = (200, {"tag_name": "v0.9.0"})
    assert h.client.post(url).json()["newer"] is False
    for bad in ((200, {"tag_name": "<b>v1</b>"}), (200, {}), (500, {})):
        h.web.routes[LATEST] = bad
        assert h.client.post(url).status_code == 502
    sent = h.web.requests[-1]
    assert sent.content == b"" and "alice" not in str(sent.headers) + str(sent.url)
    h.client.cookies.clear()
    assert h.client.post(url).status_code == 401


def test_version_is_the_same_everywhere():
    assert re.fullmatch(r"\d+\.\d+\.\d+", backend.__version__)
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    package = json.loads((ROOT / "frontend/package.json").read_text(encoding="utf-8"))
    assert project["project"]["version"] == package["version"] == backend.__version__


def test_the_installer_uses_the_same_names_as_the_app():
    text = (ROOT / "packaging/installer.iss").read_text(encoding="utf-8")
    assert self_delete.PHRASE in text and "AppMutex=VanishTraceRunning" in text
    assert startup.RUN_KEY in text and f'ValueName: "{startup.VALUE_NAME}"' in text
