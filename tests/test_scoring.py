"""Phase 3: risk score from data sensitivity, breach history, account age and number of
links, with the reason for each score."""

from datetime import date

import pytest

from backend.scoring import graph as g
from backend.scoring import risk
from tests.conftest import Harness

TODAY = date(2027, 1, 1)
_next_id = iter(range(1, 10_000))


def f(type_, value="x", detail=None, date_=None, confirmation=None, mock=False, source="test"):
    return g.ScoredInput(
        next(_next_id), source, type_, value, detail or {}, 0.9, date_, confirmation, mock
    )


def breach(classes, when="2025-06-01", domain="shop.example", verified=True):
    return f(
        "breach",
        "Shop",
        {"domain": domain, "data_classes": classes, "verified_breach": verified},
        when,
    )


def score(*findings):
    graph = g.build(list(findings))
    return risk.score_all(list(findings), graph, TODAY), graph


def explained(s: risk.Score) -> int:
    """Recompute a score from its own factors: every point must be explained."""
    additive = sum(x.points for x in s.factors if x.factor not in {"weight", "note"})
    weight = 1.0
    for x in s.factors:
        if x.factor == "weight":
            weight *= x.points
    return round(min(100, additive) * weight)


# ---- data sensitivity ----------------------------------------------------------------------


def test_password_breach_is_more_sensitive_than_email_only():
    pw, email_only = breach(["Email addresses", "Passwords"]), breach(["Email addresses"])
    scores, _ = score(pw, email_only)
    assert scores[pw.id].score > scores[email_only.id].score
    assert "Passwords" in risk.sensitivity(pw).reason


def test_sensitivity_order_for_breach_data_kinds():
    values = [
        risk.sensitivity(breach(c)).points
        for c in (["Passwords"], ["Phone numbers"], ["Usernames"], ["Email addresses"])
    ]
    assert values == sorted(values, reverse=True) and values[0] == 40


def test_gps_in_a_file_is_high_sensitivity():
    gps = f("file_metadata", "a.jpg: gps", {"fields": {"gps": "present"}})
    author = f("file_metadata", "b.docx: author", {"fields": {"author": "A"}})
    assert risk.sensitivity(gps).points > risk.sensitivity(author).points


# ---- breach history ------------------------------------------------------------------------


def test_recent_breach_scores_higher_than_old_one():
    recent, old = breach(["Names"], "2025-06-01"), breach(["Names"], "2012-06-01")
    scores, _ = score(recent, old)
    assert scores[recent.id].score > scores[old.id].score


def test_unverified_breach_scores_lower():
    a, b = breach(["Names"], verified=True), breach(["Names"], verified=False)
    assert risk.breach_history(a, {}, TODAY).points > risk.breach_history(b, {}, TODAY).points


def test_account_on_breached_site_gets_breach_points():
    b = breach(["Passwords"], domain="mail.shop.example")
    acct = f("account", "shop.example", date_="2020-01-01")
    other = f("account", "quiet.example", date_="2020-01-01")
    scores, _ = score(b, acct, other)
    acct_breach = next(x for x in scores[acct.id].factors if x.factor == "breach")
    assert acct_breach.points == 20 and "Shop" in acct_breach.reason
    assert next(x for x in scores[other.id].factors if x.factor == "breach").points == 0


# ---- account age ---------------------------------------------------------------------------


def test_older_account_scores_higher():
    old, new = (
        f("account", "a.example", date_="2012-01-01"),
        f("account", "b.example", date_="2026-06-01"),
    )
    assert risk.account_age(old, TODAY).points == 15
    assert risk.account_age(new, TODAY).points == 0


def test_unknown_age_gives_zero_and_says_so():
    x = risk.account_age(f("username_account", "site"), TODAY)
    assert x.points == 0 and "unknown" in x.reason


def test_age_does_not_apply_to_breaches():
    assert risk.account_age(breach(["Names"]), TODAY).points == 0


# ---- links / identity graph ----------------------------------------------------------------


