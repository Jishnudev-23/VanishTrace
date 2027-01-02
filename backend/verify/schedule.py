"""Scheduled re-scans.

A schedule re-runs exactly one original scan's scope every N days (7 to 365), using the same
path as the "Re-scan and check" button: the consent gate runs every time, so a target's scan
stops when its consent ends, and no scan can be widened.

VanishTrace is a local app with no background service: schedules run while it is running.
A run missed while it was closed happens once at the next check after start-up; the next run
is then counted from that moment, never in a burst of missed runs.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import threading
from collections.abc import Callable
from datetime import timedelta

from .. import audit
from ..clock import Clock, iso, parse
from ..db import Database

INTERVALS = (7, 14, 30, 90)
RETRY_AFTER = timedelta(hours=1)  # when a re-scan of the same scan is still running
CHECK_EVERY_SECONDS = 60
WATCH_EVERY_SECONDS = 5  # while a scheduled re-scan is running

# Friendlier text for common gate refusals. Every refusal pauses the schedule (it will not fix
# itself); only "a re-scan is already running" is retried later.
PAUSE_REASONS = {
    "consent_expired": "The target's consent has expired. Ask for a new consent.",
    "consent_revoked": "The target's consent was revoked.",
    "consent_not_found": "The consent no longer exists.",
    "not_verified": "Your sign-in email is no longer verified.",
}


class ScheduleError(ValueError):
    pass


def describe(row: sqlite3.Row, conn: sqlite3.Connection | None = None) -> dict:
    last = json.loads(row["last_result"]) if row["last_result"] else None
    if conn is not None and row["last_scan_id"] and last == {"status": "started"}:
        last = _counts(conn, row["last_scan_id"])  # the re-scan has finished since
    return {
        "id": row["id"],
        "scan_id": row["scan_id"],
        "interval_days": row["interval_days"],
        "next_run_at": row["next_run_at"],
        "last_run_at": row["last_run_at"],
        "last_scan_id": row["last_scan_id"],
        "last_result": last,
        "paused": bool(row["paused"]),
        "pause_reason": row["pause_reason"],
        "created_at": row["created_at"],
    }


def _counts(conn: sqlite3.Connection, scan_id: int) -> dict:
    """Counts from a re-scan's verification; {"status": "started"} while it still runs."""
    v = conn.execute(
        "SELECT summary_json FROM verification WHERE scan_id = ?", (scan_id,)
    ).fetchone()
    if v is None:
        return {"status": "started"}
    s = json.loads(v["summary_json"])
    return {k: s.get(k, 0) for k in ("verified_erased", "still_found", "returned", "new")}


def list_for(conn: sqlite3.Connection, user) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM rescan_schedule WHERE subject_id = ? ORDER BY id", (user["id"],)
    ).fetchall()
    return [describe(r, conn) for r in rows]


def set_schedule(
    conn: sqlite3.Connection, clock: Clock, user, scan_id: int, interval_days: int
) -> dict:
    if interval_days not in INTERVALS:
        raise ScheduleError(f"Choose one of {', '.join(map(str, INTERVALS))} days.")
    scan = conn.execute(
        "SELECT * FROM scan WHERE id = ? AND requested_by = ?", (scan_id, user["id"])
    ).fetchone()
    if scan is None:
        raise ScheduleError("No such scan.")
    root_id = scan["rescan_of"] or scan["id"]
    now = clock.now()
    next_run = iso(now + timedelta(days=interval_days))
    conn.execute(
        "INSERT INTO rescan_schedule (subject_id, scan_id, interval_days, next_run_at,"
        " created_at) VALUES (?, ?, ?, ?, ?) ON CONFLICT(scan_id) DO UPDATE SET"
        " interval_days = excluded.interval_days, next_run_at = excluded.next_run_at,"
        " paused = 0, pause_reason = NULL",
        (user["id"], root_id, interval_days, next_run, iso(now)),
    )
    audit.record(
        conn, clock, user["email"], "schedule_set", scan_id=root_id, interval_days=interval_days
    )
    return describe(
        conn.execute("SELECT * FROM rescan_schedule WHERE scan_id = ?", (root_id,)).fetchone(), conn
    )


def owned(conn: sqlite3.Connection, user, schedule_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM rescan_schedule WHERE id = ? AND subject_id = ?", (schedule_id, user["id"])
    ).fetchone()
    if row is None:
        raise ScheduleError("No such schedule.")
    return row


def pause(conn: sqlite3.Connection, clock: Clock, user, schedule_id: int, paused: bool) -> dict:
    row = owned(conn, user, schedule_id)
    next_run = row["next_run_at"]
    if not paused and parse(next_run) <= clock.now():
        next_run = iso(clock.now() + timedelta(days=row["interval_days"]))
    conn.execute(
        "UPDATE rescan_schedule SET paused = ?, pause_reason = ?, next_run_at = ? WHERE id = ?",
        (int(paused), "Paused by you." if paused else None, next_run, schedule_id),
    )
    audit.record(
        conn,
        clock,
        user["email"],
        "schedule_paused" if paused else "schedule_resumed",
        schedule_id=schedule_id,
    )
    return describe(owned(conn, user, schedule_id), conn)


def delete(conn: sqlite3.Connection, clock: Clock, user, schedule_id: int) -> None:
    owned(conn, user, schedule_id)
    conn.execute("DELETE FROM rescan_schedule WHERE id = ?", (schedule_id,))
    audit.record(conn, clock, user["email"], "schedule_deleted", schedule_id=schedule_id)


