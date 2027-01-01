"""Passive sources for Domain Recon. Each returns DomainFindings that are already masked:
no staff name or personal email address is ever stored, only masked forms, counts and the
address format.

- Certificate transparency (crt.sh JSON; checked 2027-01-02: entries carry name_value, which
  may hold several names separated by newlines, not_before, not_after, issuer_name).
- DNS: SPF, DMARC, CAA, MX and TXT records that reveal third-party services.
- Public documents: from the domain's sitemap.xml and URLs the user gives on that domain;
  document metadata (author, creator, software, company) and email addresses in PDF text,
  used only to work out the address format.
- Public code: GitHub code search for the domain (GitHub requires a token for code search).
- Email format: derived from addresses seen; only the pattern is kept.
"""

from __future__ import annotations

import io
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import httpx
from defusedxml import ElementTree

from ..recon import file_meta
from ..recon.base import USER_AGENT, clean_text
from ..reports.snapshot import mask_text
from .verify import Resolver

ROLE_LOCALS = {
    "info",
    "contact",
    "hello",
    "support",
    "help",
    "sales",
    "security",
    "abuse",
    "admin",
    "webmaster",
    "postmaster",
    "hostmaster",
    "noreply",
    "no-reply",
    "press",
    "media",
    "jobs",
    "careers",
    "privacy",
    "dpo",
    "legal",
    "billing",
    "office",
    "hr",
}
SENSITIVE_HOST = re.compile(
    r"(?:^|[.-])(dev|develop|staging|stage|test|qa|uat|admin|vpn|intranet|"
    r"internal|jenkins|gitlab|git|jira|old|backup|bak|db|sql|grafana|"
    r"kibana)(?:[.-]|\d|$)"
)
VENDOR_TXT = {
    "google-site-verification": "Google",
    "ms=": "Microsoft 365",
    "facebook-domain-verification": "Facebook",
    "apple-domain-verification": "Apple",
    "atlassian-domain-verification": "Atlassian",
    "docusign": "DocuSign",
    "adobe-idp-site-verification": "Adobe",
    "stripe-verification": "Stripe",
    "zoom-domain-verification": "Zoom",
    "hubspot": "HubSpot",
    "amazonses": "Amazon SES",
    "slack-domain-verification": "Slack",
    "github-verification": "GitHub",
}
DOC_SUFFIXES = (".pdf", ".docx", ".xlsx", ".pptx")
MAX_DOCS = 10
MAX_DOC_BYTES = 15 * 1024 * 1024
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


@dataclass
class DomainFinding:
    source: str
    category: str
    severity: str  # info | low | medium | high
    title: str
    fix: str
    detail: dict = field(default_factory=dict)
    evidence_date: str | None = None


class SourceSkipped(Exception):
    pass


def _in_domain(host: str | None, domain: str) -> bool:
    host = (host or "").lower().rstrip(".")
    return host == domain or host.endswith("." + domain)


# ---- certificate transparency --------------------------------------------------------------