def test_findings_sharing_a_username_are_linked():
    a = f("username_account", "Forum", {"username": "alice99", "url": "https://forum.example/u/a"})
    b = f("username_account", "Photos", {"username": "alice99", "url": "https://photos.example/a"})
    c = f("username_account", "Other", {"username": "zed", "url": "https://other.example/zed"})
    scores, graph = score(a, b, c)
    assert set(graph.linked(a.id)) == {b.id}
    assert graph.linked(c.id) == {}
    assert next(x for x in scores[a.id].factors if x.factor == "links").points == 5


def test_more_links_means_more_points():
    shared = {"username": "same", "url": "https://x.example/same"}
    many = [
        f("username_account", f"S{i}", {**shared, "url": f"https://s{i}.example/same"})
        for i in range(6)
    ]
    scores, _ = score(*many)
    assert next(x for x in scores[many[0].id].factors if x.factor == "links").points == 20


def test_file_author_links_to_profile_display_name():
    doc = f("file_metadata", "cv.docx", {"fields": {"author": "Alice  Example"}})
    prof = f(
        "username_account",
        "GitHub",
        {"username": "ae", "display_name": "alice example", "url": "https://github.com/ae"},
    )
    _, graph = score(doc, prof)
    assert graph.linked(doc.id) == {prof.id: {"name:alice example"}}


def test_scanned_email_is_not_counted_as_a_link():
    # Two breaches on different sites share only the scanned email: not a link.
    a, b = breach(["Names"], domain="one.example"), breach(["Names"], domain="two.example")
    _, graph = score(a, b)
    assert graph.linked(a.id) == {}


def test_rejected_findings_leave_the_graph():
    a = f("username_account", "A", {"username": "u1", "url": "https://a.example/u1"})
    b = f(
        "username_account",
        "B",
        {"username": "u1", "url": "https://b.example/u1"},
        confirmation="rejected",
    )
    scores, graph = score(a, b)
    assert graph.linked(a.id) == {}
    assert scores[b.id].score is None and "not yours" in scores[b.id].factors[0].reason


# ---- weighting, levels, explanations -------------------------------------------------------


def test_unconfirmed_username_counts_half():
    detail = {"username": "u", "url": "https://a.example/u"}
    conf = f("username_account", "A", detail, "2015-01-01", confirmation="confirmed")
    unconf = f("username_account", "A", detail, "2015-01-01", confirmation="unconfirmed")
    s1, _ = score(conf)
    s2, _ = score(unconf)
    assert s2[unconf.id].score == round(s1[conf.id].score * 0.5)
    assert any("half" in x.reason for x in s2[unconf.id].factors)


@pytest.mark.parametrize(
    "value,level",
    [(0, "low"), (29, "low"), (30, "medium"), (59, "medium"), (60, "high"), (100, "high")],
)
def test_levels(value, level):
    assert risk.level_for(value) == level


def test_every_score_is_explained_by_its_factors_and_in_range():
    items = [
        breach(["Passwords", "Phone numbers"]),
        breach(["Email addresses"], "2010-01-01", verified=False, domain="old.example"),
        f("account", "shop.example", {"signal": "welcome"}, "2011-01-01"),
        f(
            "username_account",
            "Site",
            {"username": "u", "url": "https://shop.example/u"},
            "2014-01-01",
            confirmation="unconfirmed",
        ),
        f("commit_email", "u/repo", {"author_names": ["U"]}, "2016-01-01"),
        f("file_metadata", "p.jpg", {"fields": {"gps": "present", "artist": "U"}}),
    ]
    scores, _ = score(*items)
    for item in items:
        s = scores[item.id]
        assert 0 <= s.score <= 100
        assert s.score == explained(s)
        assert all(x.reason for x in s.factors)
        assert s.level == risk.level_for(s.score)


def test_scores_are_deterministic():
    items = [breach(["Passwords"]), f("account", "shop.example", date_="2015-01-01")]
    a, _ = score(*items)
    b, _ = score(*items)
    assert {k: v.to_json() for k, v in a.items()} == {k: v.to_json() for k, v in b.items()}