# Starter: (user row, original scan id) -> the result of the normal re-scan path.
Starter = Callable[[sqlite3.Row, int], dict]


class Scheduler:
    def __init__(
        self,
        db: Database,
        clock: Clock,
        starter: Starter,
        enabled: Callable[[], bool] = lambda: True,
    ) -> None:
        self.db, self.clock, self.starter, self.enabled = db, clock, starter, enabled
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.notify: Callable[[dict], None] | None = None  # set by the desktop app
        self._watch: dict[int, int] = {}  # running re-scan id -> checks since it ended

    def tick(self) -> list[dict]:
        """Run every schedule that is due. Returns what happened, for tests and logs."""
        if not self.enabled():  # e.g. after "delete my VanishTrace data"
            return []
        now = self.clock.now()
        with self.db.connect() as conn:
            due = conn.execute(
                "SELECT s.*, u.email FROM rescan_schedule s JOIN subject u ON u.id ="
                " s.subject_id WHERE s.paused = 0 AND s.next_run_at <= ? ORDER BY s.next_run_at",
                (iso(now),),
            ).fetchall()
        results = []
        for row in due:
            try:
                results.append(self._run_one(row))
            except Exception as exc:  # noqa: BLE001 - one broken schedule must not stop others
                with self.db.transaction() as conn:
                    conn.execute(
                        "UPDATE rescan_schedule SET next_run_at = ? WHERE id = ?",
                        (iso(self.clock.now() + RETRY_AFTER), row["id"]),
                    )
                    audit.record(
                        conn,
                        self.clock,
                        "scheduler",
                        "schedule_error",
                        schedule_id=row["id"],
                        error=type(exc).__name__,
                    )
                results.append({"schedule_id": row["id"], "outcome": "error"})
        for r in results:
            if r["outcome"] == "ran":
                self._watch[r["scan_id"]] = 0
            elif r["outcome"] == "paused":
                self._emit({"kind": "paused"})
        return results

    def _emit(self, event: dict) -> None:
        if self.notify is not None:
            with contextlib.suppress(Exception):  # a notification must never stop a schedule
                self.notify(event)

    def check_finished(self) -> None:
        """Report scheduled re-scans that have ended since the last check."""
        if not self._watch or not self.enabled():
            return
        with self.db.connect() as conn:
            for scan_id in list(self._watch):
                counts = _counts(conn, scan_id)
                if "status" not in counts:
                    del self._watch[scan_id]
                    self._emit({"kind": "finished", **counts})
                    continue
                row = conn.execute("SELECT status FROM scan WHERE id = ?", (scan_id,)).fetchone()
                if row is not None and row["status"] in ("queued", "running"):
                    continue
                # The result is stored just after the scan ends, so allow a few checks.
                self._watch[scan_id] += 1
                if self._watch[scan_id] >= 3:
                    del self._watch[scan_id]
                    self._emit({"kind": "failed"})

    def _run_one(self, row: sqlite3.Row) -> dict:
        with self.db.connect() as conn:
            user = conn.execute(
                "SELECT * FROM subject WHERE id = ?", (row["subject_id"],)
            ).fetchone()
        result = self.starter(user, row["scan_id"])
        now = self.clock.now()
        with self.db.transaction() as conn:
            if "error" not in result:
                summary = _counts(conn, result["scan_id"])
                conn.execute(
                    "UPDATE rescan_schedule SET last_run_at = ?, last_scan_id = ?,"
                    " last_result = ?, next_run_at = ? WHERE id = ?",
                    (
                        iso(now),
                        result["scan_id"],
                        json.dumps(summary),
                        iso(now + timedelta(days=row["interval_days"])),
                        row["id"],
                    ),
                )
                audit.record(
                    conn,
                    self.clock,
                    "scheduler",
                    "schedule_ran",
                    schedule_id=row["id"],
                    scan_id=result["scan_id"],
                    **summary,
                )
                return {"schedule_id": row["id"], "outcome": "ran", "scan_id": result["scan_id"]}
            reason = result.get("reason") or "refused"
            if result.get("status") != 409:
                text = PAUSE_REASONS.get(reason, result["error"])
                conn.execute(
                    "UPDATE rescan_schedule SET paused = 1, pause_reason = ? WHERE id = ?",
                    (text, row["id"]),
                )
                audit.record(
                    conn,
                    self.clock,
                    "scheduler",
                    "schedule_paused",
                    schedule_id=row["id"],
                    reason=reason,
                )
                return {"schedule_id": row["id"], "outcome": "paused", "reason": reason}
            conn.execute(
                "UPDATE rescan_schedule SET next_run_at = ? WHERE id = ?",
                (iso(now + RETRY_AFTER), row["id"]),
            )
            return {"schedule_id": row["id"], "outcome": "retry", "reason": result["error"]}

    def start_background(self) -> None:
        def loop() -> None:
            while not self._stop.wait(WATCH_EVERY_SECONDS if self._watch else CHECK_EVERY_SECONDS):
                with contextlib.suppress(Exception):  # e.g. the database is busy: try again later
                    self.tick()
                    self.check_finished()

        self.tick()  # catch up once at start-up
        self._thread = threading.Thread(target=loop, daemon=True, name="vt-scheduler")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
