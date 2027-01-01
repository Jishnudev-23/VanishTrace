"""Addition E-lite 'done when' (replaces Addition E's, agreed with the user on 2027-01-02):
no device data is ever stored, and every action is a link to the platform's own page."""

import json
import re
from urllib.parse import urlparse

import pytest

from backend.devices import guides as device_security
from tests.conftest import Harness


@pytest.fixture
def h(tmp_path):
    h = Harness(tmp_path)
    h.sign_in()
    return h


def test_every_action_is_a_link_to_the_platforms_own_page():
    assert device_security.all_links_official()
    hosts = {
        urlparse(link["url"]).hostname for p in device_security.PLATFORMS for link in p["links"]
    }
    assert hosts <= {
        "www.google.com",
        "support.google.com",
        "www.icloud.com",
        "support.apple.com",
        "account.microsoft.com",
        "support.microsoft.com",
    }
    for p in device_security.PLATFORMS:
        assert p["links"], p["id"]
        assert all(link["url"].startswith("https://") for link in p["links"])


def test_the_guide_covers_google_apple_and_microsoft(h):
    g = h.client.get("/api/devices/guide").json()
    assert [p["id"] for p in g["platforms"]] == ["google", "apple", "microsoft"]
    text = json.dumps(g).lower()
    for needed in (
        "find hub",
        "find devices",
        "account.microsoft.com/devices",
        "sign out",
        "erase",
        "password",
    ):
        assert needed in text, needed


def test_viewing_the_guide_contacts_nothing(h):
    h.client.get("/api/devices/guide")
    assert h.web.requests == [] and h.dns.queries == []


def test_no_device_data_is_ever_stored(h):
    # Tick steps, including with extra fields a client might try to send.
    for step in ("google.review", "apple.lost", "microsoft.password"):
        r = h.client.post(
            "/api/devices/checklist",
            json={
                "step": step,
                "done": True,
                "device": "Alice's iPhone 15",
                "location": "51.5074,-0.1278",
                "imei": "490154203237518",
            },
        )
        assert r.status_code == 200
    with h.db.connect() as c:
        dump = "\n".join(c.iterdump())
        rows = [dict(r) for r in c.execute("SELECT list, step FROM checklist_item")]
        tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        columns = [col[1] for t in tables for col in c.execute(f"PRAGMA table_info({t})")]
    for leaked in ("iPhone 15", "51.5074", "490154203237518", "Alice's"):
        assert leaked not in dump
    assert sorted(rows, key=lambda r: r["step"]) == [
        {"list": "devices", "step": s}
        for s in sorted(("google.review", "apple.lost", "microsoft.password"))
    ]
    assert not any(re.search(r"device|latitude|longitude|location|imei", t) for t in tables)
    assert not any(re.search(r"latitude|longitude|location|imei", col) for col in columns)


def test_only_known_steps_can_be_ticked(h):
    assert (
        h.client.post(
            "/api/devices/checklist", json={"step": "attacker.device", "done": True}
        ).status_code
        == 422
    )
    assert (
        h.client.post("/api/devices/checklist", json={"step": "x" * 41, "done": True}).status_code
        == 422
    )


def test_no_route_accepts_or_returns_device_data(h):
    device_routes = sorted(
        {r.path for r in h.app.routes if getattr(r, "path", "").startswith("/api/devices")}
    )
    assert device_routes == ["/api/devices/checklist", "/api/devices/guide"]


def test_ticks_are_per_user(h):
    h.client.post("/api/devices/checklist", json={"step": "google.review", "done": True})
    h.client.post("/api/auth/logout")
    h.client.cookies.clear()
    h.sign_in("mallory@example.com")
    g = h.client.get("/api/devices/guide").json()
    assert all(s["done_at"] is None for p in g["platforms"] for s in p["steps"])


def test_untick_and_audit(h):
    h.client.post("/api/devices/checklist", json={"step": "google.lost", "done": True})
    h.client.post("/api/devices/checklist", json={"step": "google.lost", "done": False})
    g = h.client.get("/api/devices/guide").json()
    assert (
        next(s for s in g["platforms"][0]["steps"] if s["id"] == "google.lost")["done_at"] is None
    )
    with h.db.connect() as c:
        events = [
            json.loads(r["detail"])
            for r in c.execute("SELECT detail FROM audit_log WHERE event = 'checklist_step'")
        ]
    assert [e["done"] for e in events if e["list"] == "devices"] == [True, False]


def test_needs_sign_in(tmp_path):
    h = Harness(tmp_path)
    assert h.client.get("/api/devices/guide").status_code == 401


def test_assistant_guide_for_lost_devices_uses_the_same_links(tmp_path):
    from backend.assistant import tools as tools_mod

    h = Harness(tmp_path)
    h.sign_in()
    with h.db.connect() as c:
        user = c.execute("SELECT * FROM subject WHERE kind = 'self'").fetchone()
        ctx = tools_mod.ToolContext(c, h.crypto, h.clock, user)
        out = tools_mod.call(ctx, "get_guide", {"topic": "lost_device"})
    assert "never locates" in out["note"]
    assert [p["id"] for p in out["platforms"]] == ["google", "apple", "microsoft"]
