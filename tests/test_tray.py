"""Tray, notifications and "keep running". No window, icon or keyring is touched."""

import json
import sys
import types
import uuid

import pytest

from backend import tray
from backend.config import Settings
from backend.erase import self_delete
from backend.startup import Startup
from tests.conftest import Harness
from tests.test_schedule import schedule
from tests.test_verification import github_case


class FakeRegistry:
    def __init__(self):
        self.values = {}

    def get(self, key, name):
        return self.values.get((key, name))

    def set(self, key, name, value):
        self.values[(key, name)] = value

    def delete(self, key, name):
        self.values.pop((key, name), None)


class FakeTray:
    def __init__(self):
        self.ready, self.sent = True, []

    def notify(self, text):
        self.sent.append(text)


class FakeWindow:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        return lambda: self.calls.append(name)


def controller(path, wiped=False, shutting_down=False):
    c = tray.Controller(path, wiped=lambda: wiped, shutting_down=lambda: shutting_down)
    c.tray, c.window = FakeTray(), FakeWindow()
    c.startup = Startup(FakeRegistry(), available=False)
    return c


@pytest.fixture
def h(tmp_path):
    h = Harness(tmp_path)
    h.sign_in()
    return h


@pytest.mark.parametrize("text", ["", "{", "[]", '{"background": "yes"}', '{"background": true}'])
def test_broken_settings_fall_back_to_quitting_on_close(tmp_path, text):
    (tmp_path / tray.FILE_NAME).write_text(text, encoding="utf-8")
    assert tray.load_prefs(tmp_path) == tray.Prefs(background=False, notify=True)


def test_closing_quits_by_default_and_hides_only_when_chosen(tmp_path):
    c = controller(tmp_path)
    assert c.on_closing() is True
    c.hide_called = []
    c.hide = lambda: c.hide_called.append(1)
    c.set(background=True, notify=True)
    assert c.on_closing() is False  # cancels the close
    assert tray.load_prefs(tmp_path).background is True


def test_closing_always_quits_when_there_is_no_way_back_or_no_data(tmp_path):
    for kwargs in ({"wiped": True}, {"shutting_down": True}):
        c = controller(tmp_path, **kwargs)
        c.set(True, True)
        assert c.on_closing() is True, kwargs
    c = controller(tmp_path)
    c.set(True, True)
    c.tray.ready = False  # the icon could not be shown
    assert c.on_closing() is True


def test_quit_from_the_tray_really_quits(tmp_path):
    c = controller(tmp_path)
    c.set(True, True)
    c.quit()
    assert c.window.calls == ["destroy"] and c.on_closing() is True


def test_the_still_running_hint_is_shown_once(tmp_path):
    c = controller(tmp_path)
    c.hide()
    c.hide()
    assert c.window.calls == ["hide", "hide"] and len(c.tray.sent) == 1


def test_notifications_hold_counts_only(tmp_path):
    c = controller(tmp_path)
    c.on_event({"kind": "finished", "returned": 1, "new": 2, "email": "alice@example.com"})
    assert c.tray.sent == ["Scheduled re-scan finished: 1 came back, 2 new."]
    c.on_event({"kind": "finished", "returned": 0})
    assert c.tray.sent[-1] == "Scheduled re-scan finished: nothing new or returned."
    c.set(False, False)
    c.on_event({"kind": "paused"})
    assert len(c.tray.sent) == 2


def test_a_notification_sent_early_waits_for_the_icon():
    shown = []
    t = tray.Tray(lambda: None, lambda: None)
    t._icon = types.SimpleNamespace(notify=lambda text, title: shown.append(text))
    t.notify("early")
    assert shown == []
    t._on_ready(t._icon)
    t.notify("later")
    assert shown == ["early", "later"]


def test_a_finished_scheduled_rescan_is_reported_once(h):
    events = []
    s = h.app.state.scheduler
    s.notify = events.append
    scan, _ = github_case(h)
    schedule(h, scan["id"], days=7)
    h.clock.advance(days=7)
    s.tick()
    s.check_finished()
    s.check_finished()
    assert [e["kind"] for e in events] == ["finished"]
    assert all(isinstance(v, int) for k, v in events[0].items() if k != "kind")


