"""Compare a re-scan with the original scan and update statuses only on evidence.

Rules (never mark erased unless checked; never claim zero trace):
- Username accounts and commit emails: if the finding was 'pending' (the user asked for
  deletion) and the same source ran cleanly with real data (not mock) and did not find it
  again, it becomes 'erased' with a verified action recording the evidence. If it is found
  again it stays 'pending' and is listed as still found.
- File metadata: the file itself is read again. If an 'erased' file has personal metadata
  again, it is flagged as returned.
- Anything 'erased' that the re-scan finds again goes back to 'found' with returned_at set.
- Inbox accounts cannot be checked this way (old emails stay in the export): unchanged.
- Breach records are permanent: never erased, reported as 'cannot be removed'.
- A finding that disappears without a deletion request is reported, not marked erased.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .. import audit
from ..clock import Clock, iso
from ..crypto import Crypto
from ..db import Database
from ..erase import metadata_strip

RESCAN_TYPES = {"username_account", "commit_email"}


def match_key(source: str, type_: str, value: str, detail: dict) -> str | None:
    """A stable identity for a finding across scans."""
    if type_ == "breach":
        return f"breach|{(detail.get('name') or value).lower()}"
    if type_ == "account":
        return f"account|{value.lower()}"
    if type_ == "username_account":
        site = (detail.get("site") or source).lower()
        return f"user|{source}|{site}|{str(detail.get('username', '')).lower()}"
    if type_ == "commit_email":
        return f"commit|{value.lower()}"
    if type_ == "file_metadata":
        return f"file|{str(detail.get('path', '')).lower()}"
    return None


def _load(conn: sqlite3.Connection, crypto: Crypto, scan_id: int) -> list[dict]:
    rows = conn.execute("SELECT * FROM finding WHERE scan_id = ?", (scan_id,)).fetchall()
    out = []
    for r in rows:
        value = crypto.decrypt(r["value_enc"])
        detail = json.loads(crypto.decrypt(r["detail_enc"])) if r["detail_enc"] else {}
        out.append(
            {
                "row": r,
                "value": value,
                "detail": detail,
                "key": match_key(r["source"], r["type"], value, detail),
            }
        )
    return out


def _clean_sources(conn: sqlite3.Connection, scan_id: int) -> set[str]:
    """Sources that ran to completion with real (non-mock) data in this scan."""
    rows = conn.execute(
        "SELECT source FROM scan_source WHERE scan_id = ? AND status = 'done' AND mock = 0",
        (scan_id,),
    ).fetchall()
    return {r["source"] for r in rows}


def _erase_type(conn: sqlite3.Connection, finding_id: int) -> str:
    row = conn.execute(
        "SELECT erase_type FROM action WHERE finding_id = ? AND dry_run = 0 ORDER BY id DESC",
        (finding_id,),
    ).fetchone()
    return row["erase_type"] if row else "vanish"


def verify_rescan(db: Database, crypto: Crypto, clock: Clock, rescan_id: int, actor: str) -> dict:
    now = iso(clock.now())
    with db.transaction() as conn:
        rescan = conn.execute("SELECT * FROM scan WHERE id = ?", (rescan_id,)).fetchone()
        base_id = rescan["rescan_of"]
        base = _load(conn, crypto, base_id)
        new = _load(conn, crypto, rescan_id)
        seen = {f["key"] for f in new if f["key"] and not f["row"]["is_mock"]}
        clean = _clean_sources(conn, rescan_id)

        details: dict[str, list] = {
            k: []
            for k in (
                "verified_erased",
                "still_found",
                "returned",
                "gone_without_request",
                "not_checkable",
                "permanent",
                "unchanged",
            )
        }

        for f in base:
            r = f["row"]
            label = f"{r['source']}: {f['value']}"
            if r["is_mock"] or f["key"] is None:
                continue
            status = r["status"]

            if r["type"] == "breach":
                details["permanent"].append(label)
                continue
            if r["type"] == "account":
                if status == "pending":
                    details["not_checkable"].append(label)
                continue

            if r["type"] == "file_metadata":
                path = Path(f["detail"].get("path", ""))
                try:
                    left = metadata_strip.read_personal(path) if path.is_file() else {}
                except Exception:  # noqa: BLE001 - unreadable counts as unknown
                    details["unchanged"].append(label)
                    continue
                if left and status == "erased":
                    _mark_returned(conn, clock, r["id"], now, "metadata found again in the file")
                    details["returned"].append(label)
                continue

            # username_account / commit_email
            found_again = f["key"] in seen
            source_ok = r["source"] in clean
            if status == "erased" and found_again:
                _mark_returned(conn, clock, r["id"], now, f"found again by {r['source']}")
                details["returned"].append(label)
            elif status == "pending" and found_again:
                details["still_found"].append(label)
            elif status == "pending" and not found_again and source_ok:
                conn.execute(
                    "INSERT INTO action (finding_id, erase_type, status, dry_run, evidence,"
                    " verified_at, date) VALUES (?, ?, 'verified_by_rescan', 0, ?, ?, ?)",
                    (
                        r["id"],
                        _erase_type(conn, r["id"]),
                        json.dumps(
                            {
                                "rescan_id": rescan_id,
                                "source": r["source"],
                                "check": "not found again; source completed with real data",
                            }
                        ),
                        now,
                        now,
                    ),
                )
                conn.execute("UPDATE finding SET status = 'erased' WHERE id = ?", (r["id"],))
                details["verified_erased"].append(label)
            elif status == "found" and not found_again and source_ok:
                details["gone_without_request"].append(label)
            else:
                details["unchanged"].append(label)

        summary = {k: len(v) for k, v in details.items()}
        summary["new"] = sum(
            1
            for f in new
            if f["key"] and f["key"] not in {b["key"] for b in base} and not f["row"]["is_mock"]
        )
        summary["sources_checked"] = sorted(clean)
        conn.execute(
            "INSERT INTO verification (scan_id, base_scan_id, created_at, summary_json,"
            " details_enc) VALUES (?, ?, ?, ?, ?)",
            (rescan_id, base_id, now, json.dumps(summary), crypto.encrypt(json.dumps(details))),
        )
        audit.record(
            conn,
            clock,
            actor,
            "rescan_verified",
            scan_id=rescan_id,
            base_scan_id=base_id,
            **{k: v for k, v in summary.items() if isinstance(v, int)},
        )
    return summary


def _mark_returned(
    conn: sqlite3.Connection, clock: Clock, finding_id: int, now: str, why: str
) -> None:
    conn.execute(
        "UPDATE finding SET status = 'found', returned_at = ? WHERE id = ?", (now, finding_id)
    )
    conn.execute(
        "INSERT INTO action (finding_id, erase_type, status, dry_run, evidence, date)"
        " VALUES (?, ?, 'returned', 0, ?, ?)",
        (finding_id, _erase_type(conn, finding_id), json.dumps({"why": why}), now),
    )
