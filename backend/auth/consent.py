"""Target consent.

The user names a target email and the usernames to check. VanishTrace emails the target a
code and a plain-English list of exactly what will be scanned. Consent is granted when that
code is entered, and it expires after 7 days. The scope cannot be changed afterwards: a
different scope needs a new consent.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import timedelta

from ..clock import Clock, iso, parse
from ..config import CONSENT_TTL_SECONDS

USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
MAX_USERNAMES = 20

PENDING = "pending"
ACTIVE = "active"
EXPIRED = "expired"
REVOKED = "revoked"


class InvalidScope(ValueError):
    pass


@dataclass(frozen=True)
class Scope:
    email: str
    usernames: tuple[str, ...]

    def to_json(self) -> str:
        return json.dumps({"email": self.email, "usernames": list(self.usernames)})

    @staticmethod
    def from_json(text: str) -> Scope:
        data = json.loads(text)
        return Scope(data["email"], tuple(data["usernames"]))


def clean_usernames(usernames: list[str]) -> tuple[str, ...]:
    seen: dict[str, str] = {}
    for raw in usernames:
        name = raw.strip().lstrip("@")
        if not name:
            continue
        if not USERNAME_RE.match(name):
            raise InvalidScope(
                f"Username {raw!r} is not valid. Use letters, digits, dot, dash or underscore."
            )
        seen.setdefault(name.lower(), name)
    if len(seen) > MAX_USERNAMES:
        raise InvalidScope(f"At most {MAX_USERNAMES} usernames per consent.")
    return tuple(seen.values())


def scope_text(scope: Scope, requester_email: str) -> str:
    """The plain-English description emailed to the target. It is also stored as the record."""
    lines = [
        f"{requester_email} asked VanishTrace to look for your public digital footprint.",
        "",
        "If you agree, VanishTrace will check only:",
        f"  - the email address {scope.email}: public breach lists and public code commits",
    ]
    if scope.usernames:
        lines.append("  - these usernames on public websites:")
        lines += [f"      {name}" for name in scope.usernames]
    else:
        lines.append("  - no usernames")
    lines += [
        "",
        "VanishTrace will not: search by your face, track your location, access your devices "
        "or accounts, show any leaked passwords, or delete anything of yours.",
        "",
        "Your consent lasts 7 days from when the code is entered. After that, scans stop.",
        "The results are shown to the person who asked. You can ask them for a copy.",
        "",
        "If you agree, give the code below to the person who asked. If you do not agree, "
        "do nothing and the request will lapse.",
    ]
    return "\n".join(lines)


def status(row: sqlite3.Row, clock: Clock) -> str:
    if row["revoked_at"]:
        return REVOKED
    if not row["granted_at"]:
        return PENDING
    if parse(row["expires_at"]) <= clock.now():
        return EXPIRED
    return ACTIVE


def create_request(
    conn: sqlite3.Connection,
    clock: Clock,
    owner: sqlite3.Row,
    target_email: str,
    usernames: list[str],
    dev_outbox: bool,
) -> tuple[int, Scope, str]:
    """Create a pending consent. Returns (consent id, scope, scope text)."""
    if target_email == owner["email"]:
        raise InvalidScope("That is your own email. Use a self scan instead.")
    scope = Scope(target_email, clean_usernames(usernames))
    now = iso(clock.now())
    target = conn.execute(
        "SELECT id FROM subject WHERE kind = 'target' AND email = ? AND owner_id = ?",
        (target_email, owner["id"]),
    ).fetchone()
    if target is None:
        target_id = conn.execute(
            "INSERT INTO subject (kind, email, owner_id, created_at) VALUES ('target', ?, ?, ?)",
            (target_email, owner["id"], now),
        ).lastrowid
    else:
        target_id = target["id"]
    text = scope_text(scope, owner["email"])
    consent_id = conn.execute(
        "INSERT INTO consent (subject_id, requested_by, scope_json, scope_text, created_at,"
        " dev_outbox) VALUES (?, ?, ?, ?, ?, ?)",
        (target_id, owner["id"], scope.to_json(), text, now, int(dev_outbox)),
    ).lastrowid
    return consent_id, scope, text


def grant(conn: sqlite3.Connection, clock: Clock, consent: sqlite3.Row, via: str) -> None:
    now = clock.now()
    conn.execute(
        "UPDATE consent SET granted_at = ?, expires_at = ? WHERE id = ?",
        (iso(now), iso(now + timedelta(seconds=CONSENT_TTL_SECONDS)), consent["id"]),
    )
    conn.execute(
        "UPDATE subject SET verified_at = ?, verified_via = ? WHERE id = ?",
        (iso(now), via, consent["subject_id"]),
    )


def revoke(conn: sqlite3.Connection, clock: Clock, consent_id: int) -> None:
    conn.execute(
        "UPDATE consent SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
        (iso(clock.now()), consent_id),
    )


def get_owned(conn: sqlite3.Connection, consent_id: int, owner_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM consent WHERE id = ? AND requested_by = ?", (consent_id, owner_id)
    ).fetchone()


def describe(row: sqlite3.Row, clock: Clock) -> dict:
    scope = Scope.from_json(row["scope_json"])
    return {
        "id": row["id"],
        "email": scope.email,
        "usernames": list(scope.usernames),
        "status": status(row, clock),
        "created_at": row["created_at"],
        "granted_at": row["granted_at"],
        "expires_at": row["expires_at"],
        "revoked_at": row["revoked_at"],
        "dev_outbox": bool(row["dev_outbox"]),
        "scope_text": row["scope_text"],
    }
