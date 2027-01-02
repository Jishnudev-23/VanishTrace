"""Build the report snapshot: every number and status comes from the database.

The snapshot is stored once (encrypted) and both the simple and the technical version, in
HTML and PDF, are rendered from it, so they cannot disagree. Personal identifiers are masked;
site and breach names stay readable because the user needs them to act.
"""

from __future__ import annotations

import importlib.metadata
import json
import platform
import sqlite3
from datetime import date, timedelta
from typing import Any

from .. import __version__
from ..auth import consent as consent_mod
from ..clock import Clock, iso
from ..crypto import Crypto
from ..verify import report as verify_report

STATUS_WORDS = {
    "found": "found",
    "pending": "pending",
    "erased": "erased",
    "refused": "refused",
    "cannot_remove": "cannot remove",
}
LEVEL_WHY = {
    "high": "High risk: sensitive data or many links to other findings. Deal with it first.",
    "medium": "Medium risk: worth removing or securing soon.",
    "low": "Low risk: little exposure, but still part of your footprint.",
    None: "Not scored.",
}
TYPE_LABEL = {
    "breach": "Data breach",
    "account": "Account found in your mailbox",
    "username_account": "Profile with your username",
    "commit_email": "Email visible in public code",
    "file_metadata": "Personal details inside a file",
}
RESCAN_AFTER_DAYS = 30
VERSION_PACKAGES = ("fastapi", "cryptography", "pillow", "pypdf", "reportlab", "httpx")


# ---- masking ------------------------------------------------------------------------------


def mask_text(text: str) -> str:
    text = str(text or "")
    if len(text) <= 2:
        return "*" * len(text)
    if len(text) <= 4:
        return text[0] + "*" * (len(text) - 1)
    return text[0] + "*" * (len(text) - 2) + text[-1]


def mask_email(email: str) -> str:
    if "@" not in str(email):
        return mask_text(email)
    local, domain = str(email).split("@", 1)
    host, _, tld = domain.rpartition(".")
    return f"{mask_text(local)}@{mask_text(host or domain)}{'.' + tld if host else ''}"


def mask_finding_value(type_: str, value: str, detail: dict) -> str:
    """What a report may show of a finding's value."""
    if type_ in ("breach", "account"):
        return value  # a breach or site name, needed to act
    if type_ == "username_account":
        site = detail.get("site") or value.split(":", 1)[0]
        return f"{site}: {mask_text(detail.get('username', ''))}"
    if type_ == "commit_email":
        owner, _, repo = value.partition("/")
        return f"{mask_text(owner)}/{repo}" if repo else mask_text(value)
    if type_ == "file_metadata":
        name = value.split(":", 1)[0]
        ext = name.rsplit(".", 1)[-1] if "." in name else ""
        fields = value.split(":", 1)[1].strip() if ":" in value else ""
        return f"{mask_text(name.rsplit('.', 1)[0])}.{ext}: {fields}".strip()
    return mask_text(value)


# ---- helpers ------------------------------------------------------------------------------


