"""Each recon source, with mock data. No test touches the network or real API keys."""

import json
import mailbox
import zipfile
from email.message import EmailMessage
from pathlib import Path

import httpx
import pytest

from backend.auth.consent import Scope
from backend.clock import FrozenClock
from backend.recon import file_meta, guided, maigret_source
from backend.recon.base import ScanContext, ScanInputs, Skip, SourceError
from backend.recon.github import GithubPlugin
from backend.recon.hibp import HibpPlugin
from backend.recon.inbox import InboxPlugin
from tests.conftest import USER, FakeWeb

FIXTURES = Path(__file__).parent / "fixtures"


def ctx(web=None, mode="self", email=USER, usernames=(), mbox=(), files=(), mock=False):
    web = web or FakeWeb()
    return ScanContext(
        mode,
        Scope(email, tuple(usernames)),
        ScanInputs(list(mbox), list(files)),
        mock,
        FrozenClock(),
        web.client(),
    )


# ---- inbox ---------------------------------------------------------------------------------


def make_mbox(path: Path, messages):
    box = mailbox.mbox(path)
    for frm, to, subject, date, body in messages:
        m = EmailMessage()
        m["From"], m["To"], m["Subject"], m["Date"] = frm, to, subject, date
        m.set_content(body)
        box.add(m)
    box.flush()
    box.close()
    return path


def test_inbox_finds_signup_messages_and_ignores_others(tmp_path):
    mbox = make_mbox(
        tmp_path / "export.mbox",
        [
            (
                "Shop <noreply@mail.shopsite.example>",
                USER,
                "Welcome to Shop!",
                "Tue, 03 Mar 2020 10:00:00 +0000",
                "BODY-MARKER-1",
            ),
            (
                "Shop <noreply@mail.shopsite.example>",
                USER,
                "Welcome back",
                "Mon, 01 Jan 2024 10:00:00 +0000",
                "x",
            ),
            (
                "Forum <accounts@forumsite.example>",
                USER,
                "Please verify your email address",
                "Wed, 04 Mar 2021 10:00:00 +0000",
                "x",
            ),
            (
                "News <news@papersite.example>",
                USER,
                "Today's headlines",
                "Wed, 04 Mar 2021 10:00:00 +0000",
                "x",
            ),
            (
                "Friend <friend@gmail.com>",
                USER,
                "Welcome to the family!",
                "Wed, 04 Mar 2021 10:00:00 +0000",
                "x",
            ),
        ],
    )
    found = InboxPlugin().run(ctx(mbox=[str(mbox)]))
    by_domain = {f.value: f for f in found}
    assert set(by_domain) == {"shopsite.example", "forumsite.example"}
    shop = by_domain["shopsite.example"]
    assert shop.evidence_date == "2020-03-03"  # earliest sign-up message = account age
    assert shop.detail["messages"] == 2
    assert shop.confidence == 0.8
    assert "BODY-MARKER-1" not in json.dumps([f.detail for f in found])  # bodies never read


def test_inbox_is_self_only():
    assert InboxPlugin().should_run(ctx(mode="target", mbox=["C:/x.mbox"])) is False


def test_inbox_refuses_unsafe_path(tmp_path):
    with pytest.raises(SourceError, match="Not found"):
        InboxPlugin().run(ctx(mbox=[str(tmp_path / "missing.mbox")]))
    txt = tmp_path / "notes.txt"
    txt.write_text("x")
    with pytest.raises(SourceError, match="Unsupported file type"):
        InboxPlugin().run(ctx(mbox=[str(txt)]))


# ---- Maigret -------------------------------------------------------------------------------


def test_maigret_report_parsing_real_format():
    report = json.loads((FIXTURES / "maigret_report_simple.json").read_text())
    found = maigret_source.parse_report("persona_test", report)
    assert [f.detail["site"] for f in found] == ["GitLab", "Reddit"]  # 'Available' dropped
    assert all(f.needs_confirmation for f in found)
    assert found[0].confidence == 0.7 and found[1].confidence == 0.3
    assert found[0].detail["url"] == "https://gitlab.com/persona_test"


def test_maigret_not_installed_is_skipped(monkeypatch):
    monkeypatch.setattr(maigret_source, "maigret_command", lambda: None)
    with pytest.raises(Skip, match="not installed"):
        maigret_source.MaigretPlugin().run(ctx(usernames=["persona_test"]))


