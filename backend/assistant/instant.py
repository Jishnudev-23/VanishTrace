"""Instant answers: common questions answered from the stored data, without a model.

A small local model needs minutes per answer on a PC without a graphics card and sometimes
misreads risk levels. These questions have one right answer in the database, so code gives it.

- Only whole questions that match a pattern below are answered here; anything else returns
  None and goes to the model. A wrong match is worse than a slow answer.
- The same read-only tools and limits apply: suggestions come from tools.propose_action and
  execute nothing. Nothing is sent anywhere.
- Scanned text is shown as plain text, shortened and without formatting characters.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .. import audit
from ..erase import device_guides
from . import tools as tools_mod

TOP = 3

_START = re.compile(
    r"(?:what|which(?: one| finding)?) should i (?:remove|delete|erase|fix|do|clean) (?:first|next)"
    r"|where (?:do|should) i (?:start|begin)|what(?:s| do i do| is)(?: the| my)? next(?: step)?"
)
_HIGHEST = re.compile(
    r"(?:(?:explain|show(?: me)?|what is|whats) )?my (?:highest|biggest|worst|top)(?: risk)?"
    r"(?: finding)?(?: in simple words)?"
)
_FINDING = re.compile(
    r"explain finding (\d{1,9})(?: in simple words)?(?: what should i do about it)?"
)
_MODES = re.compile(
    r"(?:should i use|which is better) (?:vanish|full) erase or (?:vanish|full) erase"
    r"|what is the difference between (?:vanish|full) erase and (?:vanish|full) erase"
)
_SUMMARY = re.compile(
    r"what did (?:you|the scan|my scan|vanishtrace) find|summari[sz]e my (?:findings|scan|results)"
    r"|how many findings (?:do i have|are there)"
)
_RESET = re.compile(
    r"how (?:do|can|to)(?: i)? (?:factory reset|reset|wipe|erase) (?:a |an |my )?(.+)"
)
_DEVICES = {
    "android": "android",
    "android phone": "android",
    "android tablet": "android",
    "iphone": "iphone",
    "ipad": "iphone",
    "ssd": "drive_ssd",
    "hard disk": "drive_hdd",
    "hard drive": "drive_hdd",
    "hdd": "drive_hdd",
    "smart tv": "tv",
    "tv": "tv",
    "router": "router",
    "wifi router": "router",
    "smartwatch": "watch",
    "smart watch": "watch",
    "smart speaker": "speaker",
    "usb stick": "usb",
    "memory card": "usb",
}
_TYPES = {
    "breach": "data breach",
    "commit_email": "your email in public commits",
    "username_account": "username match",
    "account": "account",
    "file_metadata": "file metadata",
}


@dataclass
class Instant:
    intent: str
    reply: str
    proposals: list[dict] = field(default_factory=list)


def _normal(message: str) -> str:
    text = message.lower().replace("\u2019", "").replace("'", "")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def _plain(text: str, limit: int = 120) -> str:
    text = " ".join(re.sub(r"[\x00-\x1f\x7f*#]+", " ", str(text)).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _latest_self_scan(ctx: tools_mod.ToolContext):
    return ctx.conn.execute(
        "SELECT * FROM scan WHERE requested_by = ? AND mode = 'self' AND rescan_of IS NULL"
        " ORDER BY id DESC LIMIT 1",
        (ctx.user["id"],),
    ).fetchone()


def _open_findings(ctx: tools_mod.ToolContext, scan_id: int) -> list:
    """Scored findings that are not erased and not marked as someone else's."""
    return ctx.conn.execute(
        "SELECT f.*, s.mode AS scan_mode FROM finding f JOIN scan s ON s.id = f.scan_id"
        " WHERE f.scan_id = ? AND f.risk IS NOT NULL AND f.status != 'erased'"
        " AND COALESCE(f.confirmation, '') != 'rejected' ORDER BY f.risk DESC, f.id",
        (scan_id,),
    ).fetchall()


def _detail(ctx: tools_mod.ToolContext, r) -> dict:
    return json.loads(ctx.crypto.decrypt(r["detail_enc"])) if r["detail_enc"] else {}


