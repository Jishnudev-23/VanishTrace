"""Before / after report for one case (an original scan and its re-scans).

Every number and status comes from the database. The wording never claims that data is
gone without a verified status, and the report always lists its own limits.
"""

from __future__ import annotations

import json
import sqlite3

from ..auth import consent as consent_mod
from ..crypto import Crypto

STATUSES = ("found", "pending", "erased", "refused", "cannot_remove")

PENDING_REASON = {
    "account": "Deletion asked for. A re-scan cannot check accounts found in your mailbox; "
    "check by trying to sign in or by the site's confirmation email.",
    "username_account": "Deletion asked for. Run a re-scan to check it.",
    "commit_email": "Deletion asked for. Run a re-scan to check it.",
    "file_metadata": "Not yet checked.",
    "breach": "Breach records are permanent.",
}

LIMITS = [
    "Only the sources VanishTrace checked are covered. Other sites, backups, archives and "
    "copies held by other people are not.",
    "A result not found in a re-scan means the source no longer shows it on that date, not "
    "that every copy is gone.",
    "Breach records are permanent. Changing passwords and turning on two-factor sign-in is "
    "the remedy, not deletion.",
    "Deleted files can often be recovered with forensic tools until the space is overwritten; "
    "on SSDs and flash memory overwriting is unreliable.",
    "Mock findings (dev mode) are left out of every count.",
]


