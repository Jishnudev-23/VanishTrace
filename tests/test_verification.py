"""Phase 6: re-scan verification, forensic marker tools and the before/after report.
All files are generated under tmp_path; the network is the recording FakeWeb."""

import io
import json
from pathlib import Path

import pytest

from tests.conftest import USER, Harness
from tests.test_recon_sources import make_jpeg, make_mbox
from tools.forensic import plant_markers, search_markers

GH_USER = "https://api.github.com/users/alice99"


def github_user(h):
    # Real GitHub answers a commit search with an empty list, not 404.
    h.web.routes["https://api.github.com/search/commits"] = (200, {"total_count": 0, "items": []})
    h.web.routes[GH_USER + "/repos"] = (200, [])
    h.web.routes[GH_USER] = (
        200,
        {
            "login": "alice99",
            "html_url": "https://github.com/alice99",
            "created_at": "2015-01-01T00:00:00Z",
        },
    )


def remove_github_user(h):
    h.web.routes.pop(GH_USER + "/repos", None)
    h.web.routes.pop(GH_USER, None)


def request_deletion(h, fid):
    for step in ("recover", "remove_content", "delete", "confirm"):
        r = h.client.post(f"/api/erase/accounts/{fid}/steps", json={"step": step, "done": True})
        assert r.status_code == 200, r.text
    return r.json()["status"]


def rescan(h, scan_id):
    r = h.client.post(f"/api/scans/{scan_id}/rescan")
    assert r.status_code == 201, r.text
    return h.client.get(f"/api/scans/{r.json()['scan_id']}").json()


def status_of(h, fid):
    with h.db.connect() as c:
        return c.execute("SELECT status, returned_at FROM finding WHERE id = ?", (fid,)).fetchone()


@pytest.fixture
def h(tmp_path):
    h = Harness(tmp_path)
    h.sign_in()
    return h


# ---- re-scan rules -------------------------------------------------------------------------


def github_case(h):
    github_user(h)
    scan = h.scan(mode="self", usernames=["alice99"])
    fid = next(f["id"] for f in scan["findings"] if f["type"] == "username_account")
    h.client.post(f"/api/findings/{fid}/confirmation", json={"decision": "confirmed"})
    return scan, fid


def test_pending_account_absent_in_rescan_becomes_erased_with_evidence(h):
    scan, fid = github_case(h)
    assert request_deletion(h, fid) == "pending"
    remove_github_user(h)
    re = rescan(h, scan["id"])
    assert re["rescan_of"] == scan["id"]
    assert re["verification"]["summary"]["verified_erased"] == 1
    assert status_of(h, fid)["status"] == "erased"
    with h.db.connect() as c:
        act = c.execute(
            "SELECT * FROM action WHERE finding_id = ? AND status = 'verified_by_rescan'", (fid,)
        ).fetchone()
    assert act["verified_at"] and json.loads(act["evidence"])["source"] == "github"


def test_pending_account_still_present_stays_pending(h):
    scan, fid = github_case(h)
    request_deletion(h, fid)
    re = rescan(h, scan["id"])
    assert re["verification"]["summary"]["still_found"] == 1
    assert status_of(h, fid)["status"] == "pending"


def test_absence_is_not_trusted_when_the_source_failed(h):
    scan, fid = github_case(h)
    request_deletion(h, fid)
    remove_github_user(h)
    h.web.routes["https://api.github.com"] = (403, {})  # rate limited: source errors
    re = rescan(h, scan["id"])
    assert re["verification"]["summary"]["verified_erased"] == 0
    assert status_of(h, fid)["status"] == "pending"


def test_erased_account_found_again_is_flagged_returned(h):
    scan, fid = github_case(h)
    request_deletion(h, fid)
    remove_github_user(h)
    rescan(h, scan["id"])
    assert status_of(h, fid)["status"] == "erased"
    github_user(h)  # the profile is back
    re = rescan(h, scan["id"])
    assert re["verification"]["summary"]["returned"] == 1
    row = status_of(h, fid)
    assert row["status"] == "found" and row["returned_at"]


