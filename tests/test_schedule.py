"""Scheduled re-scans: same scope, same gate, runs while the app runs, one catch-up run."""

import json

import pytest

from tests.conftest import Harness
from tests.test_verification import github_case, remove_github_user, request_deletion, status_of


@pytest.fixture
def h(tmp_path):
    h = Harness(tmp_path)
    h.sign_in()
    return h


def schedule(h, scan_id, days=7):
    r = h.client.post("/api/schedules", json={"scan_id": scan_id, "interval_days": days})
    assert r.status_code == 201, r.text
    return r.json()


def scans_of(h, root_id):
    with h.db.connect() as c:
        return [r["id"] for r in c.execute("SELECT id FROM scan WHERE rescan_of = ?", (root_id,))]


def test_nothing_runs_before_it_is_due(h):
    scan, _ = github_case(h)
    schedule(h, scan["id"], days=7)
    h.clock.advance(days=6, hours=23)
    assert h.app.state.scheduler.tick() == []
    assert scans_of(h, scan["id"]) == []


def test_a_due_schedule_rescans_and_verifies(h):
    scan, fid = github_case(h)
    assert request_deletion(h, fid) == "pending"
    remove_github_user(h)
    s = schedule(h, scan["id"], days=7)
    h.clock.advance(days=7)
    [result] = h.app.state.scheduler.tick()
    assert result["outcome"] == "ran"
    assert scans_of(h, scan["id"]) == [result["scan_id"]]
    assert status_of(h, fid)["status"] == "erased"  # the normal re-scan rules applied
    h.sign_in()  # the browser session from a week ago has expired; the schedule did not need it
    [listed] = h.client.get("/api/schedules").json()["schedules"]
    assert listed["id"] == s["id"] and listed["last_scan_id"] == result["scan_id"]
    assert listed["last_result"]["verified_erased"] == 1
    assert listed["next_run_at"] > listed["last_run_at"]


def test_missed_runs_catch_up_once_not_in_a_burst(h):
    scan, _ = github_case(h)
    schedule(h, scan["id"], days=7)
    h.clock.advance(days=40)  # app was closed for more than five intervals
    assert [r["outcome"] for r in h.app.state.scheduler.tick()] == ["ran"]
    assert h.app.state.scheduler.tick() == []
    assert len(scans_of(h, scan["id"])) == 1
    h.clock.advance(days=7)
    assert [r["outcome"] for r in h.app.state.scheduler.tick()] == ["ran"]


def test_scheduling_a_rescan_schedules_the_original_scope(h):
    scan, _ = github_case(h)
    re = h.client.post(f"/api/scans/{scan['id']}/rescan").json()
    s = schedule(h, re["scan_id"])
    assert s["scan_id"] == scan["id"]
    # Setting it again updates the one schedule instead of adding a second.
    schedule(h, scan["id"], days=30)
    [only] = h.client.get("/api/schedules").json()["schedules"]
    assert only["interval_days"] == 30


def test_scheduled_rescan_never_widens_the_scope(h):
    scan, _ = github_case(h)
    schedule(h, scan["id"])
    h.clock.advance(days=7)
    [result] = h.app.state.scheduler.tick()
    with h.db.connect() as c:
        a, b = (
            c.execute("SELECT scope_json FROM scan WHERE id = ?", (i,)).fetchone()[0]
            for i in (scan["id"], result["scan_id"])
        )
    assert json.loads(a) == json.loads(b)


