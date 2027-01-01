"""Text shared by the HTML and PDF renderers, so both versions say the same things."""

from __future__ import annotations

from datetime import datetime

SECTIONS = {
    "trace": ("summary", "findings", "forensics", "next"),
    "erase": ("summary", "findings", "erase", "forensics", "next"),
}


def fmt_dt(value) -> str:
    if not value:
        return "—"
    try:
        return datetime.fromisoformat(str(value)).strftime("%d %b %Y %H:%M")
    except ValueError:
        return str(value)


def counts_lines(snap: dict) -> list[str]:
    """The counts box. Identical text in every version and format; tests read it back."""
    c = snap["counts"]
    lv, st = c["levels"], c["statuses"]
    return [
        f"Total findings: {c['total']}",
        f"High risk: {lv['high']} | Medium risk: {lv['medium']} | Low risk: {lv['low']} | "
        f"Not scored: {lv['none']}",
        f"Found: {st['found']} | Pending: {st['pending']} | Erased: {st['erased']} | "
        f"Refused: {st['refused']} | Cannot remove: {st['cannot_remove']} | "
        f"Returned: {c['returned']}",
    ]


def n(count: int, one: str, many: str) -> str:
    """'1 item is' / '2 items are': plain English for counts."""
    return f"{count} {one if count == 1 else many}"


def plain_summary(snap: dict) -> str:
    c = snap["counts"]
    who = "you" if snap["case"]["mode"] == "self" else "the person who consented"
    lv = c["levels"]
    parts = [
        f"VanishTrace found {n(c['total'], 'item', 'items')} about {who}: "
        f"{lv['high']} high risk, {lv['medium']} medium and {lv['low']} low."
    ]
    if snap["kind"] == "erase":
        st = c["statuses"]
        parts.append(
            f"{n(st['erased'], 'is', 'are')} verified as erased, "
            f"{n(st['pending'], 'is', 'are')} waiting for a check, "
            f"{n(st['refused'], 'was', 'were')} refused and "
            f"{st['cannot_remove']} cannot be removed."
        )
    if c["returned"]:
        parts.append(f"{n(c['returned'], 'item', 'items')} came back after being erased.")
    parts.append(
        "Only what VanishTrace checked is covered; this is not a guarantee that "
        "nothing else exists."
    )
    return " ".join(parts)


def recovery_lines(snap: dict) -> list[str]:
    lines = [
        "Files deleted from your computer can often be recovered with special tools "
        "until the space is reused, and on SSDs and memory cards overwriting is "
        "unreliable.",
        "Breach records stay in the breached company's data and in breach lists.",
        "Copies others downloaded, backups and archives are outside VanishTrace's reach.",
    ]
    for r in snap["forensics"]:
        lines.append(
            f"In the forensic test ({r['method']}), {r['found']} of {r['total']} "
            "planted test markers could still be found after erasing."
        )
    return lines


def consent_text(c: dict | None) -> str:
    if not c:
        return "not needed (self scan)"
    return (
        f"#{c['id']} for {c['target']}: requested {fmt_dt(c['requested_at'])}, "
        f"granted {fmt_dt(c['granted_at'])}, expires {fmt_dt(c['expires_at'])}, "
        f"revoked {fmt_dt(c['revoked_at'])}, now {c['status']}"
    )
