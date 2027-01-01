"""Append-only audit log with a hash chain.

The database refuses UPDATE and DELETE on audit_log. The hash chain also makes an edit made
outside the app (for example with a SQLite editor after dropping the triggers) detectable.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any

from .clock import Clock, iso

GENESIS = "0" * 64


def _entry_hash(prev_hash: str, ts: str, actor: str, event: str, detail: str) -> str:
    payload = json.dumps([prev_hash, ts, actor, event, detail], separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def record(conn: sqlite3.Connection, clock: Clock, actor: str, event: str, **detail: Any) -> None:
    """Append one entry. Never put secrets (codes, tokens, keys) in detail."""
    row = conn.execute("SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    prev_hash = row["hash"] if row else GENESIS
    ts = iso(clock.now())
    detail_json = json.dumps(detail, sort_keys=True, separators=(",", ":"))
    entry_hash = _entry_hash(prev_hash, ts, actor, event, detail_json)
    conn.execute(
        "INSERT INTO audit_log (ts, actor, event, detail, prev_hash, hash)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (ts, actor, event, detail_json, prev_hash, entry_hash),
    )


def verify_chain(conn: sqlite3.Connection) -> tuple[bool, int | None]:
    """Return (ok, id of the first bad entry)."""
    prev_hash = GENESIS
    for row in conn.execute("SELECT * FROM audit_log ORDER BY id"):
        expected = _entry_hash(prev_hash, row["ts"], row["actor"], row["event"], row["detail"])
        if row["prev_hash"] != prev_hash or row["hash"] != expected:
            return False, row["id"]
        prev_hash = row["hash"]
    return True, None


def entries(conn: sqlite3.Connection, limit: int = 200) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, ts, actor, event, detail FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [{**dict(r), "detail": json.loads(r["detail"])} for r in rows]
