"""Addition B 'done when': both versions show identical counts and statuses.

One case with every status (found, pending, erased, refused, cannot remove) is reported; the
simple and technical versions are downloaded as HTML and PDF, and the counts and the status
of every finding are read back out of all four files and compared with each other and with
the database."""

import io
import json
import re
from html import unescape

import pytest
from pypdf import PdfReader

from backend.assistant import cloud_optin
from backend.assistant.llm import FakeLLM, LLMReply
from backend.reports import snapshot
from tests.conftest import TARGET, USER, Harness
from tests.test_recon_sources import make_jpeg, make_mbox

STATUS_RE = re.compile(r"\bF(\d+)\b\W{0,6}(found|pending|erased|refused|cannot remove)\b")
COUNT_RES = {
    "total": re.compile(r"Total findings:\s*(\d+)"),
    "levels": re.compile(
        r"High risk:\s*(\d+)\s*\|\s*Medium risk:\s*(\d+)\s*\|\s*Low risk:\s*"
        r"(\d+)\s*\|\s*Not scored:\s*(\d+)"
    ),
    "statuses": re.compile(
        r"Found:\s*(\d+)\s*\|\s*Pending:\s*(\d+)\s*\|\s*Erased:\s*(\d+)\s*\|"
        r"\s*Refused:\s*(\d+)\s*\|\s*Cannot remove:\s*(\d+)\s*\|\s*Returned:"
        r"\s*(\d+)"
    ),
}


def text_of(data: bytes, fmt: str) -> str:
    if fmt == "pdf":
        return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(data)).pages)
    return unescape(re.sub(r"<[^>]+>", " ", data.decode("utf-8")))


def counts_in(text: str) -> dict:
    flat = " ".join(text.split())
    return {k: rx.search(flat).groups() for k, rx in COUNT_RES.items()}


def statuses_in(text: str) -> dict:
    flat = " ".join(text.split())
    out = {}
    for ref, status in STATUS_RE.findall(flat):
        out.setdefault(int(ref), status)
    return out


def download(h, rid, version, fmt):
    r = h.client.get(f"/api/reports/{rid}/{version}.{fmt}?acknowledge=1")
    assert r.status_code == 200, r.text
    return r.content


def tick_all(h, fid):
    for step in ("recover", "remove_content", "delete", "confirm"):
        h.client.post(f"/api/erase/accounts/{fid}/steps", json={"step": step, "done": True})


def request_outcome(h, fid, status):
    r = h.client.post(
        "/api/full/requests",
        json={
            "law": "gdpr",
            "finding_id": fid,
            "organisation": "Org",
            "subject": "Erasure",
            "body": "Please erase.",
        },
    )
    h.client.post(f"/api/full/requests/{r.json()['id']}/status", json={"status": status})


def full_case(tmp_path):
    """A self case with findings in every status."""
    h = Harness(tmp_path)
    h.sign_in()
    h.web.routes["https://api.github.com/search/commits"] = (200, {"total_count": 0, "items": []})
    h.web.routes["https://api.github.com/users/alice99/repos"] = (200, [])
    h.web.routes["https://api.github.com/users/alice99"] = (
        200,
        {
            "login": "alice99",
            "html_url": "https://github.com/alice99",
            "created_at": "2014-01-01T00:00:00Z",
        },
    )
    mbox = make_mbox(
        tmp_path / "me.mbox",
        [
            (
                f"{n} <hi@mail.{n}.example>",
                USER,
                f"Welcome to {n}",
                "Tue, 03 Mar 2020 10:00:00 +0000",
                "x",
            )
            for n in ("shopsite", "forumsite", "papersite", "gamesite")
        ],
    )
    photo = make_jpeg(tmp_path / "holiday-photo.jpg", artist="Alice Example")
    scan = h.scan(
        mode="self", usernames=["alice99"], mbox_paths=[str(mbox)], file_paths=[str(photo)]
    )
    by_value = {f["value"]: f["id"] for f in scan["findings"]}
    file_id = next(f["id"] for f in scan["findings"] if f["type"] == "file_metadata")
    job = h.client.post("/api/erase/metadata/preview", json={"finding_ids": [file_id]}).json()
    h.client.post(
        f"/api/erase/jobs/{job['id']}/run",
        json={
            "dry_run": False,
            "confirm_text": job["confirm_phrase"],
            "backup": "skip",
            "backup_acknowledged": True,
        },
    )
    tick_all(h, by_value["shopsite.example"])  # pending
    request_outcome(h, by_value["forumsite.example"], "refused")  # refused
    request_outcome(h, by_value["papersite.example"], "cannot_remove")
    return h, scan


