"""Checklists and guides. VanishTrace does not act on websites itself; it tracks the steps the
user takes. Ticking every account-deletion step marks the finding 'pending' (deletion asked
for), never 'erased': only a later re-scan can show that an account is really gone.

Google links were checked on 2027-01-01 against Google's own help pages:
- Results about you: support.google.com/websearch/answer/12719076
- Refresh outdated content: support.google.com/websearch/answer/6349986
"""

from __future__ import annotations

import json
import sqlite3
from urllib.parse import quote_plus

from .. import audit
from ..clock import Clock, iso

ACCOUNT_STEPS = [
    (
        "recover",
        "Recover access",
        "Sign in. If you cannot, use the site's password reset with the email that was found.",
    ),
    (
        "download",
        "Download your data (optional)",
        "Most sites offer a data export in account or privacy settings. Keep it somewhere safe.",
    ),
    (
        "remove_content",
        "Remove content",
        "Delete posts, photos, comments and profile details you do not want kept, in case the "
        "site keeps content after the account is closed.",
    ),
    (
        "delete",
        "Delete the account",
        "Use the site's delete or close account option, usually under settings, privacy or "
        "security. Deactivating is not deleting.",
    ),
    (
        "confirm",
        "Confirm the deletion",
        "Follow any confirmation email, and note the date: some sites wait 14 to 30 days.",
    ),
]
REQUIRED_STEPS = {"recover", "remove_content", "delete", "confirm"}

GOOGLE_GUIDES = [
    {
        "id": "results_about_you",
        "title": "Google: Results about you",
        "when": "Search results show your phone number, home address or email.",
        "steps": [
            "Open Results about you and sign in to your Google account.",
            "Set up the search for your contact details and confirm them.",
            "Review the results Google finds under the 'To review' tab.",
            "Request removal for each result that shows your details.",
            "Check back for the outcome; you get an email if a request is refused.",
        ],
        "links": [
            {
                "label": "Open Results about you",
                "url": "https://myactivity.google.com/results-about-you",
            },
            {
                "label": "Google's help page",
                "url": "https://support.google.com/websearch/answer/12719076",
            },
        ],
        "note": "Removing a result from Google does not remove the page from the website.",
    },
    {
        "id": "refresh_outdated",
        "title": "Google: Refresh outdated content",
        "when": "A page or image was changed or deleted on the site, but Google still shows "
        "the old version.",
        "steps": [
            "Make sure the page was really changed or removed on the website first.",
            "Open the Refresh outdated content tool and choose New request.",
            "Enter the page address (or, for an image, the image link) and submit.",
            "Check the request status in the same tool later.",
        ],
        "links": [
            {
                "label": "Open Refresh outdated content",
                "url": "https://search.google.com/search-console/remove-outdated-content",
            },
            {
                "label": "Google's help page",
                "url": "https://support.google.com/websearch/answer/6349986",
            },
        ],
        "note": "This only updates Google's copy. It cannot remove a page that is still live.",
    },
]

SECURITY_CHECKLIST = [
    (
        "2fa_email",
        "Two-factor sign-in on your main email",
        "Your email resets every other password. Turn on two-step verification there first.",
    ),
    (
        "2fa_accounts",
        "Two-factor sign-in on important accounts",
        "Banking, social media and cloud storage. Prefer an authenticator app or passkey to SMS.",
    ),
    (
        "passkeys",
        "Use passkeys where offered",
        "Passkeys cannot be phished or leaked in a breach the way passwords can.",
    ),
    (
        "unique_passwords",
        "Change reused passwords",
        "Start with sites that appear in a breach. A password manager makes this easy.",
    ),
    (
        "privacy_settings",
        "Review privacy settings",
        "Make profiles private, hide your email and phone number, and turn off search-engine "
        "indexing of your profile where the site allows it.",
    ),
    (
        "unused_email",
        "Close or lock down unused email addresses",
        "Old addresses can be taken over and used to reset your accounts. Move accounts off "
        "them, then close them or add strong security.",
    ),
    (
        "recovery",
        "Check account recovery details",
        "Remove old phone numbers and addresses from recovery options.",
    ),
]

ACCOUNT_TYPES = {"account", "username_account"}


def deletion_search_url(site: str) -> str:
    """A search the user opens themselves; VanishTrace keeps no list of deletion pages."""
    return "https://duckduckgo.com/?q=" + quote_plus(f"{site} delete account")


def done_steps(
    conn: sqlite3.Connection, user_id: int, list_name: str, finding_id: int = 0
) -> dict[str, str]:
    rows = conn.execute(
        "SELECT step, done_at FROM checklist_item WHERE subject_id = ? AND list = ?"
        " AND finding_id = ?",
        (user_id, list_name, finding_id),
    ).fetchall()
    return {r["step"]: r["done_at"] for r in rows}


def set_step(
    conn: sqlite3.Connection,
    clock: Clock,
    user,
    list_name: str,
    step: str,
    done: bool,
    finding_id: int = 0,
) -> None:
    if done:
        conn.execute(
            "INSERT OR IGNORE INTO checklist_item (subject_id, list, finding_id, step, done_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (user["id"], list_name, finding_id, step, iso(clock.now())),
        )
    else:
        conn.execute(
            "DELETE FROM checklist_item WHERE subject_id = ? AND list = ? AND finding_id = ?"
            " AND step = ?",
            (user["id"], list_name, finding_id, step),
        )
    audit.record(
        conn,
        clock,
        user["email"],
        "checklist_step",
        list=list_name,
        finding_id=finding_id or None,
        step=step,
        done=done,
    )


def sync_account_status(conn: sqlite3.Connection, clock: Clock, user, finding_id: int) -> str:
    """All required steps ticked -> 'pending' (deletion asked for). Otherwise back to 'found'.
    Never 'erased': that needs a verified check (Phase 6 re-scan)."""
    steps = set(done_steps(conn, user["id"], "account", finding_id))
    row = conn.execute("SELECT status FROM finding WHERE id = ?", (finding_id,)).fetchone()
    if row["status"] == "erased":
        return "erased"
    if REQUIRED_STEPS <= steps:
        if row["status"] != "pending":
            conn.execute("UPDATE finding SET status = 'pending' WHERE id = ?", (finding_id,))
            conn.execute(
                "INSERT INTO action (finding_id, erase_type, status, dry_run, evidence, date)"
                " VALUES (?, 'vanish', 'deletion_requested', 0, ?, ?)",
                (
                    finding_id,
                    json.dumps({"source": "user checklist", "verified": False}),
                    iso(clock.now()),
                ),
            )
        return "pending"
    if row["status"] == "pending":
        conn.execute("UPDATE finding SET status = 'found' WHERE id = ?", (finding_id,))
    return "found"