def _name(ctx: tools_mod.ToolContext, r) -> str:
    mock = ", test data" if r["is_mock"] else ""
    kind = _TYPES.get(r["type"], r["type"].replace("_", " "))
    value = _plain(ctx.crypto.decrypt(r["value_enc"]))
    return f"**{value}** ({kind}, {r['risk_level']} risk {int(r['risk'])}{mock})"


def _advice(ctx: tools_mod.ToolContext, r) -> tuple[str, str | None]:
    """(what to do, the action to suggest or None)."""
    if r["scan_mode"] != "self":
        return (
            "This is from a scan of someone who gave you consent. VanishTrace cannot remove "
            "anything for them; share the result so they can act.",
            None,
        )
    if r["status"] == "erased":
        return "A re-scan checked this and did not find it again.", None
    if r["confirmation"] == "rejected":
        return "You marked this as not yours, so there is nothing to do.", None
    if r["confirmation"] == "unconfirmed":
        return (
            "Check whether this account is yours, then choose Mine or Not mine in Findings.",
            "confirm_match",
        )
    if r["status"] == "pending":
        return (
            "You already worked on this. Re-scan to check whether it is still there.",
            "rescan",
        )
    if r["type"] == "breach":
        classes = {str(c).lower() for c in _detail(ctx, r).get("data_classes") or []}
        first = (
            "Change that password now, and everywhere else you used it."
            if "passwords" in classes
            else "Be careful with messages that use the leaked details."
        )
        return (
            f"{first} Turn on two-step sign-in. The breach record itself is permanent and "
            "cannot be removed.",
            None,
        )
    if r["type"] == "commit_email":
        return (
            "Turn on email privacy in your GitHub settings for future commits. Old commits keep "
            "the address unless the repository's history is rewritten.",
            None,
        )
    if r["type"] in ("account", "username_account"):
        return "If you no longer need it, work through the account checklist.", "account_deletion"
    if r["type"] == "file_metadata":
        return "Remove the hidden details from the file, above all before sharing it.", (
            "strip_metadata"
        )
    return "Open its details in Findings to see where it comes from.", None


def _propose(ctx: tools_mod.ToolContext, action: str | None, finding_id: int) -> None:
    if action and all(p["action"] != action for p in ctx.proposals):
        tools_mod.propose_action(ctx, action, finding_id=finding_id)


NO_SCAN = "You have no scan of your own yet. Open **Scan**, start one, and ask me again."


def _start(ctx: tools_mod.ToolContext) -> str:
    scan = _latest_self_scan(ctx)
    if scan is None:
        return NO_SCAN
    if scan["status"] in ("queued", "running"):
        return f"Scan {scan['id']} is still running. Ask me again when it has finished."
    rows = _open_findings(ctx, scan["id"])
    if not rows:
        return (
            f"Scan {scan['id']} has no open findings to work on. That only covers the sources "
            "that ran; other sites were not checked."
        )
    lines = [f"Start with the highest scores from scan {scan['id']}:"]
    for i, r in enumerate(rows[:TOP], 1):
        text, action = _advice(ctx, r)
        lines += [f"{i}. {_name(ctx, r)}", text]
        _propose(ctx, action, r["id"])
    unconfirmed = [r for r in rows[TOP:] if r["confirmation"] == "unconfirmed"]
    if unconfirmed:
        n = len(unconfirmed)
        lines.append(
            f"After that, say whether {n} username match{'es are' if n > 1 else ' is'} yours."
        )
        _propose(ctx, "confirm_match", unconfirmed[0]["id"])
    return "\n".join(lines)