def db_state(h, scan_id):
    with h.db.connect() as c:
        rows = c.execute(
            "SELECT id, status, risk_level, returned_at FROM finding WHERE"
            " scan_id = ? AND is_mock = 0 AND type != 'note'",
            (scan_id,),
        ).fetchall()
    return {r["id"]: r for r in rows}


# ---- the acceptance test -------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["erase", "trace"])
def test_both_versions_show_identical_counts_and_statuses(tmp_path, kind):
    h, scan = full_case(tmp_path)
    rid = h.client.post("/api/reports", json={"scan_id": scan["id"], "kind": kind}).json()["id"]
    db = db_state(h, scan["id"])
    assert {r["status"] for r in db.values()} == {
        "found",
        "pending",
        "erased",
        "refused",
        "cannot_remove",
    }
    words = {
        "found": "found",
        "pending": "pending",
        "erased": "erased",
        "refused": "refused",
        "cannot_remove": "cannot remove",
    }
    expected_statuses = {fid: words[r["status"]] for fid, r in db.items()}
    lv = {k: 0 for k in ("high", "medium", "low", None)}
    for r in db.values():
        lv[r["risk_level"]] += 1
    st = {k: sum(1 for r in db.values() if r["status"] == k) for k in words}
    expected_counts = {
        "total": (str(len(db)),),
        "levels": tuple(str(lv[k]) for k in ("high", "medium", "low", None)),
        "statuses": tuple(str(st[k]) for k in words) + ("0",),
    }

    results = {}
    for version in ("simple", "technical"):
        for fmt in ("html", "pdf"):
            text = text_of(download(h, rid, version, fmt), fmt)
            results[(version, fmt)] = (counts_in(text), statuses_in(text))

    for key, (counts, statuses) in results.items():
        assert counts == expected_counts, key
        assert statuses == expected_statuses, key
    assert len({json.dumps(v, sort_keys=True) for v in results.values()}) == 1


def test_report_is_a_frozen_snapshot(tmp_path):
    h, scan = full_case(tmp_path)
    rid = h.client.post("/api/reports", json={"scan_id": scan["id"], "kind": "erase"}).json()["id"]
    before = text_of(download(h, rid, "simple", "html"), "html")
    # Later changes do not alter an existing report.
    pending = next(fid for fid, r in db_state(h, scan["id"]).items() if r["status"] == "pending")
    h.client.post(f"/api/erase/accounts/{pending}/steps", json={"step": "delete", "done": False})
    assert text_of(download(h, rid, "simple", "html"), "html") == before
    fresh = h.client.post("/api/reports", json={"scan_id": scan["id"], "kind": "erase"}).json()
    assert fresh["counts"]["statuses"]["pending"] == 0


def test_numbers_come_from_the_database_not_the_ai(tmp_path):
    h, scan = full_case(tmp_path)
    # The assistant tries to put numbers into the explanation: it is dropped.
    bad = FakeLLM([LLMReply("You have 99 findings and 50 were erased.")])
    h2 = _with_llm(h, bad)
    r = h2.post(
        "/api/reports", json={"scan_id": scan["id"], "kind": "erase", "explain": True}
    ).json()
    assert r["explained"] is False and "numbers" in r["explanation_note"]
    html = text_of(h2.get(f"/api/reports/{r['id']}/simple.html?acknowledge=1").content, "html")
    assert "99 findings" not in html


