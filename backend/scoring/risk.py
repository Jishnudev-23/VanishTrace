"""Risk score per finding, 0-100, with the reason for every point.

score = round(min(100, sensitivity + breach history + account age + links) x weight)

- Data sensitivity (0-40): what the finding exposes.
- Breach history (0-25): how recent a breach is, or whether this site was breached.
- Account age (0-15): old accounts are more often forgotten, with old passwords and more data.
- Links (0-20): how many other findings share a site, username or name with this one.
- Weight: 0.5 for an unconfirmed username match, 1 otherwise. 'Not mine' is not scored.

Levels: high >= 60, medium >= 30, low below. The rules are fixed and deterministic so the
same findings always give the same scores; every factor carries a plain-English reason.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from .graph import Graph, ScoredInput, identifiers

HIGH = 60
MEDIUM = 30

# Have I Been Pwned data classes, grouped by harm. Matching is case-insensitive.
CRITICAL_CLASSES = {
    "passwords",
    "password hints",
    "security questions and answers",
    "auth tokens",
    "credit cards",
    "bank account numbers",
    "partial credit card data",
    "credit card cvv",
    "government issued ids",
    "passport numbers",
    "social security numbers",
    "health records",
    "medical records",
    "private messages",
    "sexual preferences",
    "biometric data",
}
PERSONAL_CLASSES = {
    "phone numbers",
    "physical addresses",
    "dates of birth",
    "geographic locations",
    "ip addresses",
    "employers",
    "genders",
    "ethnicities",
    "religions",
    "family members",
}
BASIC_CLASSES = {"names", "usernames", "display names", "avatars", "social media profiles"}


@dataclass
class Factor:
    factor: str  # sensitivity | breach | age | links | weight (a multiplier) | note (0 points)
    points: float
    reason: str

    def to_json(self) -> dict:
        return {"factor": self.factor, "points": self.points, "reason": self.reason}


@dataclass
class Score:
    score: int | None
    level: str | None  # high | medium | low | None (not scored)
    factors: list[Factor]

    def to_json(self) -> dict:
        return {
            "score": self.score,
            "level": self.level,
            "factors": [f.to_json() for f in self.factors],
        }


def level_for(score: int) -> str:
    return "high" if score >= HIGH else "medium" if score >= MEDIUM else "low"


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _years(since: date, today: date) -> float:
    return (today - since).days / 365.25


# ---- factors -------------------------------------------------------------------------------


def sensitivity(f: ScoredInput) -> Factor:
    d = f.detail or {}
    if f.type == "breach":
        original = {str(c).strip().lower(): str(c).strip() for c in d.get("data_classes") or []}
        classes = set(original)
        critical = [original[c] for c in sorted(classes & CRITICAL_CLASSES)]
        personal = [original[c] for c in sorted(classes & PERSONAL_CLASSES)]
        if critical:
            return Factor("sensitivity", 40, f"The breach exposed {', '.join(critical)}.")
        if personal:
            return Factor("sensitivity", 30, f"The breach exposed {', '.join(personal)}.")
        if classes & BASIC_CLASSES:
            return Factor("sensitivity", 20, "The breach exposed names or usernames.")
        return Factor("sensitivity", 10, "The breach exposed the email address.")
    if f.type == "file_metadata":
        fields = d.get("fields") or {}
        if "gps" in fields:
            return Factor(
                "sensitivity", 35, "The file carries GPS data, which can show where it was made."
            )
        if {"camera_serial", "lens_serial", "camera_owner"} & set(fields):
            return Factor(
                "sensitivity",
                20,
                "The file carries a device serial number or owner, which can tie "
                "files to one person.",
            )
        return Factor("sensitivity", 15, "The file names its author or editor.")
    if f.type == "commit_email":
        return Factor(
            "sensitivity", 15, "The email is public in code commits, where anyone can copy it."
        )
    if f.type == "username_account":
        return Factor("sensitivity", 10, "A public profile exists under this username.")
    if f.type == "account":
        return Factor("sensitivity", 10, "An account exists; the site holds your data.")
    return Factor("sensitivity", 0, "Not a piece of personal data.")


def breach_history(f: ScoredInput, site_breaches: dict[str, list[str]], today: date) -> Factor:
    if f.type == "breach":
        when = _parse_date(f.evidence_date)
        if when is None:
            return Factor("breach", 10, "Breach date unknown.")
        age = _years(when, today)
        verified = bool((f.detail or {}).get("verified_breach"))
        base = 20 if age <= 2 else 15 if age <= 5 else 10
        if age <= 2:
            span = "within the last 2 years"
        elif age <= 5:
            span = "within the last 5 years"
        else:
            span = "more than 5 years ago"
        reason = f"The breach happened in {when.year}, {span}."
        if verified:
            return Factor("breach", base + 5, reason + " The breach is verified.")
        return Factor("breach", base, reason)
    if f.type == "file_metadata":
        return Factor("breach", 0, "Breach history does not apply to files.")
    hits = sorted(
        {
            name
            for key in identifiers(f)
            if key.startswith("site:")
            for name in site_breaches.get(key, [])
        }
    )
    if hits:
        return Factor("breach", 20, f"This site appears in a breach: {', '.join(hits)}.")
    return Factor("breach", 0, "No known breach for this site.")


def account_age(f: ScoredInput, today: date) -> Factor:
    if f.type not in {"account", "username_account", "commit_email"}:
        return Factor("age", 0, "Account age does not apply.")
    when = _parse_date(f.evidence_date)
    if when is None:
        return Factor("age", 0, "Account age unknown.")
    years = _years(when, today)
    if years >= 10:
        return Factor("age", 15, f"In use since {when.year}: over 10 years old.")
    if years >= 5:
        return Factor("age", 10, f"In use since {when.year}: over 5 years old.")
    if years >= 2:
        return Factor("age", 5, f"In use since {when.year}: over 2 years old.")
    return Factor("age", 0, f"In use since {when.year}: less than 2 years old.")


def links(f: ScoredInput, graph: Graph) -> Factor:
    linked = graph.linked(f.id)
    n = len(linked)
    if n == 0:
        return Factor("links", 0, "Not linked to any other finding.")
    shared = sorted({k.split(":", 1)[0] for keys in linked.values() for k in keys})
    what = shared[0] if len(shared) == 1 else ", ".join(shared[:-1]) + " and " + shared[-1]
    points = 5 if n == 1 else 10 if n <= 3 else 20
    return Factor(
        "links",
        points,
        f"Shares a {what} with {n} other finding{'s' if n > 1 else ''}, "
        "which makes the pieces easier to connect.",
    )


# ---- scoring -------------------------------------------------------------------------------


def site_breach_index(findings: list[ScoredInput]) -> dict[str, list[str]]:
    index: dict[str, list[str]] = {}
    for f in findings:
        if f.type != "breach":
            continue
        for key in identifiers(f):
            index.setdefault(key, []).append(f.value)
    return index


def score_one(
    f: ScoredInput, graph: Graph, site_breaches: dict[str, list[str]], today: date
) -> Score:
    if f.type == "note":
        return Score(None, None, [Factor("note", 0, "A note, not a finding.")])
    if f.confirmation == "rejected":
        return Score(None, None, [Factor("note", 0, "You marked this as not yours.")])

    factors = [
        sensitivity(f),
        breach_history(f, site_breaches, today),
        account_age(f, today),
        links(f, graph),
    ]
    raw = min(100.0, sum(x.points for x in factors))
    weight = 0.5 if f.confirmation == "unconfirmed" else 1.0
    if weight < 1:
        factors.append(
            Factor(
                "weight",
                weight,
                "Unconfirmed username match: counted at half until you confirm it.",
            )
        )
    if f.is_mock:
        factors.append(Factor("note", 0, "Mock data: shown for testing, not counted in totals."))
    score = round(raw * weight)
    return Score(score, level_for(score), factors)


def score_all(
    findings: list[ScoredInput], graph: Graph, today: date | datetime
) -> dict[int, Score]:
    day = today.date() if isinstance(today, datetime) else today
    index = site_breach_index([f for f in findings if f.confirmation != "rejected"])
    return {f.id: score_one(f, graph, index, day) for f in findings}


def summary(findings: list[ScoredInput], scores: dict[int, Score]) -> dict:
    real = [f for f in findings if not f.is_mock and scores[f.id].score is not None]
    levels = {"high": 0, "medium": 0, "low": 0}
    for f in real:
        levels[scores[f.id].level] += 1
    top = sorted(real, key=lambda f: -scores[f.id].score)[:5]
    highest = scores[top[0].id].score if top else None
    return {
        "counted": len(real),
        "levels": levels,
        "highest": highest,
        "overall_level": level_for(highest) if highest is not None else None,
        "top": [f.id for f in top],
        "excluded_mock": sum(1 for f in findings if f.is_mock),
        "excluded_rejected": sum(1 for f in findings if f.confirmation == "rejected"),
        "not_scored": sum(1 for f in findings if scores[f.id].score is None),
    }
