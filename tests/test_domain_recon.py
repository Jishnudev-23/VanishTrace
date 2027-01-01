"""Addition D 'done when': a scan is refused for an unverified domain, and personal details
are masked in reports. All network and DNS traffic goes to FakeWeb / FakeDNS."""

import io
import json
import re

import pytest
from pypdf import PdfReader

from backend.domains import verify
from tests.conftest import Harness

DOMAIN = "acme-corp.com"  # fictional organisation; nothing real is contacted


@pytest.fixture
def h(tmp_path):
    h = Harness(tmp_path)
    h.sign_in()
    return h


def add(h, name=DOMAIN):
    r = h.client.post("/api/domains", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()


def publish_txt(h, d):
    h.dns.records[(d["txt_name"], "TXT")] = [d["txt_value"]]


def verified(h):
    d = add(h)
    publish_txt(h, d)
    assert h.client.post(f"/api/domains/{d['id']}/verify").status_code == 200
    return d


def staff_pdf() -> bytes:
    """A public PDF with a staff name in its metadata and a staff address in its text."""
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.setAuthor("Jane Smith")
    c.setCreator("Microsoft Word 2016")
    c.drawString(72, 720, f"Contact jane.smith@{DOMAIN} or info@{DOMAIN}")
    c.drawString(72, 700, f"Also priya.nair@{DOMAIN}")
    c.save()
    return buf.getvalue()


def fake_org(h):
    h.web.routes["https://crt.sh/"] = (
        200,
        [
            {
                "name_value": f"{DOMAIN}\nwww.{DOMAIN}",
                "not_before": "2026-09-01T00:00:00",
                "issuer_name": "CA",
            },
            {"name_value": f"staging.{DOMAIN}", "not_before": "2026-12-01T00:00:00"},
            {"name_value": f"*.{DOMAIN}", "not_before": "2026-10-01T00:00:00"},
            {"name_value": "evil.other.example", "not_before": "2026-10-01T00:00:00"},
        ],
    )
    h.dns.records[(DOMAIN, "TXT")] = [
        "v=spf1 include:mail.example +all",
        "google-site-verification=abc",
    ]
    h.dns.records[(DOMAIN, "MX")] = ["10 mx.mailhost.example."]

    pdf = staff_pdf()
    sitemap = (
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"<url><loc>https://www.{DOMAIN}/files/annual-report.pdf</loc></url>"
        f"<url><loc>https://elsewhere.example/other.pdf</loc></url></urlset>"
    )
    handler = h.web.handler

    def routed(request):
        url = str(request.url)
        if url == f"https://{DOMAIN}/sitemap.xml":
            h.web.requests.append(request)
            import httpx

            return httpx.Response(200, content=sitemap.encode())
        if url == f"https://www.{DOMAIN}/files/annual-report.pdf":
            h.web.requests.append(request)
            import httpx

            return httpx.Response(200, content=pdf)
        return handler(request)

    h.web.handler = routed


def scan(h, d, **body):
    r = h.client.post(f"/api/domains/{d['id']}/scans", json=body)
    return r


def view(h, scan_id):
    r = h.client.get(f"/api/domains/scans/{scan_id}")
    assert r.status_code == 200, r.text
    return r.json()


# ---- the gate: refused for an unverified domain --------------------------------------------


def test_scan_refused_for_an_unverified_domain(h):
    d = add(h)
    assert d["verified"] is False and d["txt_value"].startswith("vanishtrace-verify=")
    r = scan(h, d)
    assert r.status_code == 403 and r.json()["reason"] == "domain_not_verified"
    assert h.web.requests == []  # nothing was looked up


def test_verification_needs_the_exact_txt_record(h):
    d = add(h)
    assert h.client.post(f"/api/domains/{d['id']}/verify").status_code == 409
    h.dns.records[(d["txt_name"], "TXT")] = ["vanishtrace-verify=wrong-token"]
    assert h.client.post(f"/api/domains/{d['id']}/verify").status_code == 409
    publish_txt(h, d)
    r = h.client.post(f"/api/domains/{d['id']}/verify")
    assert r.status_code == 200 and r.json()["verified_via"] == "dns_txt"


def test_removing_the_txt_record_stops_scanning(h):
    d = verified(h)
    fake_org(h)
    assert scan(h, d).status_code == 201
    h.dns.records.pop((d["txt_name"], "TXT"))
    r = scan(h, d)
    assert r.status_code == 403 and r.json()["reason"] == "txt_removed"


def test_another_users_domain_cannot_be_scanned(h):
    d = verified(h)
    h.client.post("/api/auth/logout")
    h.client.cookies.clear()
    h.sign_in("mallory@example.com")
    r = scan(h, d)
    assert r.status_code == 404
    # Adding the same name gives mallory her own unverified entry, not alice's verification.
    mine = add(h)
    assert mine["id"] != d["id"] and mine["verified"] is False
    assert scan(h, mine).status_code == 403


def test_scan_refused_without_sign_in(tmp_path):
    h = Harness(tmp_path)
    assert h.client.post("/api/domains/1/scans", json={}).status_code in (401, 404)


def test_rejections_are_audited(h):
    d = add(h)
    scan(h, d)
    with h.db.connect() as c:
        events = [r["event"] for r in c.execute("SELECT event FROM audit_log")]
    assert "domain_scan_rejected" in events


@pytest.mark.parametrize("bad", ["not a domain", "localhost", "192.168.1.10", "-bad-.com", "a..b"])
def test_invalid_names_are_refused(h, bad):
    assert h.client.post("/api/domains", json={"name": bad}).status_code == 422


def test_names_are_normalised(h):
    assert add(h, "https://WWW.Acme-Corp.com/path")["name"] == "www.acme-corp.com"


# ---- test domains ---------------------------------------------------------------------------


def test_test_domains_need_no_record_and_use_no_network(h):
    d = add(h, "demo.example.com")
    assert d["verified"] and d["test_domain"]
    r = scan(h, d)
    assert r.status_code == 201
    v = view(h, r.json()["scan_id"])
    assert v["mock"] is True and v["findings"]
    assert h.web.requests == [] and h.dns.queries == []


@pytest.mark.parametrize(
    "name,test",
    [
        ("example.com", True),
        ("x.example.org", True),
        ("lab.test", True),
        ("acme.example", True),
        ("acme-corp.com", False),
        ("examplecom.net", False),
    ],
)
def test_reserved_test_domains(name, test):
    assert verify.is_test_domain(name) is test


# ---- sources ------------------------------------------------------------------------------


def test_passive_sources_find_organisational_exposure(h):
    d = verified(h)
    fake_org(h)
    v = view(h, scan(h, d).json()["scan_id"])
    titles = [f["title"] for f in v["findings"]]
    assert any("host names are public" in t for t in titles)
    assert f"Internal-looking host in certificate logs: staging.{DOMAIN}" in titles
    assert "SPF allows any sender (+all)" in titles and "No DMARC record" in titles
    assert "No CAA record" in titles and "TXT records reveal services you use" in titles
    assert any("names found in public document metadata" in t for t in titles)
    assert f"Staff addresses look like first.last@{DOMAIN}" in titles
    sub = next(f for f in v["findings"] if f["category"] == "subdomains")
    assert "evil.other.example" not in json.dumps(sub)  # other domains ignored
    assert v["sources"]["public_code"].startswith("skipped")  # no GitHub token
    for f in v["findings"]:
        assert f["source"] and f["found_at"] and f["fix"]  # source, date and a fix


def test_only_documents_on_the_domain_are_fetched(h):
    d = verified(h)
    fake_org(h)
    scan(h, d, urls=["https://elsewhere.example/leak.pdf", f"https://www.{DOMAIN}/x.txt"])
    hosts = {r.url.host for r in h.web.requests}
    assert "elsewhere.example" not in hosts
    assert hosts <= {"crt.sh", DOMAIN, f"www.{DOMAIN}"}


def test_public_code_with_a_token(h, monkeypatch):
    monkeypatch.setenv("VT_GITHUB_TOKEN", "test-token")
    d = verified(h)
    fake_org(h)
    h.web.routes["https://api.github.com/search/code"] = (
        200,
        {
            "items": [
                {"path": "deploy/.env", "repository": {"full_name": "someone/tools"}},
                {"path": "README.md", "repository": {"full_name": "other/docs"}},
            ]
        },
    )
    v = view(h, scan(h, d).json()["scan_id"])
    code = {f["detail"]["repository"]: f for f in v["findings"] if f["category"] == "public_code"}
    assert (
        code["someone/tools"]["severity"] == "medium" and code["other/docs"]["severity"] == "info"
    )
    auth = [r for r in h.web.requests if r.url.path == "/search/code"][0]
    assert auth.headers["authorization"] == "Bearer test-token"


# ---- masking: stored data and reports ------------------------------------------------------

PERSONAL = ("Jane Smith", "Smith", "jane.smith", "priya.nair", "Priya")


def test_personal_details_are_masked_in_storage_and_reports(h):
    d = verified(h)
    fake_org(h)
    scan_id = scan(h, d).json()["scan_id"]
    v = view(h, scan_id)
    api_text = json.dumps(v)
    with h.db.connect() as c:
        dump = "\n".join(c.iterdump())
    html = h.client.get(f"/api/domains/scans/{scan_id}/report.html?acknowledge=1").content.decode()
    pdf_bytes = h.client.get(f"/api/domains/scans/{scan_id}/report.pdf?acknowledge=1").content
    pdf = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf_bytes)).pages)
    for where, text in (("api", api_text), ("db", dump), ("html", html), ("pdf", pdf)):
        for personal in PERSONAL:
            assert personal.lower() not in text.lower(), (where, personal)
    flat = " ".join(pdf.split())
    assert "J********h" in html and "J********h" in flat  # masked author
    assert f"first.last@{DOMAIN}" in html
    assert f"info@{DOMAIN}" in html  # role addresses are not personal