def certificate_transparency(http: httpx.Client, domain: str) -> list[DomainFinding]:
    r = http.get(
        "https://crt.sh/",
        params={"q": f"%.{domain}", "output": "json"},
        headers={"User-Agent": USER_AGENT},
        timeout=60.0,
    )
    if r.status_code != 200:
        raise SourceSkipped(f"crt.sh answered HTTP {r.status_code}.")
    hosts: dict[str, str] = {}
    wildcard = False
    for entry in r.json() if r.content else []:
        when = str(entry.get("not_before", ""))[:10] or None
        for name in str(entry.get("name_value", "")).lower().split("\n"):
            name = name.strip().rstrip(".")
            if name.startswith("*."):
                wildcard = True
                name = name[2:]
            if name and _in_domain(name, domain) and "@" not in name:
                if name not in hosts or (when and when > (hosts[name] or "")):
                    hosts[name] = when
    out: list[DomainFinding] = []
    if hosts:
        latest = max((d for d in hosts.values() if d), default=None)
        out.append(
            DomainFinding(
                "crtsh",
                "subdomains",
                "info",
                f"{len(hosts)} host names are public in certificate logs",
                "Certificate logs are public by design. Make sure every listed host is meant to be "
                "reachable, and retire names you no longer use.",
                {"hosts": sorted(hosts)[:200], "wildcard_certificate": wildcard},
                latest,
            )
        )
    for host, when in sorted(hosts.items()):
        if SENSITIVE_HOST.search(host.removesuffix("." + domain)):
            out.append(
                DomainFinding(
                    "crtsh",
                    "exposed_host",
                    "medium",
                    f"Internal-looking host in certificate logs: {host}",
                    "Check whether this host should be public. If not, restrict access (VPN, "
                    "IP allow-list, login) or use a wildcard certificate so the name is not "
                    "published.",
                    {"host": host},
                    when,
                )
            )
    return out


# ---- DNS ----------------------------------------------------------------------------------


def dns_checks(resolve: Resolver, domain: str) -> list[DomainFinding]:
    out: list[DomainFinding] = []
    txt = resolve(domain, "TXT")
    spf = [t for t in txt if t.lower().startswith("v=spf1")]
    if not spf:
        out.append(
            DomainFinding(
                "dns",
                "email_auth",
                "medium",
                "No SPF record",
                "Publish an SPF record listing the servers allowed to send your "
                "mail, ending in -all.",
                {},
            )
        )
    else:
        rule = spf[0].lower()
        if "+all" in rule.split():
            out.append(
                DomainFinding(
                    "dns",
                    "email_auth",
                    "high",
                    "SPF allows any sender (+all)",
                    "Replace +all with -all (or ~all while testing).",
                    {"spf": clean_text(spf[0], 300)},
                )
            )
        elif "?all" in rule.split() or "all" not in rule:
            out.append(
                DomainFinding(
                    "dns",
                    "email_auth",
                    "low",
                    "SPF does not reject others",
                    "End the SPF record with -all once all senders are listed.",
                    {"spf": clean_text(spf[0], 300)},
                )
            )
    dmarc = [t for t in resolve(f"_dmarc.{domain}", "TXT") if t.lower().startswith("v=dmarc1")]
    if not dmarc:
        out.append(
            DomainFinding(
                "dns",
                "email_auth",
                "medium",
                "No DMARC record",
                'Publish _dmarc TXT "v=DMARC1; p=none; rua=..." to start '
                "reporting, then move to p=quarantine or p=reject.",
                {},
            )
        )
    elif re.search(r"\bp\s*=\s*none\b", dmarc[0].lower()):
        out.append(
            DomainFinding(
                "dns",
                "email_auth",
                "low",
                "DMARC policy is p=none",
                "Move to p=quarantine, then p=reject, once reports look clean.",
                {"dmarc": clean_text(dmarc[0], 300)},
            )
        )
    if not resolve(domain, "CAA"):
        out.append(
            DomainFinding(
                "dns",
                "certificates",
                "low",
                "No CAA record",
                "Add CAA records naming the certificate authorities you use, so "
                "others cannot be used for your domain.",
                {},
            )
        )
    vendors = sorted(
        {name for t in txt for key, name in VENDOR_TXT.items() if t.lower().startswith(key)}
    )
    if vendors:
        out.append(
            DomainFinding(
                "dns",
                "service_disclosure",
                "info",
                "TXT records reveal services you use",
                "Remove verification records for services you no longer use; "
                "they tell attackers which vendors to impersonate.",
                {"services": vendors},
            )
        )
    mx = resolve(domain, "MX")
    if mx:
        out.append(
            DomainFinding(
                "dns",
                "mail_provider",
                "info",
                "Mail servers are public",
                "Expected. Attackers can see your mail provider, so keep its "
                "security settings (MFA, phishing filters) strict.",
                {"mx": [clean_text(m, 120) for m in mx[:10]]},
            )
        )
    return out


