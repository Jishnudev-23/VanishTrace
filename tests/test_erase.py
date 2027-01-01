"""Phase 4: Vanish Erase. Every test works on a generated test computer under tmp_path
(see FakeComputer in conftest). No test touches real browser profiles or temp files."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from backend.erase import local_fs, metadata_strip
from tests.conftest import Harness
from tests.test_recon_sources import make_docx, make_jpeg, make_pdf

OLD = 1_800_000_000.0 - 3 * 86400  # FakeComputer's clock minus 3 days
NEW = 1_800_000_000.0 - 3600


def write(path: Path, data: bytes = b"x" * 100) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def make_chrome(h, browser="chrome", profile="Default") -> Path:
    sub = {"chrome": "Google/Chrome/User Data", "edge": "Microsoft/Edge/User Data"}[browser]
    p = h.computer.env.local_appdata / sub / profile
    for name in (
        "Preferences",
        "Bookmarks",
        "Login Data",
        "History",
        "History-journal",
        "Visited Links",
        "Network/Cookies",
        "Network/Cookies-journal",
        "Cache/Cache_Data/f_000001",
        "Cache/Cache_Data/index",
        "Code Cache/js/abc",
        "GPUCache/data_0",
    ):
        write(p / name)
    return p


def make_firefox(h, name="abc123.default-release") -> tuple[Path, Path]:
    prof = h.computer.env.appdata / "Mozilla/Firefox/Profiles" / name
    cache = h.computer.env.local_appdata / "Mozilla/Firefox/Profiles" / name
    for f in (
        "prefs.js",
        "places.sqlite",
        "key4.db",
        "logins.json",
        "cookies.sqlite",
        "cookies.sqlite-wal",
        "formhistory.sqlite",
    ):
        write(prof / f)
    write(cache / "cache2/entries/ABCDEF")
    write(cache / "cache2/index")
    return prof, cache


def preview_local(h, selections, temp=False):
    r = h.client.post("/api/erase/local/preview", json={"selections": selections, "temp": temp})
    assert r.status_code == 201, r.text
    return r.json()


def run(h, job, **body):
    return h.client.post(f"/api/erase/jobs/{job['id']}/run", json=body)


def real(h, job, backup="skip"):
    r = run(
        h,
        job,
        dry_run=False,
        confirm_text=job["confirm_phrase"],
        backup=backup,
        backup_acknowledged=True,
    )
    assert r.status_code == 200, r.text
    return r.json()


ALL = ["history", "cookies", "cache"]


@pytest.fixture
def signed(tmp_path):
    h = Harness(tmp_path)
    h.sign_in()
    return h


# ---- dry run by default --------------------------------------------------------------------


def test_run_is_a_dry_run_by_default(signed):
    p = make_chrome(signed)
    job = preview_local(signed, [{"profile": "Chrome / Default", "categories": ALL}])
    assert job["summary"]["files"] == 9
    r = run(signed, job)  # no dry_run field at all
    assert r.status_code == 200
    out = r.json()
    assert out["status"] == "previewed" and out["runs"][-1]["dry_run"] is True
    assert out["runs"][-1]["would_delete_files"] == 9
    assert (p / "History").exists() and (p / "Network/Cookies").exists()


def test_real_run_needs_phrase_and_backup_choice(signed):
    p = make_chrome(signed)
    job = preview_local(signed, [{"profile": "Chrome / Default", "categories": ALL}])
    assert job["confirm_phrase"] == "ERASE 9 FILES"
    bad = [
        {
            "dry_run": False,
            "confirm_text": "erase 9 files",
            "backup": "skip",
            "backup_acknowledged": True,
        },
        {"dry_run": False, "confirm_text": "ERASE 9 FILES"},
        {"dry_run": False, "confirm_text": "ERASE 9 FILES", "backup": "skip"},
    ]
    for body in bad:
        assert run(signed, job, **body).status_code == 400
    assert (p / "History").exists()


# ---- browsers ------------------------------------------------------------------------------


def test_chromium_deletes_only_history_cookies_and_cache(signed):
    p = make_chrome(signed)
    job = preview_local(signed, [{"profile": "Chrome / Default", "categories": ALL}])
    out = real(signed, job)
    assert out["status"] == "done"
    res = out["result"]
    assert res["changed"] == 9 and res["remaining"] == 0 and res["ok"] and res["verified"]
    for gone in (
        "History",
        "History-journal",
        "Visited Links",
        "Network/Cookies",
        "Cache/Cache_Data/f_000001",
        "Code Cache/js/abc",
        "GPUCache/data_0",
    ):
        assert not (p / gone).exists(), gone
    for kept in ("Preferences", "Bookmarks", "Login Data"):
        assert (p / kept).exists(), kept
    assert (p / "Cache").is_dir()  # folder emptied, not removed
    assert "recovered" in res["note"]  # never claims zero trace


def test_category_choice_is_respected(signed):
    p = make_chrome(signed, browser="edge", profile="Profile 1")
    job = preview_local(signed, [{"profile": "Edge / Profile 1", "categories": ["cookies"]}])
    real(signed, job)
    assert not (p / "Network/Cookies").exists()
    assert (p / "History").exists() and (p / "Cache/Cache_Data/index").exists()


def test_firefox_keeps_places_database_and_gives_history_steps(signed):
    prof, cache = make_firefox(signed)
    label = "Firefox / abc123.default-release"
    job = preview_local(signed, [{"profile": label, "categories": ALL}])
    assert job["summary"]["firefox_history_steps"]
    real(signed, job)
    assert not (prof / "cookies.sqlite").exists() and not (prof / "formhistory.sqlite").exists()
    assert not (cache / "cache2/entries/ABCDEF").exists()
    for kept in ("places.sqlite", "key4.db", "logins.json", "prefs.js"):
        assert (prof / kept).exists(), kept


def test_running_browser_blocks_real_run_but_not_dry_run(signed):
    p = make_chrome(signed)
    signed.computer.running = {"chrome.exe"}
    job = preview_local(signed, [{"profile": "Chrome / Default", "categories": ALL}])
    assert any("Close Chrome" in w for w in job["summary"]["warnings"])
    assert run(signed, job).status_code == 200  # dry run fine
    r = run(
        signed,
        job,
        dry_run=False,
        confirm_text=job["confirm_phrase"],
        backup="skip",
        backup_acknowledged=True,
    )
    assert r.status_code == 409 and "Close Chrome" in r.json()["detail"]
    assert (p / "History").exists()


def test_unknown_profile_is_refused(signed):
    r = signed.client.post(
        "/api/erase/local/preview",
        json={"selections": [{"profile": "Chrome / Nope", "categories": ALL}]},
    )
    assert r.status_code == 404


# ---- temp files ----------------------------------------------------------------------------


def test_temp_deletes_only_old_entries_and_never_vanishtrace_data(signed):
    t = signed.computer.env.temp
    old_file = write(t / "old.tmp")
    old_dir = t / "oldsetup"
    write(old_dir / "a.bin")
    write(old_dir / "sub/b.bin")
    new_file = write(t / "fresh.tmp")
    guarded = t / "vt-guarded"
    write(guarded / "vanishtrace.db")
    signed.computer.env.protected.append(guarded)
    for path in (
        old_file,
        old_dir,
        old_dir / "a.bin",
        old_dir / "sub",
        old_dir / "sub/b.bin",
        guarded,
        guarded / "vanishtrace.db",
    ):
        os.utime(path, (OLD, OLD))
    os.utime(new_file, (NEW, NEW))

    job = preview_local(signed, [], temp=True)
    assert job["summary"]["files"] == 3
    out = real(signed, job)
    assert out["result"]["ok"]
    assert not old_file.exists() and not old_dir.exists()
    assert new_file.exists() and (guarded / "vanishtrace.db").exists()


# ---- path safety ---------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are Windows-only")
def test_junction_inside_cache_is_never_followed(signed):
    p = make_chrome(signed)
    outside = signed.computer.root / "precious"
    keep = write(outside / "family-photo.jpg")
    junction = p / "Cache" / "sneaky"
    made = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction), str(outside)], capture_output=True, check=False
    )
    if made.returncode != 0:
        pytest.skip("could not create a junction")
    job = preview_local(signed, [{"profile": "Chrome / Default", "categories": ["cache"]}])
    out = real(signed, job)
    assert keep.exists(), "a file outside the cache was deleted through a junction"
    assert out["result"]["skipped_links"] >= 1
    assert not (p / "Cache/Cache_Data/f_000001").exists()


def test_symlink_inside_cache_is_never_followed(signed):
    p = make_chrome(signed)
    outside = signed.computer.root / "precious"
    keep = write(outside / "notes.txt")
    try:
        (p / "Cache" / "link").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("creating symlinks needs Developer Mode or admin on Windows")
    job = preview_local(signed, [{"profile": "Chrome / Default", "categories": ["cache"]}])
    real(signed, job)
    assert keep.exists()


def test_check_target_refuses_paths_outside_root(tmp_path):
    root = tmp_path / "profile"
    root.mkdir()
    write(tmp_path / "other/secret.txt")
    with pytest.raises(local_fs.UnsafeTarget):
        local_fs.check_target(tmp_path / "other/secret.txt", root)
    with pytest.raises(local_fs.UnsafeTarget):
        local_fs.check_target(root / ".." / "other" / "secret.txt", root)
    with pytest.raises(local_fs.UnsafeTarget):
        local_fs.check_target(root, root)  # never the root itself


@pytest.mark.skipif(sys.platform != "win32", reason="Windows system folder")
def test_system_folder_is_never_a_root():
    with pytest.raises(local_fs.UnsafeTarget, match="system"):
        local_fs.check_root(Path(os.environ.get("SystemRoot", r"C:\Windows")))


def test_files_changed_after_preview_are_refused(signed, tmp_path):
    p = make_chrome(signed)
    job = preview_local(signed, [{"profile": "Chrome / Default", "categories": ["history"]}])
    # Replace the History file with a link to something outside, after the preview.
    target = write(tmp_path / "outside.txt")
    (p / "History").unlink()
    try:
        (p / "History").symlink_to(target)
    except OSError:
        pytest.skip("creating symlinks needs Developer Mode or admin on Windows")
    r = run(
        signed,
        job,
        dry_run=False,
        confirm_text=job["confirm_phrase"],
        backup="skip",
        backup_acknowledged=True,
    )
    assert r.status_code == 409
    assert target.exists()


# ---- job lifecycle -------------------------------------------------------------------------


def test_preview_expires_after_15_minutes(signed):
    p = make_chrome(signed)
    job = preview_local(signed, [{"profile": "Chrome / Default", "categories": ALL}])
    signed.clock.advance(minutes=16)
    r = run(
        signed,
        job,
        dry_run=False,
        confirm_text=job["confirm_phrase"],
        backup="skip",
        backup_acknowledged=True,
    )
    assert r.status_code == 409 and "15 minutes" in r.json()["detail"]
    assert (p / "History").exists()


def test_a_job_runs_for_real_only_once(signed):
    make_chrome(signed)
    job = preview_local(signed, [{"profile": "Chrome / Default", "categories": ALL}])
    real(signed, job)
    r = run(
        signed,
        job,
        dry_run=False,
        confirm_text=job["confirm_phrase"],
        backup="skip",
        backup_acknowledged=True,
    )
    assert r.status_code == 409


def test_file_in_use_is_reported_not_counted(signed, monkeypatch):
    p = make_chrome(signed)
    locked = str(p / "History")
    real_remove = os.remove

    def remove(path):
        if str(path) == locked:
            raise PermissionError("in use")
        real_remove(path)

    monkeypatch.setattr(local_fs.os, "remove", remove)
    monkeypatch.setattr(local_fs.os, "chmod", lambda *a: None)
    job = preview_local(signed, [{"profile": "Chrome / Default", "categories": ALL}])
    out = real(signed, job)
    res = out["result"]
    assert out["status"] == "partial" and not res["ok"]
    assert res["failed"] == 1 and res["remaining"] == 1 and res["changed"] == 8
    assert (p / "History").exists()


def test_backup_copy_is_made_before_deleting(signed):
    p = make_chrome(signed)
    job = preview_local(signed, [{"profile": "Chrome / Default", "categories": ["history"]}])
    out = real(signed, job, backup="copy")
    folder = Path(out["details"]["backup_folder"])
    assert folder.is_dir() and any(f.name.endswith("_History") for f in folder.iterdir())
    assert not (p / "History").exists()
    assert str(signed.settings.data_dir) in str(folder)


def test_other_users_cannot_see_or_run_a_job(signed):
    make_chrome(signed)
    job = preview_local(signed, [{"profile": "Chrome / Default", "categories": ALL}])
    signed.client.post("/api/auth/logout")
    signed.client.cookies.clear()
    signed.sign_in("mallory@example.com")
    assert signed.client.get(f"/api/erase/jobs/{job['id']}").status_code == 404
    assert run(signed, job).status_code == 404


def test_erase_needs_sign_in(tmp_path):
    h = Harness(tmp_path)
    assert h.client.post("/api/erase/local/preview", json={"selections": []}).status_code == 401


def test_audit_log_has_counts_but_no_paths(signed):
    make_chrome(signed)
    job = preview_local(signed, [{"profile": "Chrome / Default", "categories": ALL}])
    real(signed, job)
    with signed.db.connect() as c:
        rows = [dict(r) for r in c.execute("SELECT event, detail FROM audit_log")]
    events = [r["event"] for r in rows]
    assert "erase_previewed" in events and "erase_run" in events
    text = json.dumps(rows)
    assert "History" not in text and "User Data" not in text


# ---- metadata stripping --------------------------------------------------------------------


def scan_files(h, files):
    return h.scan(mode="self", file_paths=[str(f) for f in files])


def pixels(path):
    from PIL import Image

    with Image.open(path) as img:
        return img.tobytes()


def test_jpeg_strip_is_lossless_and_verified(signed, tmp_path):
    photo = make_jpeg(tmp_path / "photo.jpg")
    before = pixels(photo)
    scan = scan_files(signed, [photo])
    fid = next(f["id"] for f in scan["findings"] if f["type"] == "file_metadata")
    r = signed.client.post("/api/erase/metadata/preview", json={"finding_ids": [fid]})
    job = r.json()
    assert job["summary"]["fields"]["photo.jpg"] == ["artist", "gps"]
    assert job["confirm_phrase"] == "STRIP 1 FILE"
    out = real(signed, job)
    assert out["result"]["ok"] and out["details"]["cleaned"] == ["photo.jpg"]
    assert metadata_strip.read_personal(photo) == {}
    assert pixels(photo) == before  # lossless
    after = signed.client.get(f"/api/scans/{scan['id']}").json()
    assert next(f for f in after["findings"] if f["id"] == fid)["status"] == "erased"
    with signed.db.connect() as c:
        act = c.execute(
            "SELECT * FROM action WHERE finding_id = ? AND dry_run = 0", (fid,)
        ).fetchone()
    assert act["verified_at"] is not None and act["status"] == "stripped"


def test_metadata_dry_run_changes_nothing(signed, tmp_path):
    photo = make_jpeg(tmp_path / "photo.jpg")
    digest = hashlib.sha256(photo.read_bytes()).hexdigest()
    job = signed.client.post(
        "/api/erase/metadata/preview", json={"file_paths": [str(photo)]}
    ).json()
    assert run(signed, job).status_code == 200
    assert hashlib.sha256(photo.read_bytes()).hexdigest() == digest


def test_png_pdf_and_docx_are_cleaned(signed, tmp_path):
    from PIL import Image
    from PIL.PngImagePlugin import PngInfo

    png = tmp_path / "shot.png"
    info = PngInfo()
    info.add_text("Author", "Alice Example")
    Image.new("RGB", (4, 4), (10, 20, 30)).save(png, pnginfo=info)
    exif = Image.Exif()
    exif[0x013B] = "Alice Example"
    with Image.open(png) as img:
        img.save(png, pnginfo=info, exif=exif)
    pdf = make_pdf(tmp_path / "letter.pdf")
    docx = make_docx(tmp_path / "cv.docx")
    import zipfile

    with zipfile.ZipFile(docx) as z:
        body_before = z.read("word/document.xml")

    job = signed.client.post(
        "/api/erase/metadata/preview", json={"file_paths": [str(png), str(pdf), str(docx)]}
    ).json()
    assert job["summary"]["files"] == 3, job["summary"]
    out = real(signed, job)
    assert out["result"]["ok"], out["details"]
    for f in (png, pdf, docx):
        assert metadata_strip.read_personal(f) == {}, f.name
    assert b"Alice" not in png.read_bytes()
    with zipfile.ZipFile(docx) as z:
        assert z.read("word/document.xml") == body_before
    from pypdf import PdfReader

    assert len(PdfReader(pdf).pages) == 1


def test_metadata_strip_refuses_target_findings(signed):
    cid = signed.granted_consent(usernames=["bobby"])
    signed.web.routes["https://api.github.com/users/bobby"] = (200, {"login": "bobby"})
    scan = signed.scan(mode="target", consent_id=cid)
    fid = scan["findings"][0]["id"]
    r = signed.client.post("/api/erase/metadata/preview", json={"finding_ids": [fid]})
    assert r.status_code == 403


def test_metadata_strip_refuses_unsupported_and_system_paths(signed, tmp_path):
    txt = write(tmp_path / "notes.txt")
    job = signed.client.post("/api/erase/metadata/preview", json={"file_paths": [str(txt)]}).json()
    assert job["summary"]["files"] == 0 and job["summary"]["problems"]


def test_jpeg_segment_stripper_keeps_image_data():
    data = (
        b"\xff\xd8"
        + b"\xff\xe1\x00\x08Exif\x00\x00"
        + b"\xff\xdb\x00\x04\x01\x02"
        + b"\xff\xfe\x00\x05hi!"
        + b"\xff\xda\x00\x02IMAGEDATA\xff\xd9"
    )
    out = metadata_strip.strip_jpeg(data)
    assert b"Exif" not in out and b"hi!" not in out
    assert out.endswith(b"\xff\xda\x00\x02IMAGEDATA\xff\xd9") and b"\xff\xdb" in out


# ---- checklists and guides -----------------------------------------------------------------


def test_account_checklist_marks_pending_never_erased(tmp_path):
    from tests.test_recon_sources import make_mbox

    h = Harness(tmp_path)
    h.sign_in()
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
    h.scan(mode="self", mbox_paths=[str(mbox)])
    accounts = h.client.get("/api/erase/accounts").json()
    acct = next(a for a in accounts["accounts"] if a["site"] == "shopsite.example")
    assert acct["search_url"].startswith("https://duckduckgo.com/?q=")
    fid = acct["finding_id"]
    for step in ("recover", "remove_content", "delete"):
        r = h.client.post(f"/api/erase/accounts/{fid}/steps", json={"step": step, "done": True})
        assert r.json()["status"] == "found"
    r = h.client.post(f"/api/erase/accounts/{fid}/steps", json={"step": "confirm", "done": True})
    assert r.json()["status"] == "pending"
    with h.db.connect() as c:
        assert (
            c.execute("SELECT status FROM finding WHERE id = ?", (fid,)).fetchone()[0] == "pending"
        )
        act = c.execute("SELECT * FROM action WHERE finding_id = ?", (fid,)).fetchone()
        assert act["status"] == "deletion_requested" and act["verified_at"] is None
    r = h.client.post(f"/api/erase/accounts/{fid}/steps", json={"step": "delete", "done": False})
    assert r.json()["status"] == "found"


def test_unconfirmed_username_matches_are_not_listed_for_deletion(tmp_path):
    h = Harness(tmp_path, dev_mode=True)
    h.sign_in()
    h.scan(mode="self", usernames=["persona_test"])
    listed = h.client.get("/api/erase/accounts").json()["accounts"]
    assert listed == []  # mock matches are unconfirmed; no inbox accounts in this scan


def test_checklist_refuses_target_findings(signed):
    cid = signed.granted_consent(usernames=["bobby"])
    signed.web.routes["https://api.github.com/users/bobby"] = (200, {"login": "bobby"})
    scan = signed.scan(mode="target", consent_id=cid)
    fid = scan["findings"][0]["id"]
    r = signed.client.post(
        f"/api/erase/accounts/{fid}/steps", json={"step": "delete", "done": True}
    )
    assert r.status_code == 403


def test_google_guides_use_checked_links_and_security_checklist_saves(signed):
    g = signed.client.get("/api/guides").json()
    urls = {link["url"] for guide in g["google"] for link in guide["links"]}
    assert urls == {
        "https://myactivity.google.com/results-about-you",
        "https://support.google.com/websearch/answer/12719076",
        "https://search.google.com/search-console/remove-outdated-content",
        "https://support.google.com/websearch/answer/6349986",
    }
    ids = {i["id"] for i in g["security"]}
    assert {"2fa_email", "passkeys", "privacy_settings", "unused_email"} <= ids
    r = signed.client.post("/api/guides/security", json={"step": "passkeys", "done": True})
    assert r.status_code == 200
    again = signed.client.get("/api/guides").json()
    assert next(i for i in again["security"] if i["id"] == "passkeys")["done_at"]


# ---- test computer tooling -----------------------------------------------------------------


def test_test_computer_needs_dev_mode(monkeypatch, tmp_path):
    import backend.main as main

    monkeypatch.setenv("VT_TEST_COMPUTER", str(tmp_path))
    monkeypatch.delenv("VT_DEV_MODE", raising=False)
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: pytest.fail("server started"))
    with pytest.raises(SystemExit, match="VT_DEV_MODE"):
        main.run()


def test_make_test_computer_builds_profiles_the_app_finds(tmp_path):
    from backend.erase.browsers import LocalEnv, find_profiles, plan_temp
    from tools.make_test_computer import build

    build(tmp_path)
    env = LocalEnv(
        platform="win32",
        local_appdata=tmp_path / "LocalAppData",
        appdata=tmp_path / "AppData",
        home=tmp_path / "home",
        temp=tmp_path / "Temp",
        processes=set,
    )
    labels = {p.label for p in find_profiles(env)}
    assert labels == {"Chrome / Default", "Edge / Default", "Firefox / test.default-release"}
    assert {Path(i.path).name for i in plan_temp(env)} == {"old-installer.tmp", "old-folder"}
