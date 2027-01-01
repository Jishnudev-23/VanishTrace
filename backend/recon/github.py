"""Public GitHub: commits that expose the email, and accounts for the listed usernames.

- GET /search/commits?q=author-email:{email}   (public commits whose author email matches)
- GET /users/{username} and /users/{username}/repos   (public profile and repositories)

Works without a token (low rate limit); VT_GITHUB_TOKEN raises it. A username match is only a
match of the name, so it stays "unconfirmed" until the user confirms it. Profile location is
not read.
"""

from __future__ import annotations

from urllib.parse import quote

import httpx

from ..config import secret
from .base import USER_AGENT, FindingDraft, Plugin, ScanContext, SourceError, clean_text

API = "https://api.github.com"


def _headers() -> dict[str, str]:
    h = {
        "Accept": "application/vnd.github+json",
        "User-Agent": USER_AGENT,
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = secret("VT_GITHUB_TOKEN")
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def _get(ctx: ScanContext, path: str, **params) -> httpx.Response:
    try:
        r = ctx.http.get(API + path, params=params or None, headers=_headers())
    except httpx.HTTPError as exc:
        raise SourceError(f"Could not reach GitHub: {type(exc).__name__}") from exc
    if r.status_code in (403, 429):
        raise SourceError("GitHub rate limit reached. Set VT_GITHUB_TOKEN or try later.")
    return r


def commits_to_findings(email: str, payload: dict, is_mock: bool) -> list[FindingDraft]:
    repos: dict[str, dict] = {}
    for item in payload.get("items", []) if isinstance(payload, dict) else []:
        author = (item.get("commit") or {}).get("author") or {}
        if str(author.get("email", "")).lower() != email.lower():
            continue
        repo = clean_text((item.get("repository") or {}).get("full_name"), 140)
        if not repo:
            continue
        date = clean_text(author.get("date"), 30)[:10] or None
        entry = repos.setdefault(repo, {"count": 0, "first": date, "example": "", "names": set()})
        entry["count"] += 1
        entry["names"].add(clean_text(author.get("name"), 80))
        if date and (entry["first"] is None or date < entry["first"]):
            entry["first"] = date
        entry["example"] = entry["example"] or clean_text(item.get("html_url"), 300)
    return [
        FindingDraft(
            source="github",
            type="commit_email",
            value=repo,
            confidence=0.9,
            evidence_date=info["first"],
            detail={
                "commits_seen": info["count"],
                "example_commit": info["example"],
                "author_names": sorted(n for n in info["names"] if n),
                "search_total": payload.get("total_count"),
            },
            is_mock=is_mock,
        )
        for repo, info in sorted(repos.items())
    ]


def user_to_finding(user: dict, repos: list, is_mock: bool) -> FindingDraft:
    login = clean_text(user.get("login"), 60)
    url = clean_text(user.get("html_url") or f"https://github.com/{login}", 200)
    return FindingDraft(
        source="github",
        type="username_account",
        value=f"GitHub: {url}",
        confidence=0.5,
        evidence_date=clean_text(user.get("created_at"), 30)[:10] or None,
        detail={
            "username": login,
            "url": url,
            "display_name": clean_text(user.get("name"), 100),
            "blog": clean_text(user.get("blog"), 200),
            "created_at": clean_text(user.get("created_at"), 30),
            "public_repos": user.get("public_repos"),
            "repos": [clean_text(r.get("full_name"), 140) for r in repos if isinstance(r, dict)][
                :100
            ],
        },
        needs_confirmation=True,
        is_mock=is_mock,
    )


def _mock(ctx: ScanContext) -> list[FindingDraft]:
    email = ctx.scope.email
    payload = {
        "total_count": 1,
        "items": [
            {
                "html_url": "https://github.com/example/demo-repo/commit/0000000",
                "repository": {"full_name": "example/demo-repo (mock)"},
                "commit": {
                    "author": {
                        "name": "Demo Person",
                        "email": email,
                        "date": "2021-03-04T10:00:00Z",
                    }
                },
            }
        ],
    }
    out = commits_to_findings(email, payload, is_mock=True)
    for name in ctx.scope.usernames:
        user = {
            "login": name,
            "html_url": f"https://github.com/{name}",
            "created_at": "2018-06-01T00:00:00Z",
            "public_repos": 1,
            "name": "Demo Person",
        }
        out.append(user_to_finding(user, [{"full_name": f"{name}/dotfiles (mock)"}], True))
    return out


class GithubPlugin(Plugin):
    name = "github"
    label = "Public GitHub (commits and accounts)"
    network = True

    def run(self, ctx: ScanContext) -> list[FindingDraft]:
        if ctx.mock:
            return _mock(ctx)
        out: list[FindingDraft] = []
        r = _get(ctx, "/search/commits", q=f"author-email:{ctx.scope.email}", per_page=100)
        if r.status_code == 200:
            out += commits_to_findings(ctx.scope.email, r.json(), is_mock=False)
        elif r.status_code != 422:  # 422: GitHub refused the query (e.g. odd address)
            raise SourceError(f"GitHub commit search answered HTTP {r.status_code}.")

        for name in ctx.scope.usernames:
            r = _get(ctx, f"/users/{quote(name, safe='')}")
            if r.status_code == 404:
                continue
            if r.status_code != 200:
                raise SourceError(f"GitHub user lookup answered HTTP {r.status_code}.")
            user = r.json()
            repos_r = _get(ctx, f"/users/{quote(name, safe='')}/repos", per_page=100, type="owner")
            repos = repos_r.json() if repos_r.status_code == 200 else []
            out.append(user_to_finding(user, repos if isinstance(repos, list) else [], False))
        return out