# ---- public documents ---------------------------------------------------------------------


def _sitemap_docs(http: httpx.Client, domain: str) -> list[str]:
    try:
        r = http.get(
            f"https://{domain}/sitemap.xml",
            headers={"User-Agent": USER_AGENT},
            timeout=20.0,
            follow_redirects=True,
        )
    except httpx.HTTPError:
        return []
    if r.status_code != 200 or len(r.content) > 5_000_000:
        return []
    try:
        root = ElementTree.fromstring(r.content)
    except ElementTree.ParseError:
        return []
    urls = [el.text.strip() for el in root.iter() if el.tag.endswith("loc") and el.text]
    return [u for u in urls if urlparse(u).path.lower().endswith(DOC_SUFFIXES)]


def _doc_metadata(data: bytes, suffix: str) -> tuple[dict, list[str]]:
    with tempfile.TemporaryDirectory(prefix="vt-doc-") as tmp:
        path = Path(tmp) / f"doc{suffix}"
        path.write_bytes(data)
        if suffix == ".pdf":
            meta = file_meta._pdf_meta(path)
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(data))
            text = " ".join((p.extract_text() or "") for p in reader.pages[:3])
        else:
            meta = file_meta._office_meta(path)
            text = ""
    return meta, EMAIL_RE.findall(text)


def public_documents(
    http: httpx.Client, domain: str, extra_urls: list[str]
) -> tuple[list[DomainFinding], list[str]]:
    """Returns findings and the email addresses seen (used only for the format)."""
    urls = []
    for u in [*extra_urls, *_sitemap_docs(http, domain)]:
        p = urlparse(u)
        if (
            p.scheme in ("http", "https")
            and _in_domain(p.hostname, domain)
            and p.path.lower().endswith(DOC_SUFFIXES)
            and u not in urls
        ):
            urls.append(u)
    urls = urls[:MAX_DOCS]
    if not urls:
        raise SourceSkipped("No public documents found in sitemap.xml and none given.")
    authors, software, companies, addresses, checked, skipped = [], set(), set(), [], 0, 0
    for u in urls:
        try:
            r = http.get(u, headers={"User-Agent": USER_AGENT}, timeout=30.0)
        except httpx.HTTPError:
            skipped += 1
            continue
        if r.status_code != 200 or len(r.content) > MAX_DOC_BYTES:
            skipped += 1
            continue
        try:
            meta, emails = _doc_metadata(r.content, Path(urlparse(u).path).suffix.lower())
        except Exception:  # noqa: BLE001 - one broken document must not stop the source
            skipped += 1
            continue
        checked += 1
        for key in ("author", "creator", "last_modified_by"):
            if meta.get(key) and meta.get(key) not in authors:
                authors.append(meta[key])
        for key in ("producer", "application"):
            if meta.get(key):
                software.add(clean_text(meta[key], 80))
        if meta.get("company"):
            companies.add(clean_text(meta["company"], 80))
        addresses += emails
    out: list[DomainFinding] = []
    if authors:
        out.append(
            DomainFinding(
                "documents",
                "document_metadata",
                "medium",
                f"{len(authors)} names found in public document metadata",
                "Remove author and editor fields before publishing documents (most office suites "
                "have an 'inspect document' option), and re-upload the cleaned files.",
                {
                    "documents_checked": checked,
                    "names_masked": [mask_text(n) for n in authors[:20]],
                },
            )
        )
    if software:
        out.append(
            DomainFinding(
                "documents",
                "software_disclosure",
                "low",
                "Documents reveal software and versions",
                "Strip producer and application fields; old versions help attackers pick exploits.",
                {"software": sorted(software)[:20]},
            )
        )
    if companies:
        out.append(
            DomainFinding(
                "documents",
                "document_metadata",
                "info",
                "Documents carry company or department names",
                "Check that these are meant to be public.",
                {"values": sorted(companies)[:10]},
            )
        )
    if not out:
        out.append(
            DomainFinding(
                "documents",
                "document_metadata",
                "info",
                f"{checked} public documents checked: no personal metadata",
                "Keep stripping metadata before publishing.",
                {},
            )
        )
    return out, addresses


