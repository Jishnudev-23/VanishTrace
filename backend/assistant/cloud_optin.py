"""Opt-in for the cloud model. Off by default. Turning it on requires acknowledging the
current notice; if the notice text changes, the old acknowledgement no longer counts."""

from __future__ import annotations

import hashlib
import sqlite3

from .. import audit
from ..clock import Clock, iso

NOTICE = (
    "Cloud model (off by default). When you switch it on and choose the cloud for a chat, "
    "each message is sent to Ollama's cloud service at ollama.com, over the internet. What is "
    "sent: your question, the assistant's instructions, and the results of the lookups it "
    "makes: finding types, sources, risk scores and their reasons, statuses and dates. "
    "Before sending, VanishTrace replaces personal details with placeholders such as "
    "[EMAIL_1]: your email addresses, usernames, names, finding values, links, file paths, "
    "phone numbers and IP addresses. Replacement is automatic and can miss something unusual. "
    "Ollama states that it does not use cloud prompts to train models. Nothing is sent unless "
    "you choose the cloud for that chat, and you can switch it off at any time."
)
NOTICE_VERSION = hashlib.sha256(NOTICE.encode()).hexdigest()[:12]


def get(conn: sqlite3.Connection, user) -> dict:
    row = conn.execute(
        "SELECT * FROM assistant_setting WHERE subject_id = ?", (user["id"],)
    ).fetchone()
    enabled = bool(row and row["cloud_enabled"] and row["notice_version"] == NOTICE_VERSION)
    return {
        "enabled": enabled,
        "changed_at": row["changed_at"] if row else None,
        "notice": NOTICE,
        "notice_version": NOTICE_VERSION,
    }


def set_enabled(
    conn: sqlite3.Connection, clock: Clock, user, enabled: bool, acknowledged_version: str | None
) -> dict:
    if enabled and acknowledged_version != NOTICE_VERSION:
        raise PermissionError("Read and acknowledge the current cloud notice first.")
    conn.execute(
        "INSERT INTO assistant_setting (subject_id, cloud_enabled, notice_version, changed_at)"
        " VALUES (?, ?, ?, ?) ON CONFLICT(subject_id) DO UPDATE SET cloud_enabled ="
        " excluded.cloud_enabled, notice_version = excluded.notice_version, changed_at ="
        " excluded.changed_at",
        (user["id"], int(enabled), NOTICE_VERSION if enabled else None, iso(clock.now())),
    )
    audit.record(
        conn,
        clock,
        user["email"],
        "assistant_cloud_setting",
        enabled=enabled,
        notice_version=NOTICE_VERSION if enabled else None,
    )
    return get(conn, user)