def test_a_clean_explanation_is_labelled_and_identical_in_both_versions(tmp_path):
    h, scan = full_case(tmp_path)
    text = (
        "Several old accounts and one breach were found. The riskier items matter most "
        "because they link your details together. Finish the deletions you started."
    )
    h2 = _with_llm(h, FakeLLM([LLMReply(text)]))
    r = h2.post(
        "/api/reports", json={"scan_id": scan["id"], "kind": "erase", "explain": True}
    ).json()
    assert r["explained"] is True
    for version in ("simple", "technical"):
        page = text_of(
            h2.get(f"/api/reports/{r['id']}/{version}.html?acknowledge=1").content, "html"
        )
        assert text in " ".join(page.split())
        assert "not from the assistant" in page


def test_explanations_claiming_erasure_are_dropped(tmp_path):
    h, scan = full_case(tmp_path)
    h2 = _with_llm(h, FakeLLM([LLMReply("Good news: your accounts have been deleted.")]))
    r = h2.post(
        "/api/reports", json={"scan_id": scan["id"], "kind": "erase", "explain": True}
    ).json()
    assert r["explained"] is False and "erased" in r["explanation_note"]


def test_explanations_never_use_the_cloud(tmp_path):
    local = FakeLLM([LLMReply("Plain words only.")])
    cloud = FakeLLM([LLMReply("cloud")])
    h = Harness(tmp_path, dev_mode=True, llm=local, cloud_llm=cloud)
    h.sign_in()
    scan = h.scan(mode="self", usernames=["persona_test"])
    h.client.post(
        "/api/assistant/cloud", json={"enabled": True, "notice_version": cloud_optin.NOTICE_VERSION}
    )
    h.client.post("/api/reports", json={"scan_id": scan["id"], "kind": "trace", "explain": True})
    assert local.seen and cloud.seen == []


def _with_llm(h, llm):
    from fastapi.testclient import TestClient

    from backend.main import create_app

    app = create_app(
        h.settings,
        h.clock,
        h.mailer,
        h.crypto,
        http_factory=h.web.client,
        inline_scans=True,
        local_env=h.computer.env,
        llm=llm,
        cloud_llm=FakeLLM([]),
    )
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    client.cookies.update(h.client.cookies)
    return client


# ---- export warning, masking, escaping, deletion -------------------------------------------


def test_export_needs_the_warning_acknowledged(tmp_path):
    h, scan = full_case(tmp_path)
    rid = h.client.post("/api/reports", json={"scan_id": scan["id"], "kind": "trace"}).json()["id"]
    r = h.client.get(f"/api/reports/{rid}/simple.pdf")
    assert r.status_code == 428 and "personal data" in r.json()["detail"]
    ok = h.client.get(f"/api/reports/{rid}/simple.pdf?acknowledge=1")
    assert ok.headers["content-type"] == "application/pdf"
    assert "attachment" in ok.headers["content-disposition"]


def test_personal_identifiers_are_masked(tmp_path):
    h, scan = full_case(tmp_path)
    rid = h.client.post("/api/reports", json={"scan_id": scan["id"], "kind": "erase"}).json()["id"]
    for version in ("simple", "technical"):
        for fmt in ("html", "pdf"):
            text = text_of(download(h, rid, version, fmt), fmt)
            assert USER not in text and "alice99" not in text and "holiday-photo" not in text
            assert "shopsite.example" in text  # site names stay readable


def test_untrusted_text_is_escaped(tmp_path, monkeypatch):
    monkeypatch.setenv("VT_HIBP_API_KEY", "test-key")
    h = Harness(tmp_path)
    h.sign_in()
    h.web.routes["https://haveibeenpwned.com"] = (
        200,
        [
            {
                "Name": "Evil",
                "Title": "<script>alert(1)</script><b>Evil</b>",
                "Domain": "evil.example",
                "BreachDate": "2024-01-01",
                "DataClasses": ["Passwords"],
                "IsVerified": True,
            }
        ],
    )
    scan = h.scan(mode="self")
    rid = h.client.post("/api/reports", json={"scan_id": scan["id"], "kind": "trace"}).json()["id"]
    html = download(h, rid, "technical", "html").decode()
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "default-src 'none'" in html
    pdf = text_of(download(h, rid, "technical", "pdf"), "pdf")
    assert "<script>alert(1)</script>" in pdf  # shown as text, not interpreted


