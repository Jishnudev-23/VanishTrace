"""Check for a newer release, only when the user presses the button.

It asks GitHub for the latest published release and sends nothing about the user. It never
downloads or installs anything: until releases are signed, an automatic update could not be
checked properly, so the user opens the release page instead.
"""

from __future__ import annotations

import re

from . import __version__

REPO = "Jishnudev-23/VanishTrace"
API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
TAG = re.compile(r"v(\d{1,4})\.(\d{1,4})\.(\d{1,4})")


class UpdateError(RuntimeError):
    pass


def _number(text: str) -> tuple[int, ...] | None:
    m = TAG.fullmatch(text)
    return tuple(map(int, m.groups())) if m else None


def check(http_factory) -> dict:
    out = {"current": __version__, "latest": None, "newer": False, "url": None}
    try:
        with http_factory() as client:
            r = client.get(API_URL, headers={"Accept": "application/vnd.github+json"})
        if r.status_code == 404:
            return out  # nothing published yet
        if r.status_code != 200:
            raise UpdateError("GitHub did not answer properly. Try again later.")
        tag = r.json()["tag_name"]
        latest = _number(tag)
    except UpdateError:
        raise
    except Exception as exc:  # noqa: BLE001 - offline, or an unexpected answer
        raise UpdateError("Could not check for updates. Are you online?") from exc
    if latest is None:
        raise UpdateError("The latest release has an unexpected version number.")
    # The link is built here, not taken from the answer.
    return {
        **out,
        "latest": tag[1:],
        "newer": latest > _number(f"v{__version__}"),
        "url": f"https://github.com/{REPO}/releases/tag/{tag}",
    }