def test_report_needs_the_warning_acknowledged(h):
    d = add(h, "demo.example.com")
    scan_id = scan(h, d).json()["scan_id"]
    assert h.client.get(f"/api/domains/scans/{scan_id}/report.pdf").status_code == 428
    r = h.client.get(f"/api/domains/scans/{scan_id}/report.pdf?acknowledge=1")
    assert r.content.startswith(b"%PDF")


def test_report_escapes_untrusted_text(h):
    d = verified(h)
    h.web.routes["https://crt.sh/"] = (
        200,
        [{"name_value": f"<script>alert(1)</script>.{DOMAIN}", "not_before": "2026-01-01"}],
    )
    scan_id = scan(h, d).json()["scan_id"]
    html = h.client.get(f"/api/domains/scans/{scan_id}/report.html?acknowledge=1").content.decode()
    assert "<script>" not in html and "default-src 'none'" in html


def test_email_format_only_keeps_the_pattern():
    from backend.domains import sources

    out = sources.email_format(
        DOMAIN,
        [f"jane.smith@{DOMAIN}", f"raj.kumar@{DOMAIN}", f"info@{DOMAIN}", "someone@gmail.com"],
    )
    text = json.dumps([o.detail for o in out])
    assert "jane" not in text and "raj" not in text and "gmail" not in text
    assert re.search(r"first\.last@acme-corp\.com", text)


def test_masked_examples_keep_the_organisation_domain():
    from backend.domains import sources

    [fmt] = [
        f
        for f in sources.email_format(DOMAIN, [f"jane.smith@{DOMAIN}"])
        if f.category == "email_format"
    ]
    assert fmt.detail["examples_masked"] == [f"j********h@{DOMAIN}"]