def test_target_schedule_pauses_when_consent_expires(h):
    cid = h.granted_consent(usernames=["bobby"])
    scan = h.scan(mode="target", consent_id=cid)
    h.sign_in()
    schedule(h, scan["id"], days=14)
    h.clock.advance(days=14)  # consent (7 days) has expired
    [result] = h.app.state.scheduler.tick()
    assert result == {
        "schedule_id": result["schedule_id"],
        "outcome": "paused",
        "reason": "consent_expired",
    }
    assert scans_of(h, scan["id"]) == []
    h.sign_in()
    [s] = h.client.get("/api/schedules").json()["schedules"]
    assert s["paused"] and "consent has expired" in s["pause_reason"]
    h.clock.advance(days=30)
    assert h.app.state.scheduler.tick() == []  # paused schedules do not keep trying
    with h.db.connect() as c:
        events = [r["event"] for r in c.execute("SELECT event FROM audit_log")]
    assert "scan_rejected" in events and "schedule_paused" in events


def test_target_schedule_pauses_when_consent_is_revoked(h):
    cid = h.granted_consent(usernames=["bobby"])
    scan = h.scan(mode="target", consent_id=cid)
    schedule(h, scan["id"], days=7)
    assert h.client.post(f"/api/consents/{cid}/revoke").status_code == 200
    h.clock.advance(days=7)
    [result] = h.app.state.scheduler.tick()
    assert result["outcome"] == "paused" and result["reason"] == "consent_revoked"


def test_an_already_running_rescan_is_retried_later(h):
    scan, _ = github_case(h)
    schedule(h, scan["id"])
    running = h.client.post(f"/api/scans/{scan['id']}/rescan").json()["scan_id"]
    with h.db.transaction() as c:
        c.execute("UPDATE scan SET status = 'running' WHERE id = ?", (running,))
    h.clock.advance(days=7)
    [result] = h.app.state.scheduler.tick()
    assert result["outcome"] == "retry"
    h.sign_in()
    [s] = h.client.get("/api/schedules").json()["schedules"]
    assert not s["paused"]
    h.clock.advance(minutes=30)
    assert h.app.state.scheduler.tick() == []
    h.clock.advance(minutes=31)
    assert [r["outcome"] for r in h.app.state.scheduler.tick()] == ["retry"]


def test_pause_resume_and_delete(h):
    scan, _ = github_case(h)
    s = schedule(h, scan["id"])
    assert h.client.post(f"/api/schedules/{s['id']}/pause", json={"paused": True}).json()["paused"]
    h.clock.advance(days=10)
    assert h.app.state.scheduler.tick() == []
    h.sign_in()
    resumed = h.client.post(f"/api/schedules/{s['id']}/pause", json={"paused": False}).json()
    assert not resumed["paused"] and resumed["next_run_at"] > h.clock.now().isoformat()[:19]
    assert h.app.state.scheduler.tick() == []  # resuming does not run it immediately
    assert h.client.delete(f"/api/schedules/{s['id']}").status_code == 200
    assert h.client.get("/api/schedules").json()["schedules"] == []


def test_only_fixed_intervals(h):
    scan, _ = github_case(h)
    for days in (0, 1, 3, 400):
        r = h.client.post("/api/schedules", json={"scan_id": scan["id"], "interval_days": days})
        assert r.status_code == 422


def test_other_users_cannot_see_or_use_schedules(h):
    scan, _ = github_case(h)
    s = schedule(h, scan["id"])
    h.client.post("/api/auth/logout")
    h.client.cookies.clear()
    h.sign_in("mallory@example.com")
    assert h.client.get("/api/schedules").json()["schedules"] == []
    assert (
        h.client.post(
            "/api/schedules", json={"scan_id": scan["id"], "interval_days": 7}
        ).status_code
        == 422
    )
    assert (
        h.client.post(f"/api/schedules/{s['id']}/pause", json={"paused": True}).status_code == 404
    )
    assert h.client.delete(f"/api/schedules/{s['id']}").status_code == 404


def test_needs_sign_in(tmp_path):
    h = Harness(tmp_path)
    assert h.client.get("/api/schedules").status_code == 401


def test_scheduler_stops_after_delete_my_data(h):
    scan, _ = github_case(h)
    schedule(h, scan["id"])
    h.app.state.wiped = True
    h.clock.advance(days=7)
    assert h.app.state.scheduler.tick() == []