def test_found_item_that_disappears_is_reported_not_erased(h):
    scan, fid = github_case(h)  # confirmed, but no deletion requested
    remove_github_user(h)
    re = rescan(h, scan["id"])
    assert re["verification"]["summary"]["gone_without_request"] == 1
    assert status_of(h, fid)["status"] == "found"


def test_mock_findings_are_never_verified(tmp_path):
    h = Harness(tmp_path, dev_mode=True)
    h.sign_in()
    scan = h.scan(mode="self", usernames=["persona_test"])
    fid = next(f["id"] for f in scan["findings"] if f["type"] == "username_account")
    h.client.post(f"/api/findings/{fid}/confirmation", json={"decision": "confirmed"})
    request_deletion(h, fid)
    re = rescan(h, scan["id"])
    assert re["verification"]["summary"]["verified_erased"] == 0
    assert status_of(h, fid)["status"] == "pending"


def test_inbox_account_cannot_be_verified_by_rescan(h, tmp_path):
    mbox = make_mbox(
        tmp_path / "me.mbox",
        [
            (
                "Shop <hi@mail.shopsite.example>",
                USER,
                "Welcome to Shop",
                "Tue, 03 Mar 2020 10:00:00 +0000",
                "x",
            )
        ],
    )
    scan = h.scan(mode="self", mbox_paths=[str(mbox)])
    fid = next(f["id"] for f in scan["findings"] if f["type"] == "account")
    request_deletion(h, fid)
    re = rescan(h, scan["id"])
    assert re["verification"]["summary"]["not_checkable"] == 1
    assert status_of(h, fid)["status"] == "pending"


def test_stripped_file_with_metadata_again_is_flagged_returned(h, tmp_path):
    photo = make_jpeg(tmp_path / "photo.jpg")
    original = photo.read_bytes()
    scan = h.scan(mode="self", file_paths=[str(photo)])
    fid = next(f["id"] for f in scan["findings"] if f["type"] == "file_metadata")
    job = h.client.post("/api/erase/metadata/preview", json={"finding_ids": [fid]}).json()
    h.client.post(
        f"/api/erase/jobs/{job['id']}/run",
        json={
            "dry_run": False,
            "confirm_text": job["confirm_phrase"],
            "backup": "skip",
            "backup_acknowledged": True,
        },
    )
    assert status_of(h, fid)["status"] == "erased"
    clean = rescan(h, scan["id"])
    assert clean["verification"]["summary"]["returned"] == 0
    photo.write_bytes(original)  # e.g. restored from a synced copy
    re = rescan(h, scan["id"])
    assert re["verification"]["summary"]["returned"] == 1
    assert status_of(h, fid)["status"] == "found"


def test_target_rescan_needs_a_valid_consent(h):
    cid = h.granted_consent(usernames=["bobby"])
    scan = h.scan(mode="target", consent_id=cid)
    h.clock.advance(days=8)
    h.sign_in()
    r = h.client.post(f"/api/scans/{scan['id']}/rescan")
    assert r.status_code == 403 and r.json()["reason"] == "consent_expired"


def test_rescan_of_a_rescan_compares_with_the_original(h):
    scan, _ = github_case(h)
    first = rescan(h, scan["id"])
    second = rescan(h, first["id"])
    assert second["rescan_of"] == scan["id"]


def test_other_users_cannot_rescan(h):
    scan, _ = github_case(h)
    h.client.post("/api/auth/logout")
    h.client.cookies.clear()
    h.sign_in("mallory@example.com")
    assert h.client.post(f"/api/scans/{scan['id']}/rescan").status_code == 404


# ---- report --------------------------------------------------------------------------------


