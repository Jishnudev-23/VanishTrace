"""Inbox discovery: find accounts from 'welcome' and 'verify your email' messages in an
exported mailbox (.mbox). Self mode only. The file is opened read-only and never changed.

Only headers are read (From, To, Subject, Date). Message bodies are not read or stored.
"""

from __future__ import annotations

import mailbox
import re
from email.header import decode_header, make_header
from email.utils import getaddresses, parsedate_to_datetime

from ..paths import UnsafePath, check_file
from .base import FindingDraft, Plugin, ScanContext, SourceError, clean_text

MAX_MBOX_BYTES = 4 * 1024**3
MAX_MESSAGES = 250_000

SIGNUP_PATTERNS = [
    (re.compile(p, re.I), kind)
    for p, kind in [
        (r"\bwelcome\b", "welcome"),
        (r"\bverify (your )?(e-?mail|email address|account)\b", "verify"),
        (r"\bconfirm (your )?(e-?mail|email address|account|registration|sign-?up)\b", "verify"),
        (r"\bactivate (your )?account\b", "verify"),
        (r"\bthanks? (you )?for (signing up|registering|joining)\b", "welcome"),
        (r"\bcomplete your (registration|sign-?up)\b", "verify"),
        (r"\byour new account\b", "welcome"),
        (r"\baccount (has been )?created\b", "welcome"),
    ]
]

# Mail providers: a welcome from these says nothing about a third-party account.
GENERIC_DOMAINS = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "yahoo.com"}


def _decode(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:  # noqa: BLE001 - malformed headers are common; keep the raw text
        return value


def _site_domain(address: str) -> str | None:
    if "@" not in address:
        return None
    host = address.rsplit("@", 1)[1].lower().strip(">. ")
    parts = [p for p in host.split(".") if p]
    if len(parts) < 2:
        return None
    # mail.example.co.uk -> example.co.uk; noreply.example.com -> example.com
    keep = 3 if len(parts) >= 3 and len(parts[-1]) == 2 and len(parts[-2]) <= 3 else 2
    return ".".join(parts[-keep:])


class InboxPlugin(Plugin):
    name = "inbox"
    label = "Inbox discovery (.mbox)"
    modes = ("self",)

    def should_run(self, ctx: ScanContext) -> bool:
        return ctx.mode == "self" and bool(ctx.inputs.mbox_paths)

    def run(self, ctx: ScanContext) -> list[FindingDraft]:
        accounts: dict[str, dict] = {}
        for raw in ctx.inputs.mbox_paths:
            try:
                path = check_file(raw, {".mbox"}, MAX_MBOX_BYTES)
            except UnsafePath as exc:
                raise SourceError(str(exc)) from exc
            box = mailbox.mbox(path, create=False)
            try:
                for count, msg in enumerate(box):
                    if count >= MAX_MESSAGES:
                        break
                    self._inspect(msg, ctx.scope.email, accounts)
            finally:
                box.close()

        findings = []
        for domain, info in sorted(accounts.items()):
            findings.append(
                FindingDraft(
                    source=self.name,
                    type="account",
                    value=domain,
                    confidence=0.8 if info["to_me"] else 0.6,
                    evidence_date=info["first"],
                    detail={
                        "signal": info["kind"],
                        "subject": info["subject"],
                        "from": info["from"],
                        "messages": info["count"],
                        "first_seen": info["first"],
                        "addressed_to_verified_email": info["to_me"],
                    },
                )
            )
        return findings

    def _inspect(self, msg: mailbox.mboxMessage, my_email: str, accounts: dict) -> None:
        subject = _decode(msg.get("Subject"))
        kind = next((k for rx, k in SIGNUP_PATTERNS if rx.search(subject)), None)
        if kind is None:
            return
        senders = getaddresses([_decode(msg.get("From"))])
        if not senders:
            return
        sender = senders[0][1]
        domain = _site_domain(sender)
        if not domain or domain in GENERIC_DOMAINS:
            return
        recipients = {a.lower() for _, a in getaddresses([_decode(msg.get("To"))])}
        try:
            when = parsedate_to_datetime(msg.get("Date")).date().isoformat()
        except (TypeError, ValueError, IndexError):
            when = None
        entry = accounts.setdefault(
            domain,
            {
                "kind": kind,
                "subject": clean_text(subject, 160),
                "from": clean_text(sender, 120),
                "count": 0,
                "first": when,
                "to_me": False,
            },
        )
        entry["count"] += 1
        entry["to_me"] = entry["to_me"] or my_email.lower() in recipients
        if when and (entry["first"] is None or when < entry["first"]):
            entry["first"] = when
            entry["subject"] = clean_text(subject, 160)
