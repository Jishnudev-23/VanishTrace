"""Erasure request letters and a tracker for them. VanishTrace drafts the letter; the user reviews
and sends it. Nothing is sent from the app.

Legal facts used (checked 2027-01-01):
- GDPR Article 17: right to erasure. Article 12(3): the controller must act without undue
  delay and at the latest within one month of receipt; it may extend by two further months
  if it tells the person within the first month.
- India DPDP Act 2023, Section 12: right to correction and erasure. The DPDP Rules 2025 were
  notified on 14 November 2025 (PIB backgrounder, 17 Nov 2025); the rules on data principal
  rights apply after 18 months, and requests must be answered within ninety days. The build
  plan sets the DPDP template for use from 13 May 2027 (some sources date the notification
  13 November 2025); before that date the template is shown as not yet in force.
- Anywhere else: a plain request that claims no particular law.
"""

from __future__ import annotations

import calendar
import json
import sqlite3
from datetime import date, datetime, timedelta

from .. import audit
from ..clock import Clock, iso, parse
from ..crypto import Crypto

DPDP_IN_FORCE = date(2027, 5, 13)
LAWS = ("gdpr", "dpdp", "generic")
STATUSES = ("draft", "sent", "replied", "completed", "refused", "cannot_remove")
# What a closed request does to the linked finding. 'completed' is only the company's word,
# so the finding becomes 'pending' until a re-scan checks it.
FINDING_STATUS = {"completed": "pending", "refused": "refused", "cannot_remove": "cannot_remove"}

LAW_INFO = {
    "gdpr": {
        "title": "GDPR (EU, EEA and UK)",
        "when": "You live in the EU, EEA or UK, or the company is based there or offers its "
        "services there.",
        "deadline": "One month from receipt; the company may extend by two more months if it "
        "tells you within the first month.",
    },
    "dpdp": {
        "title": "India DPDP Act 2023",
        "when": "You are in India, or the company processes your data in India or offers you "
        "goods or services from outside India.",
        "deadline": "Ninety days, under the DPDP Rules 2025.",
        "from": DPDP_IN_FORCE.isoformat(),
    },
    "generic": {
        "title": "Plain request (no specific law)",
        "when": "Neither applies, or you are not sure. Many companies honour these anyway.",
        "deadline": "No legal deadline. VanishTrace suggests following up after 30 days.",
    },
}


class RequestError(ValueError):
    pass


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def due_date(law: str, sent: date) -> date:
    if law == "gdpr":
        return add_months(sent, 1)
    if law == "dpdp":
        return sent + timedelta(days=90)
    return sent + timedelta(days=30)


def law_options(today: date) -> list[dict]:
    out = []
    for law in LAWS:
        info = dict(LAW_INFO[law], id=law)
        if law == "dpdp":
            info["in_force"] = today >= DPDP_IN_FORCE
        else:
            info["in_force"] = True
        out.append(info)
    return out


def draft_letter(
    law: str, organisation: str, name: str, email: str, identifiers: list[str], today: date
) -> tuple[str, str, list[str]]:
    """Return (subject, body, warnings). Inputs are inserted as plain text."""
    if law not in LAWS:
        raise RequestError("Unknown law.")
    org = organisation.strip() or "the company"
    who = name.strip() or "[your full name]"
    ids = [i.strip() for i in identifiers if i.strip()]
    id_lines = "\n".join(f"  - {i}" for i in ids) or "  - [account name, username or profile link]"
    warnings: list[str] = []

    if law == "gdpr":
        subject = "Request for erasure of personal data (GDPR Article 17)"
        legal = (
            "I am writing to ask you to erase all personal data you hold about me, under "
            "Article 17 of the General Data Protection Regulation (GDPR).\n\n"
            "Please respond without undue delay and at the latest within one month of "
            "receiving this request, as Article 12(3) requires. If you need to extend this "
            "period, please tell me within the first month and explain why.\n\n"
            "If you believe an exception in Article 17(3) applies to any of my data, please "
            "tell me which data and which exception, and erase the rest.\n\n"
            "Please also tell any third parties to whom you have disclosed my data about this "
            "request (Article 19)."
        )
    elif law == "dpdp":
        subject = "Request for erasure of personal data (DPDP Act 2023, Section 12)"
        legal = (
            "I am writing as a Data Principal to ask you to erase my personal data under "
            "Section 12 of the Digital Personal Data Protection Act, 2023.\n\n"
            "Please act on this request and respond within ninety days, as the Digital "
            "Personal Data Protection Rules, 2025 require. If you must keep any data by law, "
            "please tell me which data and the legal reason, and erase the rest."
        )
        if today < DPDP_IN_FORCE:
            warnings.append(
                f"The DPDP rules on erasure requests apply from {DPDP_IN_FORCE:%d %B %Y}. "
                "Before then this letter is a request, not a legal demand."
            )
    else:
        subject = "Request to delete my account and personal data"
        legal = (
            "I am writing to ask you to close my account and delete all personal data you "
            "hold about me, including any copies held by your service providers.\n\n"
            "Please confirm in writing when this is done, or tell me which data you must keep "
            "and why."
        )

    body = (
        f"To the data protection team at {org},\n\n"
        f"{legal}\n\n"
        "The request covers the data linked to:\n"
        f"  - email address: {email}\n"
        f"{id_lines}\n\n"
        "To confirm my identity you may reply to this email address. Please do not ask for "
        "more personal data than you need to identify me.\n\n"
        "Please confirm when the erasure is complete.\n\n"
        f"Yours faithfully,\n{who}\n{today:%d %B %Y}\n"
    )
    return subject, body, warnings


