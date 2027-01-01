"""One-time email codes. Only a keyed hash of each code is stored."""

from __future__ import annotations

import sqlite3
from datetime import timedelta

from email_validator import EmailNotValidError, validate_email

from ..clock import Clock, iso, parse
from ..config import (
    OTP_MAX_ATTEMPTS,
    OTP_MAX_REQUESTS_PER_WINDOW,
    OTP_REQUEST_WINDOW_SECONDS,
    OTP_TTL_SECONDS,
)
from ..crypto import Crypto, new_otp_code


class InvalidEmail(ValueError):
    pass


class TooManyRequests(RuntimeError):
    pass


# Results of check(); only OK means the code was accepted.
OK = "ok"
NO_CODE = "no_code"
EXPIRED = "expired"
LOCKED = "locked"
WRONG = "wrong_code"


def normalize_email(email: str) -> str:
    try:
        result = validate_email(email.strip(), check_deliverability=False)
    except EmailNotValidError as exc:
        raise InvalidEmail(str(exc)) from exc
    return result.normalized.lower()


def _material(purpose: str, ref_id: int | None, email: str, code: str) -> str:
    return f"{purpose}|{ref_id or 0}|{email}|{code}"


def _ref_clause(ref_id: int | None) -> tuple[str, tuple]:
    return ("ref_id IS NULL", ()) if ref_id is None else ("ref_id = ?", (ref_id,))


def issue(
    conn: sqlite3.Connection,
    crypto: Crypto,
    clock: Clock,
    email: str,
    purpose: str,
    ref_id: int | None = None,
) -> str:
    """Create a new code, replacing any unused one. Returns the plain code to email."""
    now = clock.now()
    window_start = iso(now - timedelta(seconds=OTP_REQUEST_WINDOW_SECONDS))
    ref_sql, ref_args = _ref_clause(ref_id)
    recent = conn.execute(
        f"SELECT COUNT(*) FROM otp WHERE email = ? AND purpose = ? AND {ref_sql}"  # noqa: S608
        " AND created_at >= ?",
        (email, purpose, *ref_args, window_start),
    ).fetchone()[0]
    if recent >= OTP_MAX_REQUESTS_PER_WINDOW:
        raise TooManyRequests("Too many codes requested. Wait 15 minutes and try again.")
    conn.execute(
        f"UPDATE otp SET used_at = ? WHERE email = ? AND purpose = ? AND {ref_sql}"  # noqa: S608
        " AND used_at IS NULL",
        (iso(now), email, purpose, *ref_args),
    )
    code = new_otp_code()
    conn.execute(
        "INSERT INTO otp (email, purpose, ref_id, code_hash, created_at, expires_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (
            email,
            purpose,
            ref_id,
            crypto.mac(_material(purpose, ref_id, email, code)),
            iso(now),
            iso(now + timedelta(seconds=OTP_TTL_SECONDS)),
        ),
    )
    return code


def check(
    conn: sqlite3.Connection,
    crypto: Crypto,
    clock: Clock,
    email: str,
    purpose: str,
    code: str,
    ref_id: int | None = None,
) -> str:
    """Check a code. Failed attempts are counted, so commit even when the result is not OK."""
    now = clock.now()
    ref_sql, ref_args = _ref_clause(ref_id)
    row = conn.execute(
        f"SELECT * FROM otp WHERE email = ? AND purpose = ? AND {ref_sql}"  # noqa: S608
        " AND used_at IS NULL ORDER BY id DESC LIMIT 1",
        (email, purpose, *ref_args),
    ).fetchone()
    if row is None:
        return NO_CODE
    if parse(row["expires_at"]) <= now:
        return EXPIRED
    if row["attempts"] >= OTP_MAX_ATTEMPTS:
        return LOCKED
    if not crypto.mac_matches(_material(purpose, ref_id, email, code.strip()), row["code_hash"]):
        conn.execute("UPDATE otp SET attempts = attempts + 1 WHERE id = ?", (row["id"],))
        return LOCKED if row["attempts"] + 1 >= OTP_MAX_ATTEMPTS else WRONG
    conn.execute("UPDATE otp SET used_at = ? WHERE id = ?", (iso(now), row["id"]))
    return OK
