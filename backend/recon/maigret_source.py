"""Username search with Maigret (https://github.com/soxoj/maigret), run as a separate process.

Checked against maigret 0.6.8: `-J simple` writes `report_<username>_simple.json` into the
`--folderoutput` folder. It is an object keyed by site name, holding only CLAIMED accounts;
each value has `url_user` and `status` {site_name, url, status, confidence, tags}.

Safety: `--no-recursion` stops Maigret from searching usernames it discovers (they are
outside the consent), and `--no-extracting` stops it from pulling profile data from pages.
Every match stays "unconfirmed" until the user confirms it.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess  # noqa: S404 - fixed argument list, no shell
import sys
import tempfile
from pathlib import Path

from .base import FindingDraft, Plugin, ScanContext, Skip, SourceError, clean_text

TIMEOUT_SECONDS = 15 * 60
CONFIDENCE = {"high": 0.7, "medium": 0.5, "low": 0.3}

MOCK_REPORT = {
    "ExampleForum": {
        "url_user": "https://exampleforum.example/u/{u}",
        "status": {
            "site_name": "ExampleForum",
            "url": "https://exampleforum.example/u/{u}",
            "status": "Claimed",
            "confidence": "high",
            "tags": ["forum"],
        },
    },
    "ExamplePhotos": {
        "url_user": "https://examplephotos.example/{u}",
        "status": {
            "site_name": "ExamplePhotos",
            "url": "https://examplephotos.example/{u}",
            "status": "Claimed",
            "confidence": "medium",
            "tags": ["photo"],
        },
    },
}


def maigret_command() -> list[str] | None:
    exe = shutil.which("maigret")
    if exe:
        return [exe]
    # In the packaged desktop app sys.executable is VanishTrace.exe itself: "-m maigret" would
    # start a second copy of the app, so only an installed maigret command is used there.
    if not getattr(sys, "frozen", False) and importlib.util.find_spec("maigret") is not None:
        return [sys.executable, "-m", "maigret"]
    return None


def parse_report(username: str, report: dict, is_mock: bool = False) -> list[FindingDraft]:
    findings = []
    if not isinstance(report, dict):
        raise SourceError("Maigret report is not a JSON object.")
    for site, data in report.items():
        if not isinstance(data, dict):
            continue
        status = data.get("status") if isinstance(data.get("status"), dict) else {}
        if str(status.get("status", "Claimed")).lower() != "claimed":
            continue
        url = clean_text(data.get("url_user") or status.get("url"), 300)
        level = str(status.get("confidence") or "low").lower()
        findings.append(
            FindingDraft(
                source="maigret",
                type="username_account",
                value=f"{clean_text(site, 80)}: {url}",
                confidence=CONFIDENCE.get(level, 0.3),
                detail={
                    "site": clean_text(site, 80),
                    "url": url,
                    "username": username,
                    "maigret_confidence": level,
                    "tags": [clean_text(t, 40) for t in (status.get("tags") or [])][:10],
                },
                needs_confirmation=True,
                is_mock=is_mock,
            )
        )
    return findings


class MaigretPlugin(Plugin):
    name = "maigret"
    label = "Username search (Maigret)"
    network = True

    def should_run(self, ctx: ScanContext) -> bool:
        return bool(ctx.scope.usernames)

    def run(self, ctx: ScanContext) -> list[FindingDraft]:
        if ctx.mock:
            out: list[FindingDraft] = []
            for name in ctx.scope.usernames:
                report = json.loads(json.dumps(MOCK_REPORT).replace("{u}", name))
                out += parse_report(name, report, is_mock=True)
            return out

        command = maigret_command()
        if command is None:
            raise Skip("Maigret is not installed. Install it with requirements-maigret.txt.")

        findings: list[FindingDraft] = []
        for name in ctx.scope.usernames:  # validated by the consent rules: [A-Za-z0-9._-]
            findings += self._run_one(command, name)
        return findings

    def _run_one(self, command: list[str], username: str) -> list[FindingDraft]:
        with tempfile.TemporaryDirectory(prefix="vt-maigret-") as tmp:
            args = [
                *command,
                username,
                "-J",
                "simple",
                "--folderoutput",
                tmp,
                "--no-recursion",
                "--no-extracting",
                "--no-color",
                "--no-progressbar",
            ]
            try:
                proc = subprocess.run(  # noqa: S603 - fixed args, validated username
                    args,
                    cwd=tmp,
                    capture_output=True,
                    text=True,
                    timeout=TIMEOUT_SECONDS,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise SourceError(f"Maigret timed out for {username}.") from exc
            reports = list(Path(tmp).glob("report_*_simple.json"))
            if not reports:
                tail = clean_text((proc.stderr or proc.stdout)[-300:], 300)
                raise SourceError(f"Maigret wrote no report (exit {proc.returncode}). {tail}")
            try:
                report = json.loads(reports[0].read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise SourceError("Maigret report is not valid JSON.") from exc
        return parse_report(username, report)