# ---- tracker --------------------------------------------------------------------------------


def create(
    conn: sqlite3.Connection,
    crypto: Crypto,
    clock: Clock,
    user,
    finding_id: int,
    organisation: str,
    contact: str,
    law: str,
    subject: str,
    body: str,
) -> int:
    rid = conn.execute(
        "INSERT INTO erasure_request (subject_id, finding_id, organisation, contact, law,"
        " letter_enc, status, created_at) VALUES (?, ?, ?, ?, ?, ?, 'draft', ?)",
        (
            user["id"],
            finding_id,
            organisation.strip()[:200],
            contact.strip()[:300],
            law,
            crypto.encrypt(json.dumps({"subject": subject, "body": body})),
            iso(clock.now()),
        ),
    ).lastrowid
    audit.record(
        conn,
        clock,
        user["email"],
        "erasure_request_drafted",
        request_id=rid,
        law=law,
        finding_id=finding_id or None,
    )
    return rid


def update_status(
    conn: sqlite3.Connection,
    clock: Clock,
    user,
    row: sqlite3.Row,
    status: str,
    sent_on: date | None,
) -> None:
    if status not in STATUSES:
        raise RequestError("Unknown status.")
    now = clock.now()
    sent_at, due_at, closed_at = row["sent_at"], row["due_at"], row["closed_at"]
    if status == "sent" or (status != "draft" and not sent_at):
        day = sent_on or now.date()
        sent_at = day.isoformat()
        due_at = due_date(row["law"], day).isoformat()
    if status == "draft":
        sent_at = due_at = None
    closed_at = iso(now) if status in FINDING_STATUS else None
    conn.execute(
        "UPDATE erasure_request SET status = ?, sent_at = ?, due_at = ?, closed_at = ?"
        " WHERE id = ?",
        (status, sent_at, due_at, closed_at, row["id"]),
    )
    fid = row["finding_id"]
    if fid and status in FINDING_STATUS:
        new = FINDING_STATUS[status]
        current = conn.execute("SELECT status FROM finding WHERE id = ?", (fid,)).fetchone()
        if current and current["status"] != "erased":
            conn.execute("UPDATE finding SET status = ? WHERE id = ?", (new, fid))
            conn.execute(
                "INSERT INTO action (finding_id, erase_type, status, dry_run, evidence, date)"
                " VALUES (?, 'full', ?, 0, ?, ?)",
                (
                    fid,
                    f"request_{status}",
                    json.dumps({"request_id": row["id"], "verified": False}),
                    iso(now),
                ),
            )
    audit.record(
        conn, clock, user["email"], "erasure_request_status", request_id=row["id"], status=status
    )


def describe(row: sqlite3.Row, crypto: Crypto, today: date) -> dict:
    letter = json.loads(crypto.decrypt(row["letter_enc"]))
    overdue = bool(
        row["due_at"] and row["status"] in ("sent",) and date.fromisoformat(row["due_at"]) < today
    )
    return {
        "id": row["id"],
        "finding_id": row["finding_id"] or None,
        "organisation": row["organisation"],
        "contact": row["contact"],
        "law": row["law"],
        "status": row["status"],
        "subject": letter["subject"],
        "body": letter["body"],
        "created_at": row["created_at"],
        "sent_at": row["sent_at"],
        "due_at": row["due_at"],
        "closed_at": row["closed_at"],
        "overdue": overdue,
    }


def today_of(clock: Clock) -> date:
    now = clock.now()
    return now.date() if isinstance(now, datetime) else parse(str(now)).date()