def test_report_counts_match_the_database(h, tmp_path):
    github_user(h)
    h.web.routes["https://haveibeenpwned.com"] = (200, [])
    mbox = make_mbox(
        tmp_path / "me.mbox",
        [
            (
                "Shop <hi@mail.shopsite.example>",
                USER,
                "Welcome to Shop",
                "Tue, 03 Mar 2020 10:00:00 +0000",
                "x",
            )
        ],
    )
    scan = h.scan(mode="self", usernames=["alice99"], mbox_paths=[str(mbox)])
    gh = next(f["id"] for f in scan["findings"] if f["type"] == "username_account")
    acct = next(f["id"] for f in scan["findings"] if f["type"] == "account")
    h.client.post(f"/api/findings/{gh}/confirmation", json={"decision": "confirmed"})
    request_deletion(h, gh)
    request_deletion(h, acct)
    remove_github_user(h)
    rescan(h, scan["id"])

    rep = h.client.get(f"/api/verify/report/{scan['id']}").json()
    with h.db.connect() as c:
        rows = c.execute(
            "SELECT status FROM finding WHERE scan_id = ? AND is_mock = 0", (scan["id"],)
        ).fetchall()
    db_counts = {}
    for r in rows:
        db_counts[r["status"]] = db_counts.get(r["status"], 0) + 1
    assert rep["before"]["total"] == len(rows)
    assert sum(
        rep["after"][s] for s in ("found", "pending", "erased", "refused", "cannot_remove")
    ) == len(rows)
    for status, n in db_counts.items():
        assert rep["after"][status] == n
    assert [e["id"] for e in rep["erased"]] == [gh]
    assert rep["erased"][0]["method"] == "verified_by_rescan"
    assert [p["id"] for p in rep["pending"]] == [acct]
    assert "sign in" in rep["pending"][0]["reason"]
    assert rep["case"]["rescans"] and rep["limits"]
    assert rep["case"]["mock_findings_left_out"] > 0  # HIBP mock without a key


def test_report_lists_breaches_as_permanent(h, monkeypatch):
    from tests.test_recon_sources import BREACH

    monkeypatch.setenv("VT_HIBP_API_KEY", "test-key")
    h.web.routes["https://haveibeenpwned.com"] = (200, [BREACH])
    scan = h.scan(mode="self")
    bid = next(f["id"] for f in scan["findings"] if f["type"] == "breach")
    rescan(h, scan["id"])
    assert status_of(h, bid)["status"] == "found"  # never erased
    rep = h.client.get(f"/api/verify/report/{scan['id']}").json()
    assert [c["id"] for c in rep["cannot_remove"]] == [bid]
    assert "permanent" in rep["cannot_remove"][0]["reason"]


def test_report_leaves_out_mock_findings(h):
    scan = h.scan(mode="self")  # HIBP without a key: mock
    rep = h.client.get(f"/api/verify/report/{scan['id']}").json()
    assert rep["before"]["total"] == 0 and rep["case"]["mock_findings_left_out"] >= 2


def test_report_never_claims_zero_trace(h):
    scan = h.scan(mode="self")
    text = json.dumps(h.client.get(f"/api/verify/report/{scan['id']}").json()).lower()
    for phrase in ("zero trace", "completely erased", "fully erased", "100%"):
        assert phrase not in text


def test_report_needs_the_original_scan_and_ownership(h):
    scan, _ = github_case(h)
    re = rescan(h, scan["id"])
    assert h.client.get(f"/api/verify/report/{re['id']}").status_code == 404
    h.client.post("/api/auth/logout")
    h.client.cookies.clear()
    h.sign_in("mallory@example.com")
    assert h.client.get(f"/api/verify/report/{scan['id']}").status_code == 404


# ---- forensic tools ------------------------------------------------------------------------


def planted(tmp_path):
    target = tmp_path / "vm-test"
    manifest = tmp_path / "manifest.json"
    plant_markers.plant(target, manifest)
    return target, manifest, json.loads(manifest.read_text())


def test_plant_refuses_manifest_inside_target(tmp_path):
    with pytest.raises(SystemExit):
        plant_markers.plant(tmp_path / "t", tmp_path / "t" / "manifest.json")


def test_folder_search_finds_all_markers_then_none_after_deletion(tmp_path):
    import shutil

    target, manifest, m = planted(tmp_path)
    assert len(m["markers"]) == 6
    before = search_markers.run(manifest, target, None)
    assert before["found"] == before["total"] == 6
    shutil.rmtree(target)
    target.mkdir()
    after = search_markers.run(manifest, target, None)
    assert after["found"] == 0