def build(conn: sqlite3.Connection, crypto: Crypto, user, root_id: int) -> dict:
    root = conn.execute(
        "SELECT * FROM scan WHERE id = ? AND requested_by = ?", (root_id, user["id"])
    ).fetchone()
    if root is None or root["rescan_of"]:
        raise LookupError("No such case. Use the original scan's number.")
    scope = consent_mod.Scope.from_json(root["scope_json"])
    rescans = conn.execute(
        "SELECT id, status, created_at, finished_at FROM scan WHERE rescan_of = ? ORDER BY id",
        (root_id,),
    ).fetchall()
    rows = conn.execute(
        "SELECT * FROM finding WHERE scan_id = ? ORDER BY risk DESC, id", (root_id,)
    ).fetchall()
    real = [r for r in rows if not r["is_mock"]]

    def item(r) -> dict:
        return {
            "id": r["id"],
            "source": r["source"],
            "type": r["type"],
            "value": crypto.decrypt(r["value_enc"]),
            "risk": r["risk"],
            "risk_level": r["risk_level"],
            "status": r["status"],
            "returned_at": r["returned_at"],
        }

    before = {
        "total": len(real),
        "levels": {"high": 0, "medium": 0, "low": 0, "none": 0},
        "by_type": {},
    }
    for r in real:
        before["levels"][r["risk_level"] or "none"] += 1
        before["by_type"][r["type"]] = before["by_type"].get(r["type"], 0) + 1

    after = {s: 0 for s in STATUSES}
    for r in real:
        after[r["status"]] += 1
    after["returned"] = sum(1 for r in real if r["returned_at"] and r["status"] == "found")

    erased = []
    for r in real:
        if r["status"] != "erased":
            continue
        act = conn.execute(
            "SELECT status, evidence, verified_at FROM action WHERE finding_id = ? AND"
            " dry_run = 0 AND verified_at IS NOT NULL ORDER BY id DESC LIMIT 1",
            (r["id"],),
        ).fetchone()
        erased.append(
            {
                **item(r),
                "method": act["status"] if act else None,
                "verified_at": act["verified_at"] if act else None,
                "evidence": json.loads(act["evidence"]) if act and act["evidence"] else {},
            }
        )

    pending = [
        {**item(r), "reason": PENDING_REASON.get(r["type"], "")}
        for r in real
        if r["status"] == "pending"
    ]
    cannot = [
        {
            **item(r),
            "reason": {
                "refused": "The organisation refused the request.",
                "cannot_remove": "Marked as not removable.",
            }[r["status"]],
        }
        for r in real
        if r["status"] in ("refused", "cannot_remove")
    ]
    cannot += [
        {**item(r), "reason": "Breach records are permanent; secure the account instead."}
        for r in real
        if r["type"] == "breach" and r["status"] == "found"
    ]
    returned = [item(r) for r in real if r["returned_at"] and r["status"] == "found"]
    still_found = [
        item(r)
        for r in real
        if r["status"] == "found" and r["type"] != "breach" and not r["returned_at"]
    ]

    jobs = conn.execute(
        "SELECT id, kind, status, run_at, summary_json, result_json FROM erase_job"
        " WHERE subject_id = ? AND run_at IS NOT NULL ORDER BY id",
        (user["id"],),
    ).fetchall()
    local = []
    for j in jobs:
        res = json.loads(j["result_json"] or "{}")
        summ = json.loads(j["summary_json"])
        local.append(
            {
                "job_id": j["id"],
                "kind": summ.get("source", j["kind"]),
                "status": j["status"],
                "run_at": j["run_at"],
                "changed": res.get("changed", 0),
                "failed": res.get("failed", 0),
                "remaining": res.get("remaining", res.get("still_has_metadata", 0)),
            }
        )

    reqs = conn.execute(
        "SELECT status, COUNT(*) AS n FROM erasure_request WHERE subject_id = ? GROUP BY status",
        (user["id"],),
    ).fetchall()
    forensic = conn.execute(
        "SELECT id, created_at, method, target_sha256, summary_json FROM"
        " forensic_run WHERE subject_id = ? ORDER BY id DESC",
        (user["id"],),
    ).fetchall()

    consent = None
    if root["consent_id"]:
        c = conn.execute("SELECT * FROM consent WHERE id = ?", (root["consent_id"],)).fetchone()
        consent = {
            "id": c["id"],
            "granted_at": c["granted_at"],
            "expires_at": c["expires_at"],
            "revoked_at": c["revoked_at"],
        }

    return {
        "case": {
            "scan_id": root_id,
            "mode": root["mode"],
            "email": scope.email,
            "usernames": list(scope.usernames),
            "created_at": root["created_at"],
            "consent": consent,
            "rescans": [dict(r) for r in rescans],
            "mock_findings_left_out": len(rows) - len(real),
        },
        "before": before,
        "after": after,
        "erased": erased,
        "pending": pending,
        "cannot_remove": cannot,
        "returned": returned,
        "still_found": still_found,
        "local_erase": local,
        "requests": {r["status"]: r["n"] for r in reqs},
        "forensic": [
            {
                "id": f["id"],
                "created_at": f["created_at"],
                "method": f["method"],
                "target_sha256": f["target_sha256"],
                **json.loads(f["summary_json"]),
            }
            for f in forensic
        ],
        "limits": LIMITS,
    }


def validate_forensic(data: dict) -> dict:
    """Check an imported search_markers result before storing it."""
    if not isinstance(data, dict) or data.get("tool") != "vanishtrace-search-markers":
        raise ValueError("Not a VanishTrace search_markers result file.")
    markers = data.get("markers")
    if not isinstance(markers, list) or not markers:
        raise ValueError("The file has no markers.")
    clean = []
    for m in markers[:100]:
        if not isinstance(m, dict) or not str(m.get("id", "")).startswith("VTMARK-"):
            raise ValueError("A marker entry is not valid.")
        clean.append(
            {
                "id": str(m["id"])[:40],
                "label": str(m.get("label", ""))[:80],
                "erase_with": str(m.get("erase_with", ""))[:120],
                "found": bool(m.get("found")),
                "hits": len(m.get("hits") or []),
            }
        )
    sha = data.get("target_sha256")
    if sha is not None and (not isinstance(sha, str) or len(sha) != 64):
        raise ValueError("target_sha256 is not a SHA-256 hash.")
    return {
        "method": str(data.get("method", ""))[:40],
        "target_sha256": sha,
        "searched_at": str(data.get("searched_at", ""))[:40],
        "markers": clean,
        "found": sum(1 for m in clean if m["found"]),
        "total": len(clean),
    }
