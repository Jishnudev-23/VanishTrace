"""Guided search queries for the user to open manually. VanishTrace fetches nothing here;
it only builds links from the authorized scope."""

from __future__ import annotations

from urllib.parse import quote_plus

from ..auth.consent import Scope

ENGINES = {
    "Google": "https://www.google.com/search?q={q}",
    "Bing": "https://www.bing.com/search?q={q}",
    "DuckDuckGo": "https://duckduckgo.com/?q={q}",
}


def queries(scope: Scope) -> list[dict[str, str]]:
    items: list[tuple[str, str]] = [
        (f'"{scope.email}"', "Pages that mention the email address"),
        (f'"{scope.email}" filetype:pdf', "PDF documents with the email address"),
        (f'"{scope.email}" site:pastebin.com', "Paste sites with the email address"),
    ]
    for name in scope.usernames:
        items += [
            (f'"{name}"', f"Pages that mention the username {name}"),
            (f'"{name}" (profile OR user OR member)', f"Profile pages for {name}"),
        ]
    out = []
    for query, why in items:
        for engine, tpl in ENGINES.items():
            out.append(
                {
                    "engine": engine,
                    "query": query,
                    "purpose": why,
                    "url": tpl.format(q=quote_plus(query)),
                }
            )
    return out
