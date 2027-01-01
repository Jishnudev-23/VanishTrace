"""Breach check with Have I Been Pwned, API v3.

GET https://haveibeenpwned.com/api/v3/breachedaccount/{email}?truncateResponse=false
Headers: hibp-api-key, user-agent. 200 = list of breaches, 404 = not in any breach.
Email search needs a paid key (VT_HIBP_API_KEY in the environment or OS keyring). Without a
key, or for a dev-verified subject, clearly labelled mock data is returned.

HIBP never returns passwords. VanishTrace shows only breach names, dates and the kinds of
data exposed (for example "Passwords"), never any leaked value.
"""

from __future__ import annotations

from urllib.parse import quote

import httpx

from ..config import secret
from .base import USER_AGENT, FindingDraft, Plugin, ScanContext, SourceError, clean_text

API = "https://haveibeenpwned.com/api/v3/breachedaccount/"

MOCK_BREACHES = [
    {
        "Name": "ExampleShop",
        "Title": "ExampleShop (mock)",
        "Domain": "exampleshop.example",
        "BreachDate": "2019-05-14",
        "AddedDate": "2019-07-01T00:00:00Z",
        "PwnCount": 120000,
        "DataClasses": ["Email addresses", "Names", "Passwords"],
        "IsVerified": True,
        "IsSensitive": False,
    },
    {
        "Name": "ExampleForum",
        "Title": "ExampleForum (mock)",
        "Domain": "exampleforum.example",
        "BreachDate": "2016-02-03",
        "AddedDate": "2017-01-10T00:00:00Z",
        "PwnCount": 45000,
        "DataClasses": ["Email addresses", "IP addresses", "Usernames"],
        "IsVerified": False,
        "IsSensitive": False,
    },
]


def parse_breaches(breaches: list, is_mock: bool) -> list[FindingDraft]:
    if not isinstance(breaches, list):
        raise SourceError("Unexpected response from Have I Been Pwned.")
    out = []
    for b in breaches:
        if not isinstance(b, dict):
            continue
        out.append(
            FindingDraft(
                source="hibp",
                type="breach",
                value=clean_text(b.get("Title") or b.get("Name"), 120),
                confidence=1.0 if b.get("IsVerified") else 0.7,
                evidence_date=clean_text(b.get("BreachDate"), 20) or None,
                detail={
                    "name": clean_text(b.get("Name"), 120),
                    "domain": clean_text(b.get("Domain"), 120),
                    "breach_date": clean_text(b.get("BreachDate"), 20),
                    "added_date": clean_text(b.get("AddedDate"), 30),
                    "accounts_in_breach": b.get("PwnCount"),
                    "data_classes": [clean_text(d, 60) for d in (b.get("DataClasses") or [])][:30],
                    "verified_breach": bool(b.get("IsVerified")),
                    "sensitive_breach": bool(b.get("IsSensitive")),
                },
                is_mock=is_mock,
            )
        )
    return out


class HibpPlugin(Plugin):
    name = "hibp"
    label = "Breach check (Have I Been Pwned)"
    network = True

    def run(self, ctx: ScanContext) -> list[FindingDraft]:
        key = secret("VT_HIBP_API_KEY")
        if ctx.mock or not key:
            return parse_breaches(MOCK_BREACHES, is_mock=True)
        try:
            r = ctx.http.get(
                API + quote(ctx.scope.email, safe=""),
                params={"truncateResponse": "false"},
                headers={"hibp-api-key": key, "user-agent": USER_AGENT},
            )
        except httpx.HTTPError as exc:
            raise SourceError(f"Could not reach Have I Been Pwned: {type(exc).__name__}") from exc
        if r.status_code == 404:
            return []
        if r.status_code == 401:
            raise SourceError("The Have I Been Pwned API key was refused.")
        if r.status_code == 429:
            raise SourceError(
                "Rate limited by Have I Been Pwned. "
                f"Retry after {r.headers.get('retry-after', '?')} s."
            )
        if r.status_code != 200:
            raise SourceError(f"Have I Been Pwned answered HTTP {r.status_code}.")
        return parse_breaches(r.json(), is_mock=False)

    @staticmethod
    def mock_reason() -> str | None:
        return None if secret("VT_HIBP_API_KEY") else "No VT_HIBP_API_KEY: mock data."