def test_reports_can_be_deleted(tmp_path):
    h, scan = full_case(tmp_path)
    rid = h.client.post("/api/reports", json={"scan_id": scan["id"], "kind": "trace"}).json()["id"]
    assert h.client.delete(f"/api/reports/{rid}").status_code == 200
    assert h.client.get(f"/api/reports/{rid}/simple.html?acknowledge=1").status_code == 404
    with h.db.connect() as c:
        assert c.execute("SELECT COUNT(*) FROM report").fetchone()[0] == 0
        events = [r["event"] for r in c.execute("SELECT event FROM audit_log")]
    assert "report_deleted" in events and "report_created" in events


def test_reports_are_encrypted_and_private(tmp_path):
    h, scan = full_case(tmp_path)
    rid = h.client.post("/api/reports", json={"scan_id": scan["id"], "kind": "erase"}).json()["id"]
    with h.db.connect() as c:
        assert "shopsite" not in "\n".join(c.iterdump())
    h.client.post("/api/auth/logout")
    h.client.cookies.clear()
    h.sign_in("mallory@example.com")
    assert h.client.get(f"/api/reports/{rid}/simple.html?acknowledge=1").status_code == 404
    assert h.client.delete(f"/api/reports/{rid}").status_code == 404


# ---- sharing a target's report -------------------------------------------------------------


def target_report(tmp_path):
    h = Harness(tmp_path)
    h.sign_in()
    cid = h.granted_consent(usernames=["bobby"])
    h.web.routes["https://api.github.com/users/bobby"] = (200, {"login": "bobby"})
    scan = h.scan(mode="target", consent_id=cid)
    rid = h.client.post("/api/reports", json={"scan_id": scan["id"], "kind": "trace"}).json()["id"]
    return h, rid


def test_target_report_goes_only_to_the_consented_email(tmp_path):
    h, rid = target_report(tmp_path)
    before = len(h.mailer.sent)
    assert (
        h.client.post(f"/api/reports/{rid}/share", json={"recipient": TARGET}).status_code == 400
    )  # not confirmed
    assert (
        h.client.post(
            f"/api/reports/{rid}/share", json={"recipient": "attacker@example.com", "confirm": True}
        ).status_code
        == 422
    )
    assert len(h.mailer.sent) == before
    r = h.client.post(f"/api/reports/{rid}/share", json={"recipient": TARGET, "confirm": True})
    assert r.status_code == 200 and r.json()["sent_to"] == TARGET
    mail = h.mailer.sent[-1]
    assert mail.to == TARGET
    assert sorted(a[0] for a in mail.attachments) == [
        "vanishtrace-trace-report-simple.pdf",
        "vanishtrace-trace-report-technical.pdf",
    ]
    assert all(a[1].startswith(b"%PDF") for a in mail.attachments)


def test_self_reports_are_not_sent(tmp_path):
    h, scan = full_case(tmp_path)
    rid = h.client.post("/api/reports", json={"scan_id": scan["id"], "kind": "trace"}).json()["id"]
    r = h.client.post(f"/api/reports/{rid}/share", json={"recipient": USER, "confirm": True})
    assert r.status_code == 409


def test_masking_helpers():
    assert snapshot.mask_email("alice@example.com") == "a***e@e*****e.com"
    assert snapshot.mask_text("ab") == "**"
    assert (
        snapshot.mask_finding_value(
            "username_account",
            "GitHub: https://github.com/alice99",
            {"site": "GitHub", "username": "alice99"},
        )
        == "GitHub: a*****9"
    )
