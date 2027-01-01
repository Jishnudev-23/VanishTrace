"""Identity graph.

Nodes are findings and the identifiers they reveal: sites (domains), usernames and personal
names. An edge joins a finding to each identifier it reveals. Two findings are "linked" when
they share an identifier, because that is what lets someone join the pieces into one profile.

The scanned email is left out as an identifier: every finding comes from it, so linking on it
would say nothing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlparse

from ..recon.base import site_domain

NAME_FIELDS = ("author", "artist", "creator", "last_modified_by", "xp_author", "camera_owner")


@dataclass
class ScoredInput:
    """What scoring needs from one finding (already decrypted)."""

    id: int
    source: str
    type: str
    value: str
    detail: dict
    confidence: float
    evidence_date: str | None
    confirmation: str | None
    is_mock: bool


@dataclass
class Graph:
    # identifier key ("site:example.com") -> finding ids
    members: dict[str, set[int]] = field(default_factory=dict)
    # finding id -> identifier keys
    reveals: dict[int, set[str]] = field(default_factory=dict)

    def linked(self, finding_id: int) -> dict[int, set[str]]:
        """Other findings linked to this one, with the identifiers they share."""
        out: dict[int, set[str]] = {}
        for key in self.reveals.get(finding_id, set()):
            for other in self.members.get(key, set()):
                if other != finding_id:
                    out.setdefault(other, set()).add(key)
        return out

    def to_json(self, labels: dict[int, str]) -> dict:
        ids = [k for k, v in self.members.items() if len(v) > 0]
        return {
            "identifiers": [
                {
                    "key": k,
                    "kind": k.split(":", 1)[0],
                    "label": k.split(":", 1)[1],
                    "findings": sorted(self.members[k]),
                }
                for k in sorted(ids)
            ],
            "findings": [
                {"id": fid, "label": labels.get(fid, str(fid)), "identifiers": sorted(keys)}
                for fid, keys in sorted(self.reveals.items())
            ],
        }


def _norm_name(value: object) -> str | None:
    text = " ".join(str(value or "").split()).strip().lower()
    return text if 2 <= len(text) <= 80 else None


def _host_site(url: object) -> str | None:
    try:
        return site_domain(urlparse(str(url or "")).hostname)
    except ValueError:
        return None


def identifiers(f: ScoredInput) -> set[str]:
    d = f.detail or {}
    keys: set[str] = set()

    def add(kind: str, value: str | None) -> None:
        if value:
            keys.add(f"{kind}:{value.lower()}")

    if f.type == "breach":
        add("site", site_domain(d.get("domain")))
    elif f.type == "account":
        add("site", site_domain(f.value))
    elif f.type == "username_account":
        add("username", d.get("username"))
        add("site", _host_site(d.get("url")))
        add("name", _norm_name(d.get("display_name")))
    elif f.type == "commit_email":
        owner = f.value.split("/", 1)[0].split(" ", 1)[0] if "/" in f.value else None
        add("username", owner)
        add("site", "github.com")
        for n in d.get("author_names") or []:
            add("name", _norm_name(n))
    elif f.type == "file_metadata":
        fields = d.get("fields") or {}
        for key in NAME_FIELDS:
            add("name", _norm_name(fields.get(key)))
    return keys


def build(findings: list[ScoredInput]) -> Graph:
    """Findings marked 'not mine' are left out: they are not part of this person's footprint."""
    g = Graph()
    for f in findings:
        if f.confirmation == "rejected" or f.type == "note":
            continue
        keys = identifiers(f)
        g.reveals[f.id] = keys
        for k in keys:
            g.members.setdefault(k, set()).add(f.id)
    return g
