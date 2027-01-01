"""Phase 1 'done when': a scan is rejected without verification or with expired consent."""

from tests.conftest import TARGET, USER


def scan(h, **body):
    return h.client.post("/api/scans", json=body)


def test_scan_rejected_without_sign_in(h):
    r = scan(h, mode="self")
    assert r.status_code == 401
    assert r.json()["reason"] == "not_verified"


def test_scan_rejected_after_code_requested_but_not_verified(h):
    h.client.post("/api/auth/request-code", json={"email": USER})
    r = scan(h, mode="self")
    assert r.json()["reason"] == "not_verified"


def test_scan_rejected_with_wrong_code(h):
    h.client.post("/api/auth/request-code", json={"email": USER})
    wrong = "000000" if h.last_code(USER) != "000000" else "111111"
    assert h.client.post("/api/auth/verify", json={"email": USER, "code": wrong}).status_code == 401
    assert scan(h, mode="self").json()["reason"] == "not_verified"


def test_scan_rejected_with_forged_cookie(h):
    h.client.cookies.set("vt_session", "made-up-token")
    assert scan(h, mode="self").json()["reason"] == "not_verified"


def test_self_scan_allowed_after_verification(h):
    h.sign_in()
    r = scan(h, mode="self", usernames=["alice99"])
    assert r.status_code == 201, r.text
    assert r.json()["email"] == USER


def test_self_scan_refuses_someone_elses_email(h):
    h.sign_in()
    r = scan(h, mode="self", email=TARGET)
    assert r.status_code == 403
    assert r.json()["reason"] == "not_your_email"


def test_session_expiry_blocks_scan(h):
    h.sign_in()
    h.clock.advance(hours=13)
    assert scan(h, mode="self").json()["reason"] == "not_verified"


def test_target_scan_needs_consent(h):
    h.sign_in()
    assert scan(h, mode="target", email=TARGET).json()["reason"] == "consent_required"


def test_target_scan_rejected_while_consent_pending(h):
    h.sign_in()
    cid = h.client.post("/api/consents", json={"target_email": TARGET}).json()["id"]
    assert scan(h, mode="target", consent_id=cid).json()["reason"] == "consent_not_granted"


def test_target_scan_allowed_with_active_consent(h):
    h.sign_in()
    cid = h.granted_consent()
    r = scan(h, mode="target", consent_id=cid)
    assert r.status_code == 201, r.text
    assert r.json()["usernames"] == ["bobby", "bob_dev"]


def test_target_scan_rejected_with_expired_consent(h):
    h.sign_in()
    cid = h.granted_consent()
    h.clock.advance(days=6, hours=23)
    h.sign_in()  # session is 12 h; sign in again so only consent expiry is tested
    assert scan(h, mode="target", consent_id=cid).status_code == 201
    h.clock.advance(hours=1)
    r = scan(h, mode="target", consent_id=cid)
    assert r.status_code == 403
    assert r.json()["reason"] == "consent_expired"


def test_target_scan_rejected_after_revoke(h):
    h.sign_in()
    cid = h.granted_consent()
    h.client.post(f"/api/consents/{cid}/revoke")
    assert scan(h, mode="target", consent_id=cid).json()["reason"] == "consent_revoked"


def test_target_scan_limited_to_consented_usernames(h):
    h.sign_in()
    cid = h.granted_consent(usernames=["bobby"])
    r = scan(h, mode="target", consent_id=cid, usernames=["bobby", "someone_else"])
    assert r.json()["reason"] == "out_of_scope_username"


def test_target_scan_limited_to_consented_email(h):
    h.sign_in()
    cid = h.granted_consent()
    r = scan(h, mode="target", consent_id=cid, email="carol@example.com")
    assert r.json()["reason"] == "out_of_scope_email"


def test_cannot_use_another_users_consent(h):
    h.sign_in()
    cid = h.granted_consent()
    h.client.post("/api/auth/logout")
    h.client.cookies.clear()
    h.sign_in("mallory@example.com")
    assert scan(h, mode="target", consent_id=cid).json()["reason"] == "consent_not_found"


def test_rejections_are_audited(h):
    scan(h, mode="self")
    with h.db.connect() as c:
        events = [r["event"] for r in c.execute("SELECT event FROM audit_log")]
    assert "scan_rejected" in events
