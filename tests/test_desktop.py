"""Desktop app: email setup from the app, and the launcher's helpers (no window is opened)."""

import json
import socket

import pytest

from backend import desktop, email_setup
from tests.conftest import Harness


@pytest.fixture
def sh(tmp_path):
    # Build an app with a factory-made mailer and a fake keyring.
    from backend.main import create_app

    h = Harness(tmp_path)
    passwords, built = [], []

    def factory(settings):
        # One recording mailer, so sign_in() can read the codes; "configured" follows setup.
        h.mailer.configured = bool(settings.smtp_host)
        built.append(settings.smtp_host)
        return h.mailer

    h.app = create_app(
        h.settings,
        clock=h.clock,
        crypto=h.crypto,
        mailer_factory=factory,
        set_smtp_password=passwords.append,
        inline_scans=True,
    )
    from fastapi.testclient import TestClient

    h.client = TestClient(h.app, base_url="http://127.0.0.1:8765")
    h.db = h.app.state.db
    h.passwords, h.built = passwords, built
    return h


SETUP = {
    "host": "smtp.example.com",
    "port": 587,
    "user": "me@example.com",
    "sender": "me@example.com",
    "password": "app-password-123",
}


def test_status_says_email_is_not_configured_on_first_run(sh):
    assert sh.client.get("/api/status").json()["email_configured"] is False


def test_first_run_setup_saves_settings_and_keeps_password_out_of_the_data_folder(sh):
    r = sh.client.post("/api/setup/email", json=SETUP)
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["configured"] and v["host"] == "smtp.example.com" and v["has_password"]
    assert "password" not in v and "app-password-123" not in r.text
    assert sh.passwords == ["app-password-123"]  # went to the keyring
    saved = json.loads((sh.settings.data_dir / "email.json").read_text(encoding="utf-8"))
    assert saved == {
        "host": "smtp.example.com",
        "port": 587,
        "user": "me@example.com",
        "from": "me@example.com",
    }
    for f in sh.settings.data_dir.rglob("*"):
        if f.is_file():
            assert b"app-password-123" not in f.read_bytes(), f
    assert sh.client.get("/api/status").json()["email_configured"] is True
    assert sh.built[-1] == "smtp.example.com"  # mailer rebuilt without a restart


def test_after_the_first_account_only_a_signed_in_user_can_change_it(sh):
    sh.client.post("/api/setup/email", json=SETUP)
    sh.sign_in()
    sh.client.post("/api/auth/logout")
    sh.client.cookies.clear()
    assert sh.client.post("/api/setup/email", json=SETUP).status_code == 401
    assert sh.client.get("/api/setup/email").status_code == 401
    sh.sign_in()
    r = sh.client.post("/api/setup/email", json={**SETUP, "port": 465, "password": ""})
    assert r.status_code == 200 and r.json()["port"] == 465
    assert sh.passwords == ["app-password-123"]  # empty password keeps the stored one


def test_setup_is_audited_without_the_password(sh):
    sh.client.post("/api/setup/email", json=SETUP)
    with sh.db.connect() as c:
        rows = [
            (r["actor"], r["detail"])
            for r in c.execute(
                "SELECT actor, detail FROM audit_log WHERE event = 'email_setup_saved'"
            )
        ]
    assert len(rows) == 1 and rows[0][0] == "first-run"
    assert "app-password-123" not in rows[0][1]
    assert json.loads(rows[0][1])["password_changed"] is True


@pytest.mark.parametrize(
    "bad",
    [
        {"host": ""},
        {"host": "smtp example.com"},
        {"host": "me@smtp.com"},
        {"host": "smtp.example.com:587"},
        {"port": 0},
        {"port": 70000},
        {"sender": "a@example.com\nBcc: x@example.com"},
    ],
)
def test_bad_settings_are_refused(sh, bad):
    assert sh.client.post("/api/setup/email", json={**SETUP, **bad}).status_code == 422


def test_environment_variables_win(sh, monkeypatch):
    monkeypatch.setenv("VT_SMTP_HOST", "env.example.com")
    r = sh.client.post("/api/setup/email", json=SETUP)
    assert r.status_code == 422 and "environment" in r.json()["detail"]
    assert not (sh.settings.data_dir / "email.json").exists()


def test_test_email_goes_to_the_from_address(sh):
    sh.client.post("/api/setup/email", json=SETUP)
    r = sh.client.post("/api/setup/email/test")
    assert r.status_code == 200 and r.json()["to"] == "me@example.com"


def test_saved_file_is_used_at_next_start(tmp_path):
    from backend.config import Settings

    s = Settings(data_dir=tmp_path)
    email_setup.save(
        s,
        email_setup.EmailConfig("smtp.example.com", 2525, "u", "u@example.com"),
        None,
        lambda p: None,
    )
    fresh = Settings(data_dir=tmp_path)
    email_setup.apply(fresh)
    assert (fresh.smtp_host, fresh.smtp_port, fresh.smtp_from) == (
        "smtp.example.com",
        2525,
        "u@example.com",
    )
    (tmp_path / "email.json").write_text("{broken", encoding="utf-8")
    broken = Settings(data_dir=tmp_path)
    email_setup.apply(broken)  # a broken file means "not configured", not a crash
    assert broken.smtp_host is None


# ---- launcher helpers ------------------------------------------------------------------


def test_default_data_dir():
    assert desktop.default_data_dir({"LOCALAPPDATA": r"C:\Users\x\AppData\Local"}).parts[-3:] == (
        "Local",
        "VanishTrace",
        "data",
    )
    assert str(desktop.default_data_dir({"VT_DATA_DIR": "D:/elsewhere"})) in (
        "D:/elsewhere",
        "D:\\elsewhere",
    )


def test_pick_port_uses_the_preferred_port_or_a_free_one():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        busy = s.getsockname()[1]
        other = desktop.pick_port(busy)
        assert other != busy and other > 0
    free = desktop.pick_port(0)
    assert desktop.pick_port(free) == free


def test_only_one_copy_runs_at_a_time(tmp_path):
    first = desktop.SingleInstance(tmp_path)
    assert first.acquire()
    second = desktop.SingleInstance(tmp_path)
    assert not second.acquire()
    first.release()
    assert second.acquire()
    second.release()


def test_desktop_server_binds_to_localhost_only():
    assert desktop.BIND_HOST == "127.0.0.1"