def test_maigret_runs_without_recursion_and_only_for_scope(monkeypatch):
    calls = []

    def fake_run(args, cwd, **kwargs):
        calls.append(args)
        out = Path(args[args.index("--folderoutput") + 1])
        (out / f"report_{args[1]}_simple.json").write_text(
            (FIXTURES / "maigret_report_simple.json").read_text()
        )
        return type("P", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(maigret_source, "maigret_command", lambda: ["maigret"])
    monkeypatch.setattr(maigret_source.subprocess, "run", fake_run)
    found = maigret_source.MaigretPlugin().run(ctx(usernames=["persona_test", "second"]))
    assert [c[1] for c in calls] == ["persona_test", "second"]
    for c in calls:
        assert "--no-recursion" in c and "--no-extracting" in c
    assert len(found) == 4


def test_maigret_mock_mode_never_runs_process(monkeypatch):
    monkeypatch.setattr(maigret_source, "maigret_command", lambda: pytest.fail("ran maigret"))
    found = maigret_source.MaigretPlugin().run(ctx(usernames=["demo"], mock=True))
    assert found and all(f.is_mock and f.needs_confirmation for f in found)


# ---- Have I Been Pwned ---------------------------------------------------------------------

BREACH = {
    "Name": "Adobe",
    "Title": "Adobe",
    "Domain": "adobe.com",
    "BreachDate": "2013-10-04",
    "AddedDate": "2013-12-04T00:00:00Z",
    "PwnCount": 152445165,
    "DataClasses": ["Email addresses", "Password hints", "Passwords", "Usernames"],
    "IsVerified": True,
    "IsSensitive": False,
}


def test_hibp_without_key_gives_labelled_mock():
    web = FakeWeb()
    found = HibpPlugin().run(ctx(web))
    assert found and all(f.is_mock and "(mock)" in f.value for f in found)
    assert web.requests == []


def test_hibp_with_key_parses_breaches(monkeypatch):
    monkeypatch.setenv("VT_HIBP_API_KEY", "test-key")
    web = FakeWeb()
    web.routes["https://haveibeenpwned.com/api/v3/breachedaccount/"] = (200, [BREACH])
    [f] = HibpPlugin().run(ctx(web))
    req = web.requests[0]
    assert req.headers["hibp-api-key"] == "test-key" and req.headers["user-agent"]
    assert "alice%40example.com" in str(req.url)
    assert f.value == "Adobe" and f.evidence_date == "2013-10-04" and f.confidence == 1.0
    assert f.detail["data_classes"] == BREACH["DataClasses"]  # kinds of data, never values
    assert not f.is_mock


def test_hibp_not_found_and_errors(monkeypatch):
    monkeypatch.setenv("VT_HIBP_API_KEY", "test-key")
    web = FakeWeb()
    assert HibpPlugin().run(ctx(web)) == []  # 404 = not in any breach
    web.routes["https://haveibeenpwned.com"] = (429, {})
    with pytest.raises(SourceError, match="Rate limited"):
        HibpPlugin().run(ctx(web))
    web.routes["https://haveibeenpwned.com"] = (401, {})
    with pytest.raises(SourceError, match="refused"):
        HibpPlugin().run(ctx(web))


# ---- GitHub --------------------------------------------------------------------------------


def github_web(email=USER):
    web = FakeWeb()
    web.routes["https://api.github.com/search/commits"] = (
        200,
        {
            "total_count": 3,
            "items": [
                {
                    "html_url": "https://github.com/a/one/commit/1",
                    "repository": {"full_name": "a/one"},
                    "commit": {
                        "author": {"name": "Alice", "email": email, "date": "2020-01-02T00:00:00Z"}
                    },
                },
                {
                    "html_url": "https://github.com/a/one/commit/2",
                    "repository": {"full_name": "a/one"},
                    "commit": {
                        "author": {"name": "Alice", "email": email, "date": "2019-05-06T00:00:00Z"}
                    },
                },
                {
                    "html_url": "https://github.com/z/other/commit/3",
                    "repository": {"full_name": "z/other"},
                    "commit": {
                        "author": {"name": "Zed", "email": "zed@example.com", "date": "2020-01-01"}
                    },
                },
            ],
        },
    )
    web.routes["https://api.github.com/users/alice99/repos"] = (200, [{"full_name": "alice99/x"}])
    web.routes["https://api.github.com/users/alice99"] = (
        200,
        {
            "login": "alice99",
            "html_url": "https://github.com/alice99",
            "name": "Alice",
            "created_at": "2015-02-03T00:00:00Z",
            "public_repos": 1,
            "location": "Somewhere",
        },
    )
    return web


def test_github_commits_and_user():
    web = github_web()
    found = GithubPlugin().run(ctx(web, usernames=["alice99", "nobody"]))
    commits = [f for f in found if f.type == "commit_email"]
    assert [c.value for c in commits] == ["a/one"]  # other author's commit ignored
    assert commits[0].evidence_date == "2019-05-06" and commits[0].detail["commits_seen"] == 2
    [account] = [f for f in found if f.type == "username_account"]
    assert account.needs_confirmation and account.detail["repos"] == ["alice99/x"]
    assert "Somewhere" not in json.dumps(account.detail)  # location is not read
    assert "q=author-email%3Aalice%40example.com" in str(web.requests[0].url)


def test_github_rate_limit_is_reported():
    web = FakeWeb()
    web.routes["https://api.github.com"] = (403, {})
    with pytest.raises(SourceError, match="rate limit"):
        GithubPlugin().run(ctx(web))


# ---- file metadata -------------------------------------------------------------------------


def make_jpeg(path: Path, artist="Alice Example", gps=True):
    from PIL import Image

    img = Image.new("RGB", (8, 8))
    exif = Image.Exif()
    if artist:
        exif[0x013B] = artist
    exif[0x010F] = "ExampleCam"
    if gps:
        exif[0x8825] = {1: "N", 2: (12.0, 34.0, 56.0), 3: "E", 4: (65.0, 43.0, 21.0)}
    img.save(path, exif=exif)
    return path


def make_docx(path: Path, creator="Alice Example"):
    core = (
        '<?xml version="1.0"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/'
        'package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<dc:creator>{creator}</dc:creator><cp:lastModifiedBy>A. E.</cp:lastModifiedBy>"
        "</cp:coreProperties>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("docProps/core.xml", core)
        zf.writestr("word/document.xml", "<w:document/>")
    return path


def make_pdf(path: Path, author="Alice Example"):
    from pypdf import PdfWriter

    w = PdfWriter()
    w.add_blank_page(72, 72)
    w.add_metadata({"/Author": author, "/Producer": "ExampleWriter"})
    with open(path, "wb") as f:
        w.write(f)
    return path


def test_file_metadata_reports_personal_fields_without_gps_coordinates(tmp_path):
    files = [
        str(make_jpeg(tmp_path / "photo.jpg")),
        str(make_docx(tmp_path / "cv.docx")),
        str(make_pdf(tmp_path / "letter.pdf")),
        str(make_jpeg(tmp_path / "plain.jpg", artist=None, gps=False)),
    ]
    found = file_meta.FileMetaPlugin().run(ctx(files=files))
    by_name = {Path(f.detail["path"]).name: f for f in found}
    assert set(by_name) == {"photo.jpg", "cv.docx", "letter.pdf"}  # plain.jpg has nothing personal
    photo = by_name["photo.jpg"].detail["fields"]
    assert photo["artist"] == "Alice Example"
    assert photo["gps"].startswith("present")
    assert "12" not in json.dumps(photo["gps"]) and "65" not in json.dumps(photo)
    assert by_name["cv.docx"].detail["fields"]["author"] == "Alice Example"
    assert by_name["letter.pdf"].detail["fields"]["author"] == "Alice Example"


def test_file_metadata_is_self_only():
    assert file_meta.FileMetaPlugin().should_run(ctx(mode="target", files=["C:/a.jpg"])) is False


# ---- guided queries ------------------------------------------------------------------------


def test_guided_queries_use_only_scope_and_fetch_nothing():
    items = guided.queries(Scope("bob@example.com", ("bobby",)))
    assert items and all(i["url"].startswith("https://") for i in items)
    text = json.dumps(items)
    assert "bob%40example.com" in text and "bobby" in text
    assert {i["engine"] for i in items} == {"Google", "Bing", "DuckDuckGo"}


def test_no_source_uses_real_network_in_tests():
    # The FakeWeb transport is the only transport the harness hands out.
    assert isinstance(FakeWeb().client()._transport, httpx.MockTransport)
