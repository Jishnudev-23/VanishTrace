"""Data broker opt-out tracker. The user adds brokers, files each opt-out on the broker's own
site, and records what happened. VanishTrace ships no list of broker opt-out pages: they
change often and an outdated link would send people to the wrong place. It offers a search
link instead.

Brokers often list people again after removal, so a 'removed' entry gets a re-check date.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from urllib.parse import quote_plus, urlparse

from .. import audit
from ..clock import Clock, iso
from ..crypto import Crypto

STATUSES = ("to_do", "requested", "removed", "refused", "relisted")
FOLLOW_UP_DAYS = {"requested": 45, "removed": 90, "relisted": 0}  # suggestions, not law


class BrokerError(ValueError):
    pass


def clean_url(url: str) -> str:
    url = url.strip()
    if not url:
        return ""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise BrokerError("Use a full web address starting with https://")
    return url[:300]


def search_url(name: str) -> str:
    return "https://duckduckgo.com/?q=" + quote_plus(f"{name} opt out remove my information")


def add(conn: sqlite3.Connection, clock: Clock, user, name: str, url: str) -> int:
    name = name.strip()[:120]
    if not name:
        raise BrokerError("Enter the broker's name.")
    bid = conn.execute(
        "INSERT INTO broker_optout (subject_id, name, url, created_at) VALUES (?, ?, ?, ?)",
        (user["id"], name, clean_url(url), iso(clock.now())),
    ).lastrowid
    audit.record(conn, clock, user["email"], "broker_added", broker_id=bid)
    return bid


def set_status(
    conn: sqlite3.Connection,
    crypto: Crypto,
    clock: Clock,
    user,
    row: sqlite3.Row,
    status: str,
    notes: str | None,
) -> None:
    if status not in STATUSES:
        raise BrokerError("Unknown status.")
    today = clock.now().date()
    requested_at = row["requested_at"]
    if status == "requested" and not requested_at:
        requested_at = today.isoformat()
    if status == "to_do":
        requested_at = None
    days = FOLLOW_UP_DAYS.get(status)
    follow_up = (today + timedelta(days=days)).isoformat() if days is not None else None
    notes_enc = crypto.encrypt(notes.strip()[:2000]) if notes else row["notes_enc"]
    conn.execute(
        "UPDATE broker_optout SET status = ?, requested_at = ?, follow_up_at = ?, notes_enc = ?"
        " WHERE id = ?",
        (status, requested_at, follow_up, notes_enc, row["id"]),
    )
    audit.record(conn, clock, user["email"], "broker_status", broker_id=row["id"], status=status)


def describe(row: sqlite3.Row, crypto: Crypto, today: date) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "url": row["url"],
        "status": row["status"],
        "requested_at": row["requested_at"],
        "follow_up_at": row["follow_up_at"],
        "due": bool(row["follow_up_at"] and date.fromisoformat(row["follow_up_at"]) <= today),
        "notes": crypto.decrypt(row["notes_enc"]) if row["notes_enc"] else "",
        "search_url": search_url(row["name"]),
    }
