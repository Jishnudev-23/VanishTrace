from tests.conftest import TARGET, USER


def test_code_expires_after_10_minutes(h):
    h.client.post("/api/auth/request-code", json={"email": USER})
    code = h.last_code(USER)
    h.clock.advance(minutes=10)
    r = h.client.post("/api/auth/verify", json={"email": USER, "code": code})
    assert r.status_code == 401


def test_code_works_only_once(h):
    h.client.post("/api/auth/request-code", json={"email": USER})
    code = h.last_code(USER)
    assert h.client.post("/api/auth/verify", json={"email": USER, "code": code}).status_code == 200
    assert h.client.post("/api/auth/verify", json={"email": USER, "code": code}).status_code == 401


def test_code_locks_after_5_wrong_tries(h):
    h.client.post("/api/auth/request-code", json={"email": USER})
    code = h.last_code(USER)
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        h.client.post("/api/auth/verify", json={"email": USER, "code": wrong})
    r = h.client.post("/api/auth/verify", json={"email": USER, "code": code})
    assert r.status_code == 401


def test_new_code_replaces_old_one(h):
    h.client.post("/api/auth/request-code", json={"email": USER})
    old = h.last_code(USER)
    h.client.post("/api/auth/request-code", json={"email": USER})
    new = h.last_code(USER)
    if old != new:
        assert (
            h.client.post("/api/auth/verify", json={"email": USER, "code": old}).status_code == 401
        )
    assert h.client.post("/api/auth/verify", json={"email": USER, "code": new}).status_code == 200


def test_code_requests_are_rate_limited(h):
    for _ in range(3):
        assert h.client.post("/api/auth/request-code", json={"email": USER}).status_code == 200
    assert h.client.post("/api/auth/request-code", json={"email": USER}).status_code == 429


def test_login_code_is_not_a_consent_code(h):
    """A code sent to the target for sign-in must not grant consent, and the reverse."""
    h.sign_in()
    cid = h.client.post("/api/consents", json={"target_email": TARGET}).json()["id"]
    consent_code = h.last_code(TARGET)
    # The consent code cannot sign the target in.
    r = h.client.post("/api/auth/verify", json={"email": TARGET, "code": consent_code})
    assert r.status_code == 401
    # And it still grants the consent.
    assert (
        h.client.post(f"/api/consents/{cid}/confirm", json={"code": consent_code}).status_code
        == 200
    )


def test_consent_email_lists_scope_in_plain_english(h):
    h.sign_in()
    h.client.post("/api/consents", json={"target_email": TARGET, "usernames": ["bobby"]})
    body = h.mailer.sent[-1].body
    assert TARGET in body and "bobby" in body
    assert "7 days" in body
    assert "will not" in body


def test_consent_expiry_is_7_days_and_recorded(h):
    h.sign_in()
    cid = h.granted_consent()
    consent = [c for c in h.client.get("/api/consents").json() if c["id"] == cid][0]
    assert consent["status"] == "active"
    assert consent["granted_at"] == "2027-01-01T12:00:00+00:00"
    assert consent["expires_at"] == "2027-01-08T12:00:00+00:00"
    assert "bobby" in consent["scope_text"]


def test_consent_for_own_email_refused(h):
    h.sign_in()
    r = h.client.post("/api/consents", json={"target_email": USER})
    assert r.status_code == 422


def test_bad_usernames_refused(h):
    h.sign_in()
    r = h.client.post("/api/consents", json={"target_email": TARGET, "usernames": ["a b/../c"]})
    assert r.status_code == 422


def test_consent_requires_sign_in(h):
    assert h.client.post("/api/consents", json={"target_email": TARGET}).status_code == 401


def test_codes_are_not_stored_in_plain_text(h):
    h.client.post("/api/auth/request-code", json={"email": USER})
    code = h.last_code(USER)
    with h.db.connect() as c:
        dump = "\n".join(c.iterdump())
    assert code not in dump