def _explain(ctx: tools_mod.ToolContext, r) -> str:
    factors = json.loads(ctx.crypto.decrypt(r["risk_factors_enc"])) if r["risk_factors_enc"] else []
    text, action = _advice(ctx, r)
    _propose(ctx, action, r["id"])
    if r["risk"] is None:
        name = f"**{_plain(ctx.crypto.decrypt(r['value_enc']))}** (not scored)"
    else:
        name = _name(ctx, r)
    lines = [f"Finding {r['id']}: {name}"]
    reasons = [f for f in factors if f.get("factor") not in ("note", "weight") and f.get("points")]
    if reasons:
        lines.append("Why it has this score:")
        lines += [f"- {_plain(f['reason'], 200)} (+{f['points']})" for f in reasons]
    # The weight halves unconfirmed matches; without it the points would not add up.
    lines += [f"- {_plain(f['reason'], 200)}" for f in factors if f.get("factor") == "weight"]
    return "\n".join([*lines, f"**What to do:** {text}"])


def _highest(ctx: tools_mod.ToolContext) -> str:
    scan = _latest_self_scan(ctx)
    if scan is None:
        return NO_SCAN
    rows = _open_findings(ctx, scan["id"])
    return _explain(ctx, rows[0]) if rows else f"Scan {scan['id']} has no open scored findings."


def _summary(ctx: tools_mod.ToolContext) -> str:
    scan = _latest_self_scan(ctx)
    if scan is None:
        return NO_SCAN
    rows = _open_findings(ctx, scan["id"])
    levels = {k: sum(r["risk_level"] == k for r in rows) for k in ("high", "medium", "low")}
    lines = [
        f"Scan {scan['id']} has {len(rows)} open scored finding{'' if len(rows) == 1 else 's'}: "
        f"{levels['high']} high, {levels['medium']} medium and {levels['low']} low risk.",
        *[f"- {_name(ctx, r)}" for r in rows[:5]],
    ]
    if len(rows) > 5:
        lines.append(f"The other {len(rows) - 5} are in Findings.")
    mock = sum(bool(r["is_mock"]) for r in rows)
    if mock:
        lines.append(f"{mock} of these are test data, not real results.")
    return "\n".join(lines)


def _modes() -> str:
    return "\n".join(
        [
            "Start with **Vanish Erase**. Use **Full Erase** when you need its extra steps.",
            "- **Vanish Erase:** browser history, cookies, cache, temp files, file metadata, the "
            "account checklist and Google guides.",
            "- **Full Erase:** all of that, plus erasure request letters, data broker opt-outs, "
            "deleting chosen files, device wipe guides and deleting VanishTrace's own data.",
            "Both start with a preview and a dry run.",
        ]
    )


def _reset(device: str) -> str | None:
    gid = _DEVICES.get(device)
    guide = next((g for g in device_guides.GUIDES if g["id"] == gid), None)
    if guide is None:
        return None
    lines = [f"**{guide['title']}**", "Before you start:"]
    lines += [f"- {s}" for s in device_guides.BEFORE_ANY_WIPE]
    lines.append("Then:")
    lines += [f"{i}. {s}" for i, s in enumerate(guide["steps"], 1)]
    if guide.get("warning"):
        lines.append(guide["warning"])
    return "\n".join(lines)


def answer(ctx: tools_mod.ToolContext, message: str) -> Instant | None:
    """The instant answer, or None when the question should go to the model."""
    q = _normal(message)
    intent, reply = None, None
    if _START.fullmatch(q):
        intent, reply = "start", _start(ctx)
    elif _HIGHEST.fullmatch(q):
        intent, reply = "highest", _highest(ctx)
    elif m := _FINDING.fullmatch(q):
        intent = "finding"
        try:
            reply = _explain(ctx, tools_mod._finding(ctx, m.group(1)))
        except tools_mod.ToolError:
            reply = f"There is no finding {m.group(1)} in your scans."
    elif _MODES.fullmatch(q):
        intent, reply = "erase_modes", _modes()
    elif _SUMMARY.fullmatch(q):
        intent, reply = "summary", _summary(ctx)
    elif m := _RESET.fullmatch(q):
        intent, reply = "device_reset", _reset(m.group(1))
    if reply is None:
        return None
    audit.record(
        ctx.conn,
        ctx.clock,
        ctx.user["email"],
        "assistant_instant_answer",
        intent=intent,
        proposals=len(ctx.proposals),
    )
    return Instant(intent, reply, ctx.proposals)