def test_a_rescan_without_a_result_is_reported_as_failed(h):
    events = []
    s = h.app.state.scheduler
    s.notify = events.append
    scan, _ = github_case(h)  # ended, and an original scan has no verification
    s._watch[scan["id"]] = 0
    for _ in range(4):
        s.check_finished()
    assert events == [{"kind": "failed"}]


def test_a_broken_notification_does_not_stop_the_schedule(h):
    def broken(event):
        raise RuntimeError

    s = h.app.state.scheduler
    s.notify = broken
    scan, _ = github_case(h)
    schedule(h, scan["id"], days=7)
    h.clock.advance(days=7)
    assert [r["outcome"] for r in s.tick()] == ["ran"]
    s.check_finished()
    assert s._watch == {}


def test_settings_api(h, tmp_path):
    body = {"background": True, "notify": False}
    assert h.client.get("/api/desktop").json() == {"available": False}
    assert h.client.post("/api/desktop", json=body).status_code == 404
    h.app.state.desktop = c = controller(h.settings.data_dir)
    r = h.client.post("/api/desktop", json=body)
    assert r.json() == {
        "available": True,
        "tray": True,
        "startup": {"available": False, "enabled": False, "blocked": False},
        **body,
    }
    assert json.loads((h.settings.data_dir / tray.FILE_NAME).read_text()) == body
    assert h.client.post("/api/desktop/test").status_code == 200 and len(c.tray.sent) == 1
    h.client.cookies.clear()
    assert h.client.get("/api/desktop").status_code == 401
    assert h.client.post("/api/desktop", json=body).status_code == 401
    assert h.client.post("/api/desktop/test").status_code == 401


def test_delete_my_data_covers_the_settings_files(h):
    for name in ("email.json", tray.FILE_NAME):
        (h.settings.data_dir / name).write_text("{}", encoding="utf-8")
    url = "/api/full/self-delete"
    h.client.post(url, json={"dry_run": True})
    assert (h.settings.data_dir / "email.json").exists()
    r = h.client.post(url, json={"dry_run": False, "confirm_text": self_delete.PHRASE})
    assert r.json()["ok"], r.text
    assert not (h.settings.data_dir / "email.json").exists()
    assert not (h.settings.data_dir / tray.FILE_NAME).exists()


def test_window_profile_is_removed_and_nothing_else(tmp_path):
    settings = Settings(data_dir=tmp_path / "d")
    (settings.data_dir / "webview" / "Default").mkdir(parents=True)
    (settings.data_dir / "webview" / "Default" / "Cookies").write_text("x")
    (settings.data_dir / "keep.txt").write_text("x")
    assert self_delete.remove_window_profile(settings) is True
    assert [p.name for p in settings.data_dir.iterdir()] == ["keep.txt"]


def test_key_removal_also_removes_the_email_password(monkeypatch):
    store = {"VT_SMTP_PASSWORD": "x", "VT_DATA_KEY": "y", "other": "z"}
    fake = types.ModuleType("keyring")
    fake.get_password = lambda service, name: store.get(name)
    fake.delete_password = lambda service, name: store.pop(name)
    monkeypatch.setitem(sys.modules, "keyring", fake)
    monkeypatch.delenv("VT_DATA_KEY", raising=False)
    monkeypatch.setenv("VT_DEV_MODE", "1")
    assert self_delete._remove_email_password() == "" and "VT_SMTP_PASSWORD" in store
    monkeypatch.delenv("VT_DEV_MODE")
    text = self_delete.default_key_remover()
    assert store == {"other": "z"}
    assert "email password was deleted" in text and "data key was deleted" in text


@pytest.mark.skipif(sys.platform != "win32", reason="Windows events")
def test_second_start_signals_the_first(tmp_path):
    import threading

    signal = tray.ShowSignal(tmp_path / uuid.uuid4().hex)
    assert signal.send() is False  # nobody is listening
    shown = threading.Event()
    signal.listen(shown.set)
    try:
        assert signal.send() is True
        assert shown.wait(5)
    finally:
        signal.stop()
