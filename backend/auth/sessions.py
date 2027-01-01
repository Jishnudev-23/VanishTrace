"""Login sessions. The cookie holds a random token; only its keyed hash is stored."""

from __future__ import annotations

import sqlite3
from datetime import timedelta

from ..clock import Clock, iso, parse
from ..config import SESSION_TTL_SECONDS
from ..crypto import Crypto, new_token


def create(conn: sqlite3.Connection, crypto: Crypto, clock: Clock, subject_id: int) -> str:
    token = new_token()
    now = clock.now()
    conn.execute(
        "INSERT INTO session (token_hash, subject_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (
            crypto.mac(token),
            subject_id,
            iso(now),
            iso(now + timedelta(seconds=SESSION_TTL_SECONDS)),
        ),
    )
    return token


def lookup(
    conn: sqlite3.Connection, crypto: Crypto, clock: Clock, token: str | None
) -> sqlite3.Row | None:
    """Return the verified self subject for a token, or None."""
    if not token:
        return None
    row = conn.execute(
        "SELECT s.expires_at, subj.* FROM session s JOIN subject subj ON subj.id = s.subject_id"
        " WHERE s.token_hash = ?",
        (crypto.mac(token),),
    ).fetchone()
    if row is None or parse(row["expires_at"]) <= clock.now():
        return None
    if row["kind"] != "self" or row["verified_at"] is None:
        return None
    return row


def delete(conn: sqlite3.Connection, crypto: Crypto, token: str | None) -> None:
    if token:
        conn.execute("DELETE FROM session WHERE token_hash = ?", (crypto.mac(token),))