def test_summary_excludes_mock_and_rejected():
    real = breach(["Passwords"])
    mock = f(
        "breach",
        "Mock",
        {"domain": "m.example", "data_classes": ["Passwords"]},
        "2025-01-01",
        mock=True,
    )
    rej = f("username_account", "R", {"username": "r"}, confirmation="rejected")
    scores, _ = score(real, mock, rej)
    s = risk.summary([real, mock, rej], scores)
    assert s["counted"] == 1 and s["excluded_mock"] == 1 and s["excluded_rejected"] == 1
    assert s["top"] == [real.id]
    assert scores[mock.id].score is not None  # still scored, but labelled
    assert any("Mock" in x.reason for x in scores[mock.id].factors)


# ---- through the API -----------------------------------------------------------------------


def test_scan_results_carry_stored_scores_and_reasons(tmp_path):
    h = Harness(tmp_path, dev_mode=True)
    h.sign_in()
    scan = h.scan(mode="self", usernames=["persona_test"])
    for fnd in scan["findings"]:
        assert fnd["risk"] is not None and fnd["risk_level"] in {"high", "medium", "low"}
        assert fnd["risk_factors"] and all(x["reason"] for x in fnd["risk_factors"])
    assert scan["risk_summary"]["excluded_mock"] > 0
    assert scan["graph"]["identifiers"]
    risks = [x["risk"] for x in scan["findings"]]
    assert risks == sorted(risks, reverse=True)  # highest risk first


def test_rejecting_a_match_rescores_the_scan(tmp_path):
    h = Harness(tmp_path, dev_mode=True)
    h.sign_in()
    scan = h.scan(mode="self", usernames=["persona_test"])
    accounts = [x for x in scan["findings"] if x["type"] == "username_account"]
    target = accounts[0]
    r = h.client.post(f"/api/findings/{target['id']}/confirmation", json={"decision": "rejected"})
    assert r.status_code == 200
    assert r.json()["risk"] is None and r.json()["risk_level"] is None
    after = h.client.get(f"/api/scans/{scan['id']}").json()
    assert after["risk_summary"]["excluded_rejected"] == 1
    assert all(target["id"] not in i["findings"] for i in after["graph"]["identifiers"])


def test_confirming_a_match_doubles_its_weight(tmp_path):
    h = Harness(tmp_path, dev_mode=True)
    h.sign_in()
    scan = h.scan(mode="self", usernames=["persona_test"])
    target = next(x for x in scan["findings"] if x["type"] == "username_account")
    r = h.client.post(f"/api/findings/{target['id']}/confirmation", json={"decision": "confirmed"})
    assert r.json()["risk"] >= target["risk"]
    assert not any(x["factor"] == "weight" for x in r.json()["risk_factors"])


def test_risk_reasons_are_encrypted_at_rest(tmp_path):
    h = Harness(tmp_path, dev_mode=True)
    h.sign_in()
    h.scan(mode="self", usernames=["persona_test"])
    with h.db.connect() as c:
        dump = "\n".join(c.iterdump())
    assert "ExampleShop" not in dump and "breach exposed" not in dump


def test_shared_hosting_subdomains_stay_separate():
    from backend.recon.base import site_domain

    assert site_domain("alice.github.io") == "alice.github.io"
    assert site_domain("mail.spotify.com") == "spotify.com"
    assert site_domain("shop.example.co.uk") == "example.co.uk"
    a = f("username_account", "A", {"username": "a1", "url": "https://alice.github.io/"})
    b = f("username_account", "B", {"username": "b2", "url": "https://bob.github.io/"})
    _, graph = score(a, b)
    assert graph.linked(a.id) == {}


def test_breach_history_does_not_apply_to_files():
    x = risk.breach_history(f("file_metadata", "a.jpg", {"fields": {"gps": "p"}}), {}, TODAY)
    assert x.points == 0 and "does not apply" in x.reason
