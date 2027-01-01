"""Domain Recon: add and verify domains, the scan gate, running the sources, results.

Gate (authorize_domain_scan): the domain must belong to the signed-in user and be verified.
A real domain's TXT record is checked again right before every scan. Reserved test domains
need no record and only ever get mock data.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable

import httpx

from .. import audit
from ..clock import Clock, iso
from ..crypto import Crypto
from ..db import Database
from . import sources, verify
from .sources import DomainFinding, SourceSkipped

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}


class DomainRefused(Exception):
    def __init__(self, status: int, reason: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.reason = reason
        self.message = message


def describe_domain(row: sqlite3.Row) -> dict:
    test = row["verified_via"] == "test_domain"
    return {
        "id": row["id"],
        "name": row["name"],
        "verified": bool(row["verified_at"]),
        "verified_at": row["verified_at"],
        "verified_via": row["verified_via"],
        "test_domain": test,
        "txt_name": f"{verify.TXT_LABEL}.{row['name']}",
        "txt_value": verify.expected_record(row["token"]),
    }


def add_domain(conn: sqlite3.Connection, clock: Clock, user, raw: str) -> dict:
    try:
        name = verify.normalize(raw)
    except verify.DomainError as exc:
        raise DomainRefused(422, "invalid_domain", str(exc)) from exc
    row = conn.execute(
        "SELECT * FROM domain WHERE subject_id = ? AND name = ?", (user["id"], name)
    ).fetchone()
    if row is None:
        test = verify.is_test_domain(name)
        now = iso(clock.now())
        did = conn.execute(
            "INSERT INTO domain (subject_id, name, token, verified_at, verified_via, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                user["id"],
                name,
                verify.new_token(),
                now if test else None,
                "test_domain" if test else None,
                now,
            ),
        ).lastrowid
        audit.record(conn, clock, user["email"], "domain_added", domain_id=did, test=test)
        row = conn.execute("SELECT * FROM domain WHERE id = ?", (did,)).fetchone()
    return describe_domain(row)


def _owned(conn: sqlite3.Connection, user, domain_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM domain WHERE id = ? AND subject_id = ?", (domain_id, user["id"])
    ).fetchone()
    if row is None:
        raise DomainRefused(404, "not_found", "No such domain for your account.")
    return row


def verify_domain(
    conn: sqlite3.Connection, clock: Clock, user, domain_id: int, resolver: verify.Resolver
) -> dict:
    row = _owned(conn, user, domain_id)
    if row["verified_via"] == "test_domain":
        return describe_domain(row)
    ok = verify.txt_present(resolver, row["name"], row["token"])
    audit.record(conn, clock, user["email"], "domain_verify_attempt", domain_id=domain_id, ok=ok)
    if not ok:
        raise DomainRefused(
            409,
            "txt_missing",
            f"The TXT record was not found. Add {verify.TXT_LABEL}.{row['name']} with the value "
            f"{verify.expected_record(row['token'])}, wait for DNS to update, and try again.",
        )
    conn.execute(
        "UPDATE domain SET verified_at = ?, verified_via = 'dns_txt' WHERE id = ?",
        (iso(clock.now()), domain_id),
    )
    return describe_domain(_owned(conn, user, domain_id))


def authorize_domain_scan(
    conn: sqlite3.Connection, user, domain_id: int, resolver: verify.Resolver
) -> sqlite3.Row:
    """The gate. Raises DomainRefused unless this user controls the domain right now."""
    if user is None:
        raise DomainRefused(401, "not_verified", "Sign in first.")
    row = _owned(conn, user, domain_id)
    if not row["verified_at"]:
        raise DomainRefused(
            403,
            "domain_not_verified",
            "Prove you control this domain with the DNS TXT record first.",
        )
    if row["verified_via"] == "dns_txt" and not verify.txt_present(
        resolver, row["name"], row["token"]
    ):
        raise DomainRefused(
            403,
            "txt_removed",
            "The verification TXT record is gone, so VanishTrace can no longer "
            "confirm you control this domain. Put it back to scan again.",
        )
    return row


# ---- running a scan -------------------------------------------------------------------------


def mock_findings(domain: str) -> tuple[list[DomainFinding], list[str]]:
    """For reserved test domains: realistic results, no network."""
    f = [
        DomainFinding(
            "crtsh",
            "subdomains",
            "info",
            "4 host names are public in certificate logs",
            "Certificate logs are public by design. Retire names you no longer use.",
            {
                "hosts": [domain, f"www.{domain}", f"mail.{domain}", f"staging.{domain}"],
                "wildcard_certificate": False,
            },
            "2026-11-02",
        ),
        DomainFinding(
            "crtsh",
            "exposed_host",
            "medium",
            f"Internal-looking host in certificate logs: staging.{domain}",
            "Check whether this host should be public; restrict access if not.",
            {"host": f"staging.{domain}"},
            "2026-11-02",
        ),
        DomainFinding(
            "dns",
            "email_auth",
            "medium",
            "No DMARC record",
            "Publish a DMARC record, starting with p=none and reporting.",
            {},
        ),
        DomainFinding(
            "dns",
            "certificates",
            "low",
            "No CAA record",
            "Add CAA records naming the certificate authorities you use.",
            {},
        ),
    ]
    docs, addresses = (
        [
            DomainFinding(
                "documents",
                "document_metadata",
                "medium",
                "2 names found in public document metadata",
                "Remove author fields before publishing documents.",
                {"documents_checked": 3, "names_masked": ["J********h", "P*****a"]},
            )
        ],
        [f"jane.smith@{domain}", f"priya.nair@{domain}", f"info@{domain}"],
    )
    return f + docs, addresses


def run_sources(
    domain: str,
    test: bool,
    resolver: verify.Resolver,
    http: httpx.Client,
    github_token: str | None,
    extra_urls: list[str],
) -> tuple[list[DomainFinding], dict]:
    if test:
        found, addresses = mock_findings(domain)
        return found + sources.email_format(domain, addresses), {"all": "mock (test domain)"}
    found: list[DomainFinding] = []
    status: dict[str, str] = {}
    addresses: list[str] = []
    steps: list[tuple[str, Callable]] = [
        ("certificate_transparency", lambda: sources.certificate_transparency(http, domain)),
        ("dns", lambda: sources.dns_checks(resolver, domain)),
        ("public_documents", lambda: sources.public_documents(http, domain, extra_urls)),
        ("public_code", lambda: sources.public_code(http, domain, github_token)),
    ]
    for name, fn in steps:
        try:
            result = fn()
            if name == "public_documents":
                result, addresses = result
            found += result
            status[name] = f"done ({len(result)})"
        except SourceSkipped as exc:
            status[name] = f"skipped: {exc}"
        except (httpx.HTTPError, ValueError) as exc:
            status[name] = f"error: {type(exc).__name__}"
    fmt = sources.email_format(domain, addresses)
    found += fmt
    status["email_format"] = f"done ({len(fmt)})" if addresses else "skipped: no addresses seen"
    return found, status


class DomainRunner:
    def __init__(
        self,
        db: Database,
        crypto: Crypto,
        clock: Clock,
        resolver: verify.Resolver,
        http_factory: Callable[[], httpx.Client],
        github_token: Callable[[], str | None],
        inline: bool = False,
    ) -> None:
        self.db, self.crypto, self.clock = db, crypto, clock
        self.resolver, self.http_factory, self.github_token = resolver, http_factory, github_token
        self.inline = inline

    def start(self, user, domain_id: int, extra_urls: list[str]) -> int:
        with self.db.transaction() as conn:
            row = authorize_domain_scan(conn, user, domain_id, self.resolver)
            test = row["verified_via"] == "test_domain"
            scan_id = conn.execute(
                "INSERT INTO domain_scan (domain_id, mock, inputs_json, created_at)"
                " VALUES (?, ?, ?, ?)",
                (domain_id, int(test), json.dumps({"urls": extra_urls}), iso(self.clock.now())),
            ).lastrowid
            audit.record(
                conn,
                self.clock,
                user["email"],
                "domain_scan_authorized",
                domain_id=domain_id,
                scan_id=scan_id,
                test=test,
            )
        args = (scan_id, row["name"], test, extra_urls, user["email"])
        if self.inline:
            self._run(*args)
        else:
            threading.Thread(target=self._run, args=args, daemon=True).start()
        return scan_id

    def _run(
        self, scan_id: int, domain: str, test: bool, extra_urls: list[str], actor: str
    ) -> None:
        with self.db.transaction() as conn:
            conn.execute("UPDATE domain_scan SET status = 'running' WHERE id = ?", (scan_id,))
        with self.http_factory() as http:
            found, status = run_sources(
                domain, test, self.resolver, http, None if test else self.github_token(), extra_urls
            )
        now = iso(self.clock.now())
        with self.db.transaction() as conn:
            for f in found:
                conn.execute(
                    "INSERT INTO domain_finding (scan_id, source, category, severity, title,"
                    " detail_enc, fix, evidence_date, found_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        scan_id,
                        f.source,
                        f.category,
                        f.severity,
                        f.title,
                        self.crypto.encrypt(json.dumps(f.detail)),
                        f.fix,
                        f.evidence_date,
                        now,
                    ),
                )
            conn.execute(
                "UPDATE domain_scan SET status = 'done', sources_json = ?,"
                " finished_at = ? WHERE id = ?",
                (json.dumps(status), now, scan_id),
            )
            audit.record(
                conn,
                self.clock,
                actor,
                "domain_scan_finished",
                scan_id=scan_id,
                findings=len(found),
            )


def scan_view(conn: sqlite3.Connection, crypto: Crypto, user, scan_id: int) -> dict:
    row = conn.execute(
        "SELECT s.*, d.name, d.subject_id FROM domain_scan s JOIN domain d ON d.id = s.domain_id"
        " WHERE s.id = ? AND d.subject_id = ?",
        (scan_id, user["id"]),
    ).fetchone()
    if row is None:
        raise DomainRefused(404, "not_found", "No such domain scan.")
    findings = [
        {
            "id": f["id"],
            "source": f["source"],
            "category": f["category"],
            "severity": f["severity"],
            "title": f["title"],
            "fix": f["fix"],
            "detail": json.loads(crypto.decrypt(f["detail_enc"])),
            "evidence_date": f["evidence_date"],
            "found_at": f["found_at"],
        }
        for f in conn.execute("SELECT * FROM domain_finding WHERE scan_id = ?", (scan_id,))
    ]
    findings.sort(key=lambda f: (SEVERITY_ORDER[f["severity"]], f["id"]))
    return {
        "id": row["id"],
        "domain": row["name"],
        "status": row["status"],
        "mock": bool(row["mock"]),
        "created_at": row["created_at"],
        "finished_at": row["finished_at"],
        "sources": json.loads(row["sources_json"]),
        "findings": findings,
        "counts": {s: sum(1 for f in findings if f["severity"] == s) for s in SEVERITY_ORDER},
    }