def test_metadata_strip_removes_photo_and_document_markers(tmp_path):
    from backend.erase import metadata_strip

    target, manifest, m = planted(tmp_path)
    for f in (target / "photos/holiday.jpg", target / "documents/cv.docx"):
        metadata_strip.strip_in_place(f)
    res = search_markers.run(manifest, target, None)
    by_label = {x["label"]: x["found"] for x in res["markers"]}
    assert by_label["photo EXIF artist"] is False
    assert by_label["Word document author"] is False
    assert by_label["text file"] is True


def test_image_search_finds_deleted_remnants_with_offsets(tmp_path):
    _, manifest, m = planted(tmp_path)
    ids = [x["id"] for x in m["markers"]]
    # A fake "disk image": random-looking bytes with two markers left in free space,
    # one as UTF-16LE, and one placed across the chunk boundary.
    size = search_markers.CHUNK * 2
    img = bytearray(b"\x00" * size)
    img[1000 : 1000 + len(ids[0])] = ids[0].encode()
    u16 = ids[1].encode("utf-16-le")
    img[5000 : 5000 + len(u16)] = u16
    cut = search_markers.CHUNK - 10
    img[cut : cut + len(ids[2])] = ids[2].encode()
    image = tmp_path / "disk.raw"
    image.write_bytes(bytes(img))
    res = search_markers.run(manifest, None, image)
    found = {x["id"]: x for x in res["markers"]}
    assert res["found"] == 3
    assert found[ids[0]]["hits"][0] == {"offset": 1000, "encoding": "utf8"}
    assert found[ids[1]]["hits"][0]["encoding"] == "utf16le"
    assert found[ids[2]]["hits"][0]["offset"] == cut
    assert len(res["target_sha256"]) == 64


def test_no_duplicate_hits_from_chunk_overlap():
    marker = "VTMARK-0123456789ABCDEF"
    data = b"x" * (search_markers.CHUNK - 30) + marker.encode() + b"y" * 100
    hits, _, _ = search_markers.search_stream(io.BytesIO(data), [marker])
    assert len(hits[marker]) == 1


def test_forensic_results_import_into_the_report(h, tmp_path):
    target, manifest, _ = planted(tmp_path)
    result = search_markers.run(manifest, target, None)
    r = h.client.post(
        "/api/verify/forensic",
        content=json.dumps(result),
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["found"] == 6
    scan = h.scan(mode="self")
    rep = h.client.get(f"/api/verify/report/{scan['id']}").json()
    assert rep["forensic"][0]["found"] == 6 and rep["forensic"][0]["method"] == "live folder"


@pytest.mark.parametrize(
    "bad",
    [
        {"tool": "other"},
        {"tool": "vanishtrace-search-markers", "markers": []},
        {"tool": "vanishtrace-search-markers", "markers": [{"id": "nope"}]},
        {
            "tool": "vanishtrace-search-markers",
            "markers": [{"id": "VTMARK-1"}],
            "target_sha256": "short",
        },
    ],
)
def test_forensic_import_rejects_invalid_files(h, bad):
    r = h.client.post(
        "/api/verify/forensic",
        content=json.dumps(bad),
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 422


def test_forensic_import_needs_sign_in(tmp_path):
    h = Harness(tmp_path)
    ok = {"tool": "vanishtrace-search-markers", "markers": [{"id": "VTMARK-1", "found": True}]}
    r = h.client.post(
        "/api/verify/forensic", content=json.dumps(ok), headers={"Content-Type": "application/json"}
    )
    assert r.status_code == 401


def test_search_cli_writes_results(tmp_path):
    target, manifest, _ = planted(tmp_path)
    out = tmp_path / "results.json"
    assert (
        search_markers.main(
            ["--manifest", str(manifest), "--folder", str(target), "--out", str(out)]
        )
        == 0
    )
    assert json.loads(out.read_text())["found"] == 6
    assert Path(out).exists()
