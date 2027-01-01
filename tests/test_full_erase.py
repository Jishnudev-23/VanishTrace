"""Phase 5: Full Erase. File tests use generated folders under tmp_path only."""

import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from backend.erase import files as files_mod
from backend.erase import local_fs
from backend.erase import requests as req
from tests.conftest import Harness
from tests.test_recon_sources import make_mbox


@pytest.fixture
def h(tmp_path):
    h = Harness(tmp_path)
    h.sign_in()
    return h


def inbox_finding(h, tmp_path) -> int:
    mbox = make_mbox(
        tmp_path / "me.mbox",
        [
            (
                "Shop <hi@mail.shopsite.example>",
                "alice@example.com",
                "Welcome to Shop",
                "Tue, 03 Mar 2020 10:00:00 +0000",
                "x",
            )
        ],
    )
    scan = h.scan(mode="self", mbox_paths=[str(mbox)])
    return next(f["id"] for f in scan["findings"] if f["type"] == "account")


# ---- erasure request letters ---------------------------------------------------------------


def test_gdpr_letter_cites_article_17_and_one_month():
    subject, body, warnings = req.draft_letter(
        "gdpr",
        "Shop Ltd",
        "Alice Example",
        "alice@example.com",
        ["username: alice99"],
        date(2027, 1, 1),
    )
    assert "Article 17" in subject
    assert "within one month" in body and "Article 12(3)" in body
    assert "alice@example.com" in body and "username: alice99" in body and "Alice Example" in body
    assert warnings == []


def test_dpdp_letter_is_marked_not_in_force_before_13_may_2027():
    _, body, warnings = req.draft_letter(
        "dpdp", "Shop", "A", "a@example.com", [], date(2027, 5, 12)
    )
    assert "Section 12" in body and "ninety days" in body
    assert warnings and "13 May 2027" in warnings[0]
    _, _, later = req.draft_letter("dpdp", "Shop", "A", "a@example.com", [], date(2027, 5, 13))
    assert later == []


def test_law_options_show_dpdp_in_force_date(h):
    laws = {x["id"]: x for x in h.client.get("/api/full/laws").json()}
    assert laws["dpdp"]["in_force"] is False and laws["dpdp"]["from"] == "2027-05-13"
    assert laws["gdpr"]["in_force"] is True


def test_due_dates():
    assert req.due_date("gdpr", date(2027, 1, 31)) == date(2027, 2, 28)
    assert req.due_date("gdpr", date(2027, 3, 15)) == date(2027, 4, 15)
    assert req.due_date("dpdp", date(2027, 6, 1)) == date(2027, 8, 30)
    assert req.due_date("generic", date(2027, 6, 1)) == date(2027, 7, 1)


def test_draft_from_a_finding_fills_in_the_site(h, tmp_path):
    fid = inbox_finding(h, tmp_path)
    r = h.client.post("/api/full/requests/draft", json={"law": "gdpr", "finding_id": fid})
    assert r.status_code == 200
    d = r.json()
    assert d["organisation"] == "shopsite.example"
    assert "shopsite.example" in d["body"]


def test_requests_refuse_target_findings(h):
    cid = h.granted_consent(usernames=["bobby"])
    h.web.routes["https://api.github.com/users/bobby"] = (200, {"login": "bobby"})
    fid = h.scan(mode="target", consent_id=cid)["findings"][0]["id"]
    r = h.client.post("/api/full/requests/draft", json={"law": "gdpr", "finding_id": fid})
    assert r.status_code == 403