def tool_versions() -> dict[str, str]:
    out = {
        "vanishtrace": __version__,
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
    }
    for pkg in (*VERSION_PACKAGES, "maigret"):
        try:
            out[pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            out[pkg] = "not installed"
    return out


def _latest_action(conn: sqlite3.Connection, finding_id: int) -> dict | None:
    row = conn.execute(
        "SELECT erase_type, status, evidence, verified_at, date FROM action WHERE finding_id = ?"
        " AND dry_run = 0 ORDER BY id DESC LIMIT 1",
        (finding_id,),
    ).fetchone()
    if row is None:
        return None
    evidence = json.loads(row["evidence"]) if row["evidence"] else {}
    return {
        "erase_type": row["erase_type"],
        "method": row["status"].replace("_", " "),
        "verified_at": row["verified_at"],
        "date": row["date"],
        "evidence": {
            k: v
            for k, v in evidence.items()
            if k
            in (
                "check",
                "source",
                "rescan_id",
                "job_id",
                "request_id",
                "why",
                "verified",
                "remaining_fields",
            )
        },
    }


def _next_steps(findings: list[dict], requests: list[dict], last_scan: date) -> dict:
    simple, technical = [], []
    pending = [f for f in findings if f["status"] == "pending"]
    breaches = [f for f in findings if f["type"] == "breach" and f["status"] == "found"]
    unconfirmed = [f for f in findings if f["confirmation"] == "unconfirmed"]
    returned = [f for f in findings if f["returned"]]
    files = [f for f in findings if f["type"] == "file_metadata" and f["status"] == "found"]
    high = [f for f in findings if f["level"] == "high" and f["status"] == "found"]
    rescan = last_scan + timedelta(days=RESCAN_AFTER_DAYS)

    if high:
        simple.append(
            "Deal with the high-risk items first: " + ", ".join(f["ref"] for f in high) + "."
        )
    if breaches:
        simple.append("Change the passwords used on breached sites and turn on two-step sign-in.")
        technical.append(
            "Breaches (" + ", ".join(f["ref"] for f in breaches) + "): rotate "
            "credentials, enable 2FA/passkeys; records are permanent."
        )
    if files:
        simple.append("Remove personal details from your files (Erase > Remove file metadata).")
        technical.append("Strip metadata: " + ", ".join(f["ref"] for f in files) + ".")
    if unconfirmed:
        simple.append("Mark username matches as yours or not yours.")
        technical.append("Confirm or reject: " + ", ".join(f["ref"] for f in unconfirmed) + ".")
    if pending:
        simple.append("Finish the deletions you started, then re-scan to check them.")
        technical.append(
            "Pending deletion (verify by re-scan or sign-in check): "
            + ", ".join(f["ref"] for f in pending)
            + "."
        )
    if returned:
        simple.append("Some items came back after being erased: look at them again.")
        technical.append("Returned after erasure: " + ", ".join(f["ref"] for f in returned) + ".")
    for r in requests:
        if r["status"] == "sent" and r["due_at"]:
            technical.append(
                f"Erasure request to {r['organisation']} ({r['law'].upper()}): "
                f"reply due {r['due_at']}."
            )
    simple.append(f"Run a re-scan around {rescan:%d %B %Y}.")
    technical.append(
        f"Re-scan schedule: next re-scan on or after {rescan.isoformat()} "
        f"({RESCAN_AFTER_DAYS} days after the last scan)."
    )
    return {"simple": simple, "technical": technical, "rescan_due": rescan.isoformat()}


# ---- snapshot -----------------------------------------------------------------------------


def build(
    conn: sqlite3.Connection, crypto: Crypto, clock: Clock, user, root_id: int, kind: str
) -> dict[str, Any]:
    if kind not in ("trace", "erase"):
        raise ValueError("kind must be trace or erase")
    base = verify_report.build(conn, crypto, user, root_id)  # raises LookupError
    root = conn.execute("SELECT * FROM scan WHERE id = ?", (root_id,)).fetchone()
    scope = consent_mod.Scope.from_json(root["scope_json"])
    rows = conn.execute(
        "SELECT * FROM finding WHERE scan_id = ? AND is_mock = 0 ORDER BY risk DESC, id", (root_id,)
    ).fetchall()

    findings = []
    for r in rows:
        if r["type"] == "note":
            continue
        value = crypto.decrypt(r["value_enc"])
        detail = json.loads(crypto.decrypt(r["detail_enc"])) if r["detail_enc"] else {}
        reasons = json.loads(crypto.decrypt(r["risk_factors_enc"])) if r["risk_factors_enc"] else []
        action = _latest_action(conn, r["id"])
        findings.append(
            {
                "ref": f"F{r['id']}",
                "id": r["id"],
                "source": r["source"],
                "type": r["type"],
                "label": TYPE_LABEL.get(r["type"], r["type"]),
                "value": mask_finding_value(r["type"], value, detail),
                "confidence": r["confidence"],
                "risk": None if r["risk"] is None else int(r["risk"]),
                "level": r["risk_level"],
                "why": LEVEL_WHY.get(r["risk_level"], LEVEL_WHY[None]),
                "status": r["status"],
                "status_word": STATUS_WORDS[r["status"]],
                "confirmation": r["confirmation"],
                "evidence_date": r["evidence_date"],
                "found_at": r["found_at"],
                "returned": bool(r["returned_at"]),
                "reasons": [
                    {"factor": x["factor"], "points": x["points"], "reason": x["reason"]}
                    for x in reasons
                ],
                "action": action,
            }
        )

    levels = {"high": 0, "medium": 0, "low": 0, "none": 0}
    statuses = {k: 0 for k in STATUS_WORDS}
    for f in findings:
        levels[f["level"] or "none"] += 1
        statuses[f["status"]] += 1

    reqs = conn.execute(
        "SELECT organisation, law, status, sent_at, due_at FROM erasure_request"
        " WHERE subject_id = ? ORDER BY id",
        (user["id"],),
    ).fetchall()
    requests = [dict(r) for r in reqs]
    consent = None
    if root["consent_id"]:
        c = conn.execute("SELECT * FROM consent WHERE id = ?", (root["consent_id"],)).fetchone()
        consent = {
            "id": c["id"],
            "requested_at": c["created_at"],
            "granted_at": c["granted_at"],
            "expires_at": c["expires_at"],
            "revoked_at": c["revoked_at"],
            "status": consent_mod.status(c, clock),
            "target": mask_email(scope.email),
        }
    last_scan = (
        base["case"]["rescans"][-1]["created_at"] if base["case"]["rescans"] else root["created_at"]
    )

    return {
        "kind": kind,
        "generated_at": iso(clock.now()),
        "case": {
            "scan_id": root_id,
            "mode": root["mode"],
            "email": mask_email(scope.email),
            "usernames": [mask_text(u) for u in scope.usernames],
            "created_at": root["created_at"],
            "finished_at": root["finished_at"],
            "rescans": base["case"]["rescans"],
            "consent": consent,
            "mock_left_out": base["case"]["mock_findings_left_out"],
        },
        "tool_versions": tool_versions(),
        "counts": {
            "total": len(findings),
            "levels": levels,
            "statuses": statuses,
            "returned": sum(1 for f in findings if f["returned"]),
        },
        "findings": findings,
        "erase": {
            "jobs": base["local_erase"],
            "requests": requests,
            "failed_jobs": sum(1 for j in base["local_erase"] if j["status"] != "done"),
        },
        "forensics": base["forensic"],
        "next_steps": _next_steps(findings, requests, date.fromisoformat(last_scan[:10])),
        "limits": base["limits"],
        "explanation_ai": None,
        "explanation_note": None,
    }
