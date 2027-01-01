"""The scan gate. Every scan, from the API or any later caller, must pass authorize_scan.

Rules (VANISHTRACE_PLAN.md, safety rules 1 and 2):
- The user must be a verified self subject (email OTP).
- Self mode: only the user's own verified email.
- Target mode: an active consent that this user requested, not expired or revoked, and only
  the email and usernames listed in that consent. No mailbox or file inputs.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from ..clock import Clock
from . import consent as consent_mod
from .consent import Scope


class ScanRejected(Exception):
    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


@dataclass(frozen=True)
class ScanRequest:
    mode: str  # 'self' or 'target'
    email: str | None = None
    usernames: tuple[str, ...] = ()
    consent_id: int | None = None
    has_local_inputs: bool = False  # .mbox or files: self mode only


@dataclass(frozen=True)
class AuthorizedScan:
    mode: str
    subject_id: int
    consent_id: int | None
    scope: Scope
    dev_verified: bool


def authorize_scan(
    conn: sqlite3.Connection, clock: Clock, user: sqlite3.Row | None, req: ScanRequest
) -> AuthorizedScan:
    if user is None or user["kind"] != "self" or not user["verified_at"]:
        raise ScanRejected("not_verified", "Verify your email before running a scan.")

    # Re-read the user from the database so a stale row cannot carry old verification.
    fresh = conn.execute("SELECT * FROM subject WHERE id = ?", (user["id"],)).fetchone()
    if fresh is None or fresh["kind"] != "self" or not fresh["verified_at"]:
        raise ScanRejected("not_verified", "Verify your email before running a scan.")

    names = consent_mod.clean_usernames(list(req.usernames))

    if req.mode == "self":
        if req.consent_id is not None:
            raise ScanRejected("bad_request", "A self scan does not use a consent.")
        if req.email is not None and req.email != fresh["email"]:
            raise ScanRejected(
                "not_your_email",
                "A self scan covers only your own verified email. Use target mode with "
                "consent for anyone else.",
            )
        return AuthorizedScan(
            "self",
            fresh["id"],
            None,
            Scope(fresh["email"], names),
            fresh["verified_via"] == "dev_outbox",
        )

    if req.mode != "target":
        raise ScanRejected("bad_request", "Mode must be 'self' or 'target'.")
    if req.has_local_inputs:
        raise ScanRejected(
            "self_only_source",
            "Inbox discovery and file metadata work only on your own data, in self mode.",
        )
    if req.consent_id is None:
        raise ScanRejected("consent_required", "A target scan needs the target's consent.")

    row = consent_mod.get_owned(conn, req.consent_id, fresh["id"])
    if row is None:
        raise ScanRejected("consent_not_found", "No such consent for your account.")
    state = consent_mod.status(row, clock)
    if state == consent_mod.PENDING:
        raise ScanRejected("consent_not_granted", "The target has not confirmed consent yet.")
    if state == consent_mod.REVOKED:
        raise ScanRejected("consent_revoked", "This consent was revoked.")
    if state == consent_mod.EXPIRED:
        raise ScanRejected("consent_expired", "This consent has expired. Ask for a new one.")

    scope = Scope.from_json(row["scope_json"])
    if req.email is not None and req.email != scope.email:
        raise ScanRejected("out_of_scope_email", "That email is not in the consent.")
    allowed = {n.lower() for n in scope.usernames}
    extra = [n for n in names if n.lower() not in allowed]
    if extra:
        raise ScanRejected(
            "out_of_scope_username",
            f"Not in the consent: {', '.join(extra)}. Ask the target for a new consent.",
        )
    return AuthorizedScan(
        "target",
        row["subject_id"],
        row["id"],
        Scope(scope.email, names or scope.usernames),
        bool(row["dev_outbox"]),
    )