def save(h, fid=None, law="gdpr", body="Dear team, please erase SECRET-LETTER-TEXT."):
    r = h.client.post(
        "/api/full/requests",
        json={
            "law": law,
            "finding_id": fid,
            "organisation": "Shop",
            "contact": "privacy@shop.example",
            "subject": "Erasure",
            "body": body,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_request_tracker_dates_and_encryption(h):
    saved = save(h)
    assert saved["status"] == "draft" and saved["due_at"] is None
    r = h.client.post(
        f"/api/full/requests/{saved['id']}/status", json={"status": "sent", "sent_on": "2027-01-01"}
    )
    assert r.json()["due_at"] == "2027-02-01" and not r.json()["overdue"]
    h.clock.advance(days=40)
    h.sign_in()  # the 12-hour session expired meanwhile
    listed = h.client.get("/api/full/requests").json()
    assert listed[0]["overdue"] is True
    with h.db.connect() as c:
        assert "SECRET-LETTER-TEXT" not in "\n".join(c.iterdump())


def test_completed_request_makes_finding_pending_not_erased(h, tmp_path):
    fid = inbox_finding(h, tmp_path)
    saved = save(h, fid)
    h.client.post(f"/api/full/requests/{saved['id']}/status", json={"status": "completed"})
    with h.db.connect() as c:
        assert (
            c.execute("SELECT status FROM finding WHERE id = ?", (fid,)).fetchone()[0] == "pending"
        )
        act = c.execute(
            "SELECT * FROM action WHERE finding_id = ? AND erase_type = 'full'", (fid,)
        ).fetchone()
        assert act["verified_at"] is None and act["status"] == "request_completed"


@pytest.mark.parametrize("status", ["refused", "cannot_remove"])
def test_refused_or_impossible_requests_are_recorded_on_the_finding(h, tmp_path, status):
    fid = inbox_finding(h, tmp_path)
    saved = save(h, fid)
    h.client.post(f"/api/full/requests/{saved['id']}/status", json={"status": status})
    with h.db.connect() as c:
        assert c.execute("SELECT status FROM finding WHERE id = ?", (fid,)).fetchone()[0] == status


def test_other_users_cannot_touch_a_request(h):
    saved = save(h)
    h.client.post("/api/auth/logout")
    h.client.cookies.clear()
    h.sign_in("mallory@example.com")
    assert h.client.get("/api/full/requests").json() == []
    r = h.client.post(f"/api/full/requests/{saved['id']}/status", json={"status": "sent"})
    assert r.status_code == 404


# ---- data broker tracker -------------------------------------------------------------------


def test_broker_tracker(h):
    assert (
        h.client.post(
            "/api/full/brokers", json={"name": "Example People", "url": "javascript:alert(1)"}
        ).status_code
        == 422
    )
    b = h.client.post(
        "/api/full/brokers", json={"name": "Example People", "url": "https://people.example/optout"}
    ).json()
    assert b["status"] == "to_do" and b["search_url"].startswith("https://duckduckgo.com/")
    r = h.client.post(
        f"/api/full/brokers/{b['id']}/status", json={"status": "requested", "notes": "ref NOTE-123"}
    ).json()
    assert r["requested_at"] == "2027-01-01" and r["follow_up_at"] == "2027-02-15"
    r = h.client.post(f"/api/full/brokers/{b['id']}/status", json={"status": "removed"}).json()
    assert r["follow_up_at"] == "2027-04-01" and r["notes"] == "ref NOTE-123"
    h.clock.advance(days=91)
    h.sign_in()  # the 12-hour session expired meanwhile
    assert h.client.get("/api/full/brokers").json()[0]["due"] is True
    with h.db.connect() as c:
        assert "NOTE-123" not in "\n".join(c.iterdump())


# ---- selected file and folder deletion -----------------------------------------------------


def make_tree(root: Path) -> Path:
    for rel in ("old-project/a.txt", "old-project/sub/b.txt", "old-project/sub/deep/c.txt"):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("data")
    return root / "old-project"


def files_preview(h, paths, overwrite=False):
    r = h.client.post(
        "/api/full/files/preview", json={"paths": [str(p) for p in paths], "overwrite": overwrite}
    )
    assert r.status_code == 201, r.text
    return r.json()


def real_run(h, job):
    r = h.client.post(
        f"/api/erase/jobs/{job['id']}/run",
        json={
            "dry_run": False,
            "confirm_text": job["confirm_phrase"],
            "backup": "skip",
            "backup_acknowledged": True,
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_selected_deletion_is_dry_run_by_default_and_warns_about_ssds(h):
    work = h.computer.root / "work"
    folder = make_tree(work)
    single = work / "notes.txt"
    single.write_text("x")
    job = files_preview(h, [folder, single])
    assert job["confirm_phrase"] == "DELETE 4 FILES"
    assert any("SSD" in w for w in job["summary"]["warnings"])
    h.client.post(f"/api/erase/jobs/{job['id']}/run", json={})
    assert folder.exists() and single.exists()


def test_selected_folder_and_file_are_deleted_and_checked(h):
    work = h.computer.root / "work"
    folder = make_tree(work)
    single = work / "notes.txt"
    single.write_text("x")
    keep = work / "keep.txt"
    keep.write_text("keep")
    out = real_run(h, files_preview(h, [folder, single]))
    assert out["result"]["ok"] and out["result"]["changed"] == 4
    assert out["result"]["remaining"] == 0
    assert not folder.exists() and not single.exists() and keep.exists()
    assert "SSD" in out["result"]["note"]


def test_overwrite_replaces_content_before_delete(tmp_path):
    f = tmp_path / "secret.bin"
    f.write_bytes(b"TOP-SECRET" * 1000)
    local_fs._overwrite(f, f.stat().st_size)
    data = f.read_bytes()
    assert len(data) == 10_000 and b"TOP-SECRET" not in data


def test_overwrite_option_is_reported(h):
    work = h.computer.root / "work"
    f = work / "a.bin"
    work.mkdir(parents=True)
    f.write_bytes(b"x" * 5000)
    job = files_preview(h, [f], overwrite=True)
    assert job["summary"]["overwrite"] is True
    out = real_run(h, job)
    assert out["result"]["overwritten"] == 1 and not f.exists()


def test_refused_selections(h):
    env = h.computer.env
    env.home.mkdir(parents=True, exist_ok=True)
    docs = env.home / "Documents"
    docs.mkdir()
    (docs / "cv.txt").write_text("x")
    bad = [
        env.home,
        docs,
        h.settings.data_dir,
        files_mod.PROGRAM_DIR,
        Path(os.path.abspath(os.sep)),
        h.computer.root / "missing.txt",
        "relative/path.txt",
    ]
    h.settings.data_dir.mkdir(parents=True, exist_ok=True)
    env.protected.append(h.settings.data_dir)
    job = files_preview(h, bad)
    assert job["summary"]["files"] == 0
    problems = " ".join(job["summary"]["problems"])
    for text in (
        "home folder",
        "Whole 'Documents'",
        "VanishTrace's data",
        "VanishTrace itself",
        "whole drive",
        "Not found",
        "full path",
    ):
        assert text in problems, text
    # Inside Documents is fine.
    ok = files_preview(h, [docs / "cv.txt"])
    assert ok["summary"]["files"] == 1


@pytest.mark.skipif(sys.platform != "win32", reason="Windows system folder")
def test_system_folder_files_are_refused(h):
    target = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "win.ini")
    if not os.path.exists(target):
        pytest.skip("win.ini not present")
    job = files_preview(h, [target])
    assert job["summary"]["files"] == 0 and "system" in " ".join(job["summary"]["problems"])


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are Windows-only")
def test_junction_selected_or_inside_folder_is_never_followed(h):
    work = h.computer.root / "work"
    folder = make_tree(work)
    precious = h.computer.root / "precious"
    precious.mkdir()
    (precious / "photo.jpg").write_text("keep me")
    made = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(folder / "link"), str(precious)],
        capture_output=True,
        check=False,
    )
    if made.returncode != 0:
        pytest.skip("could not create a junction")
    job = files_preview(h, [folder / "link"])
    assert job["summary"]["files"] == 0 and "Links" in " ".join(job["summary"]["problems"])
    out = real_run(h, files_preview(h, [folder]))
    assert (precious / "photo.jpg").exists()
    assert out["result"]["skipped_links"] >= 1


def test_synced_folder_gets_a_warning(h):
    synced = h.computer.root / "OneDrive - Personal" / "old.txt"
    synced.parent.mkdir(parents=True)
    synced.write_text("x")
    job = files_preview(h, [synced])
    assert any("synced folder" in w for w in job["summary"]["warnings"])


def test_nested_selection_is_refused(h):
    folder = make_tree(h.computer.root / "work")
    job = files_preview(h, [folder, folder / "a.txt"])
    assert job["summary"]["files"] == 3
    assert any("inside another" in p for p in job["summary"]["problems"])


# ---- device guides -------------------------------------------------------------------------


def test_device_guides_cover_the_plan(h):
    d = h.client.get("/api/full/devices").json()
    ids = {g["id"] for g in d["guides"]}
    assert {
        "drive_ssd",
        "drive_hdd",
        "android",
        "iphone",
        "cloud",
        "tv",
        "router",
        "watch",
        "speaker",
        "usb",
    } <= ids
    assert d["before"]
    assert all(g["steps"] for g in d["guides"])


# ---- delete VanishTrace's own data ---------------------------------------------------------


def test_self_delete_dry_run_then_real_run(tmp_path):
    h = Harness(tmp_path)
    h.sign_in()
    (h.settings.data_dir / "backups" / "job-1").mkdir(parents=True)
    (h.settings.data_dir / "backups" / "job-1" / "History").write_text("x")
    (h.settings.data_dir / "outbox").mkdir()
    (h.settings.data_dir / "outbox" / "1.eml").write_text("code")

    preview = h.client.get("/api/full/self-delete").json()
    assert preview["phrase"] == "DELETE MY VANISHTRACE DATA"
    assert any(i["path"].endswith("vanishtrace.db") for i in preview["items"])

    r = h.client.post("/api/full/self-delete", json={})
    assert r.json()["dry_run"] is True
    assert h.settings.db_path.exists()

    r = h.client.post(
        "/api/full/self-delete", json={"dry_run": False, "confirm_text": "delete my data"}
    )
    assert r.status_code == 400 and h.settings.db_path.exists()

    r = h.client.post(
        "/api/full/self-delete",
        json={"dry_run": False, "confirm_text": "DELETE MY VANISHTRACE DATA"},
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["ok"] and out["remaining"] == 0 and out["key"]
    for p in (h.settings.db_path, h.settings.data_dir / "backups", h.settings.data_dir / "outbox"):
        assert not p.exists(), p
    # The app refuses everything afterwards until restarted.
    assert h.client.get("/api/me").status_code == 410
    assert h.client.get("/api/status").json()["wiped"] is True
    assert h.client.post("/api/scans", json={"mode": "self"}).status_code == 410


def test_self_delete_removes_keyring_key(tmp_path):
    from cryptography.fernet import Fernet
    from fastapi.testclient import TestClient

    from backend.clock import FrozenClock
    from backend.config import Settings
    from backend.crypto import Crypto
    from backend.mailer import MemoryMailer
    from backend.main import create_app
    from tests.conftest import FakeComputer

    calls = []
    mailer = MemoryMailer()
    app = create_app(
        Settings(data_dir=tmp_path / "d"),
        FrozenClock(),
        mailer,
        Crypto(Fernet.generate_key()),
        local_env=FakeComputer(tmp_path / "c").env,
        key_remover=lambda: calls.append(1) or "key deleted",
    )
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    client.post("/api/auth/request-code", json={"email": "a@example.com"})
    import re

    code = re.findall(r"\b\d{6}\b", mailer.sent[-1].body)[-1]
    client.post("/api/auth/verify", json={"email": "a@example.com", "code": code})
    r = client.post(
        "/api/full/self-delete",
        json={"dry_run": False, "confirm_text": "DELETE MY VANISHTRACE DATA"},
    )
    assert r.json()["key"] == "key deleted" and calls == [1]


def test_self_delete_needs_sign_in(tmp_path):
    h = Harness(tmp_path)
    r = h.client.post(
        "/api/full/self-delete",
        json={"dry_run": False, "confirm_text": "DELETE MY VANISHTRACE DATA"},
    )
    assert r.status_code == 401 and h.settings.db_path.exists()
