"""Rules enforced by the database schema, the audit log and the local-only guard."""

import sqlite3

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from backend import audit
from backend.clock import FrozenClock
from backend.config import BIND_HOST
from backend.crypto import Crypto
from backend.db import Database


@pytest.fixture
def db(tmp_path):
    return Database(tmp_path / "t.db")


def add_finding(c, crypto, value="alice@example.com", status="found"):
    sid = c.execute(
        "INSERT INTO subject (kind, email, created_at) VALUES ('self', 'a@x.test', 'now')"
    ).lastrowid
    return c.execute(
        "INSERT INTO finding (subject_id, source, type, value_enc, confidence, status, found_at)"
        " VALUES (?, 'test', 'email', ?, 0.9, ?, 'now')",
        (sid, crypto.encrypt(value), status),
    ).lastrowid


def test_audit_log_refuses_update_and_delete(db):
    clock = FrozenClock()
    with db.connect() as c:
        audit.record(c, clock, "alice", "test_event", n=1)
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            c.execute("UPDATE audit_log SET event = 'changed'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            c.execute("DELETE FROM audit_log")


def test_audit_chain_detects_tampering(db):
    clock = FrozenClock()
    with db.connect() as c:
        for i in range(3):
            audit.record(c, clock, "alice", "event", n=i)
        assert audit.verify_chain(c) == (True, None)
        c.execute("DROP TRIGGER audit_log_no_update")
        c.execute("UPDATE audit_log SET detail = '{\"n\":99}' WHERE id = 2")
        assert audit.verify_chain(c) == (False, 2)


def test_findings_are_encrypted_at_rest(db):
    crypto = Crypto(Fernet.generate_key())
    with db.connect() as c:
        fid = add_finding(c, crypto, value="secret-marker-123")
        blob = c.execute("SELECT value_enc FROM finding WHERE id = ?", (fid,)).fetchone()[0]
    assert b"secret-marker-123" not in blob
    assert crypto.decrypt(blob) == "secret-marker-123"


def test_finding_status_must_be_allowed_value(db):
    crypto = Crypto(Fernet.generate_key())
    with db.connect() as c, pytest.raises(sqlite3.IntegrityError):
        add_finding(c, crypto, status="gone")


def test_finding_cannot_be_marked_erased_without_verified_action(db):
    crypto = Crypto(Fernet.generate_key())
    with db.connect() as c:
        fid = add_finding(c, crypto)
        with pytest.raises(sqlite3.IntegrityError, match="verified action"):
            c.execute("UPDATE finding SET status = 'erased' WHERE id = ?", (fid,))
        # A dry-run action does not count.
        c.execute(
            "INSERT INTO action (finding_id, erase_type, status, dry_run, verified_at, date)"
            " VALUES (?, 'vanish', 'done', 1, 'now', 'now')",
            (fid,),
        )
        with pytest.raises(sqlite3.IntegrityError, match="verified action"):
            c.execute("UPDATE finding SET status = 'erased' WHERE id = ?", (fid,))
        # An unverified real action does not count either.
        c.execute(
            "INSERT INTO action (finding_id, erase_type, status, dry_run, date)"
            " VALUES (?, 'vanish', 'done', 0, 'now')",
            (fid,),
        )
        with pytest.raises(sqlite3.IntegrityError, match="verified action"):
            c.execute("UPDATE finding SET status = 'erased' WHERE id = ?", (fid,))
        c.execute(
            "INSERT INTO action (finding_id, erase_type, status, dry_run, verified_at, date)"
            " VALUES (?, 'vanish', 'done', 0, 'now', 'now')",
            (fid,),
        )
        c.execute("UPDATE finding SET status = 'erased' WHERE id = ?", (fid,))


def test_finding_cannot_be_inserted_as_erased(db):
    crypto = Crypto(Fernet.generate_key())
    with db.connect() as c, pytest.raises(sqlite3.IntegrityError):
        add_finding(c, crypto, status="erased")


def test_bind_host_is_loopback():
    assert BIND_HOST == "127.0.0.1"


def test_foreign_host_header_refused(h):
    client = TestClient(h.app, base_url="http://evil.example:8765")
    assert client.get("/api/status").status_code == 400


def test_cross_site_post_refused(h):
    r = h.client.post(
        "/api/auth/request-code",
        json={"email": "a@example.com"},
        headers={"Origin": "http://evil.example"},
    )
    assert r.status_code == 403


def test_no_email_setup_gives_clear_error(tmp_path):
    from backend.config import Settings
    from backend.mailer import NotConfiguredMailer
    from backend.main import create_app

    app = create_app(
        Settings(data_dir=tmp_path),
        FrozenClock(),
        NotConfiguredMailer(),
        Crypto(Fernet.generate_key()),
    )
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    r = client.post("/api/auth/request-code", json={"email": "a@example.com"})
    assert r.status_code == 503
    assert "VT_SMTP_HOST" in r.json()["detail"]


def test_request_connection_works_across_threads(db):
    """Regression: FastAPI may open a dependency's connection on one worker thread and run
    the endpoint on another. That raised ProgrammingError in the first manual run."""
    import threading

    errors = []
    with db.connect() as c:

        def use():
            try:
                c.execute("SELECT 1").fetchone()
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        t = threading.Thread(target=use)
        t.start()
        t.join()
    assert errors == []