# ---- public code --------------------------------------------------------------------------


def public_code(http: httpx.Client, domain: str, token: str | None) -> list[DomainFinding]:
    if not token:
        raise SourceSkipped("GitHub code search needs VT_GITHUB_TOKEN.")
    r = http.get(
        "https://api.github.com/search/code",
        params={"q": f'"{domain}"', "per_page": 50},
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": USER_AGENT,
            "Authorization": f"Bearer {token}",
        },
        timeout=30.0,
    )
    if r.status_code in (403, 429):
        raise SourceSkipped("GitHub rate limit reached; try later.")
    if r.status_code != 200:
        raise SourceSkipped(f"GitHub code search answered HTTP {r.status_code}.")
    items = r.json().get("items", [])
    risky = re.compile(
        r"(\.env|config|settings|secret|credential|\.ya?ml|\.json|\.ini|\.pem|"
        r"\.key|docker-compose)",
        re.I,
    )
    repos: dict[str, list[str]] = {}
    for it in items:
        repo = clean_text((it.get("repository") or {}).get("full_name"), 140)
        repos.setdefault(repo, []).append(clean_text(it.get("path"), 200))
    out = []
    for repo, paths in sorted(repos.items()):
        sensitive = [p for p in paths if risky.search(p)]
        out.append(
            DomainFinding(
                "github",
                "public_code",
                "medium" if sensitive else "info",
                f"Public code mentions the domain: {repo}",
                "Check the files listed. If they hold hostnames, keys or passwords for your "
                "systems, rotate the secrets and ask the repository owner to remove them.",
                {"repository": repo, "paths": paths[:20], "config_like_paths": sensitive[:20]},
            )
        )
    return out


# ---- email format -------------------------------------------------------------------------


def email_format(domain: str, addresses: list[str]) -> list[DomainFinding]:
    personal: list[str] = []
    roles: set[str] = set()
    for address in {x.lower() for x in addresses}:
        local, _, host = address.partition("@")
        if host != domain and not host.endswith("." + domain):
            continue
        if local in ROLE_LOCALS:
            roles.add(local)
        else:
            personal.append(local)
    patterns: dict[str, int] = {}
    for local in personal:
        if re.fullmatch(r"[a-z]+\.[a-z]+", local):
            key = "first.last"
        elif re.fullmatch(r"[a-z]\.[a-z]+", local):
            key = "f.last"
        elif re.fullmatch(r"[a-z]+_[a-z]+", local):
            key = "first_last"
        elif re.fullmatch(r"[a-z][a-z]{2,}", local):
            key = "firstname or flast"
        else:
            key = "other"
        patterns[key] = patterns.get(key, 0) + 1
    if not personal and not roles:
        return []
    out = []
    if patterns:
        top = max(patterns, key=patterns.get)
        out.append(
            DomainFinding(
                "email_format",
                "email_format",
                "low",
                f"Staff addresses look like {top}@{domain}",
                "Attackers use the format to guess addresses for phishing. Use role addresses on "
                "public pages and keep phishing protection strict.",
                {
                    "pattern": f"{top}@{domain}",
                    "personal_addresses_seen": len(personal),
                    "examples_masked": [f"{mask_text(p)}@{domain}" for p in personal[:3]],
                },
            )
        )
    if roles:
        out.append(
            DomainFinding(
                "email_format",
                "role_addresses",
                "info",
                "Role addresses are public",
                "Expected. Make sure each one is monitored.",
                {"addresses": sorted(f"{r}@{domain}" for r in roles)},
            )
        )
    return out
