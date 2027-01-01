"""Runs the recon sources for one authorized scan and stores encrypted findings.

Before each source the consent is checked again, so a consent that expires or is revoked
during a long scan stops the remaining sources. Findings store only what the source
returned; values and details are encrypted; the audit log gets counts, never values.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable

import httpx

from .. import audit
from ..auth import consent as consent_mod
from ..auth.consent import Scope
from ..clock import Clock, iso
from ..crypto import Crypto
from ..db import Database
from ..scoring.service import score_scan
from ..verify.rescan import verify_rescan
from .base import Plugin, ScanContext, ScanInputs, Skip, SourceError, clean_text
from .file_meta import FileMetaPlugin
from .github import GithubPlugin
from .hibp import HibpPlugin
from .inbox import InboxPlugin
from .maigret_source import MaigretPlugin

HttpFactory = Callable[[], httpx.Client]


def default_plugins() -> list[Plugin]:
    return [InboxPlugin(), FileMetaPlugin(), HibpPlugin(), GithubPlugin(), MaigretPlugin()]


def default_http() -> httpx.Client:
    return httpx.Client(timeout=20.0, follow_redirects=False)


def _consent_active(conn, clock: Clock, consent_id: int | None) -> bool:
    if consent_id is None:
        return True
    row = conn.execute("SELECT * FROM consent WHERE id = ?", (consent_id,)).fetchone()
    return row is not None and consent_mod.status(row, clock) == consent_mod.ACTIVE


class ScanRunner:
    def __init__(
        self,
        db: Database,
        crypto: Crypto,
        clock: Clock,
        plugins: list[Plugin] | None = None,
        http_factory: HttpFactory = default_http,
        inline: bool = False,
    ) -> None:
        self.db = db
        self.crypto = crypto
        self.clock = clock
        self.plugins = plugins if plugins is not None else default_plugins()
        self.http_factory = http_factory
        self.inline = inline  # tests run scans synchronously

    def start(self, scan_id: int) -> None:
        if self.inline:
            self.execute(scan_id)
        else:
            threading.Thread(target=self.execute, args=(scan_id,), daemon=True).start()

    def execute(self, scan_id: int) -> None:
        with self.db.connect() as conn:
            scan = conn.execute("SELECT * FROM scan WHERE id = ?", (scan_id,)).fetchone()
        if scan is None or scan["status"] != "queued":
            return
        inputs = json.loads(scan["inputs_json"] or "{}")
        actor = f"scan:{scan_id}"

        with self.db.transaction() as conn:
            conn.execute("UPDATE scan SET status = 'running' WHERE id = ?", (scan_id,))
            for plugin in self.plugins:
                conn.execute(
                    "INSERT INTO scan_source (scan_id, source, status) VALUES (?, ?, 'queued')",
                    (scan_id, plugin.name),
                )

        final = "done"
        with self.http_factory() as http:
            ctx = ScanContext(
                mode=scan["mode"],
                scope=Scope.from_json(scan["scope_json"]),
                inputs=ScanInputs(inputs.get("mbox_paths", []), inputs.get("file_paths", [])),
                mock=bool(scan["mock"]),
                clock=self.clock,
                http=http,
            )
            for plugin in self.plugins:
                with self.db.connect() as conn:
                    still_allowed = _consent_active(conn, self.clock, scan["consent_id"])
                if not still_allowed:
                    final = "stopped"
                    self._stop_remaining(scan_id, actor)
                    break
                self._run_plugin(scan, plugin, ctx, actor)

        try:
            score_scan(self.db, self.crypto, self.clock, scan_id, actor)
            if scan["rescan_of"]:
                verify_rescan(self.db, self.crypto, self.clock, scan_id, actor)
        except Exception as exc:  # noqa: BLE001 - a scoring bug must not leave the scan running
            with self.db.transaction() as conn:
                audit.record(
                    conn,
                    self.clock,
                    actor,
                    "scan_analysis_failed",
                    scan_id=scan_id,
                    error=type(exc).__name__,
                )

        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE scan SET status = ?, finished_at = ? WHERE id = ?",
                (final, iso(self.clock.now()), scan_id),
            )
            audit.record(conn, self.clock, actor, "scan_finished", scan_id=scan_id, status=final)

    def _set_source(self, scan_id: int, source: str, **fields) -> None:
        cols = ", ".join(f"{k} = ?" for k in fields)
        with self.db.transaction() as conn:
            conn.execute(
                f"UPDATE scan_source SET {cols} WHERE scan_id = ? AND source = ?",  # noqa: S608
                (*fields.values(), scan_id, source),
            )

    def _stop_remaining(self, scan_id: int, actor: str) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE scan_source SET status = 'stopped', message = ?, finished_at = ?"
                " WHERE scan_id = ? AND status = 'queued'",
                ("Consent expired or was revoked during the scan.", iso(self.clock.now()), scan_id),
            )
            audit.record(
                conn,
                self.clock,
                actor,
                "scan_stopped",
                scan_id=scan_id,
                reason="consent_no_longer_active",
            )

    def _run_plugin(self, scan, plugin: Plugin, ctx: ScanContext, actor: str) -> None:
        scan_id = scan["id"]
        if not plugin.should_run(ctx):
            reason = (
                "Only in self mode."
                if ctx.mode not in plugin.modes
                else "Nothing to check for this source."
            )
            self._set_source(scan_id, plugin.name, status="skipped", message=reason)
            return

        self._set_source(scan_id, plugin.name, status="running", started_at=iso(self.clock.now()))
        try:
            drafts = plugin.run(ctx)
        except Skip as exc:
            self._finish(scan_id, plugin.name, "skipped", clean_text(exc), 0, False, actor)
            return
        except SourceError as exc:
            self._finish(scan_id, plugin.name, "error", clean_text(exc), 0, False, actor)
            return
        except Exception as exc:  # noqa: BLE001 - one broken source must not end the scan
            self._finish(
                scan_id,
                plugin.name,
                "error",
                f"Unexpected error: {type(exc).__name__}",
                0,
                False,
                actor,
            )
            return

        now = iso(self.clock.now())
        mock = any(d.is_mock for d in drafts)
        with self.db.transaction() as conn:
            for d in drafts:
                conn.execute(
                    "INSERT INTO finding (subject_id, scan_id, source, type, value_enc,"
                    " confidence, status, found_at, detail_enc, evidence_date, confirmation,"
                    " is_mock) VALUES (?, ?, ?, ?, ?, ?, 'found', ?, ?, ?, ?, ?)",
                    (
                        scan["subject_id"],
                        scan_id,
                        d.source,
                        d.type,
                        self.crypto.encrypt(d.value),
                        max(0.0, min(1.0, d.confidence)),
                        now,
                        self.crypto.encrypt(json.dumps(d.detail)),
                        d.evidence_date,
                        "unconfirmed" if d.needs_confirmation else None,
                        int(d.is_mock),
                    ),
                )
        message = "Mock data, not real results." if mock else None
        self._finish(scan_id, plugin.name, "done", message, len(drafts), mock, actor)

    def _finish(self, scan_id, source, status, message, found, mock, actor) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE scan_source SET status = ?, message = ?, found = ?, mock = ?,"
                " finished_at = ? WHERE scan_id = ? AND source = ?",
                (status, message, found, int(mock), iso(self.clock.now()), scan_id, source),
            )
            audit.record(
                conn,
                self.clock,
                actor,
                "source_finished",
                scan_id=scan_id,
                source=source,
                status=status,
                found=found,
                mock=mock,
            )
