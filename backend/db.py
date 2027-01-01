"""SQLite database: schema and connection helper.

Some safety rules live in the schema itself, so no code path can skip them:
- audit_log is append-only (UPDATE and DELETE are refused by triggers).
- finding.status is one of the five allowed values.
- A finding cannot become 'erased' unless a verified action backs it.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

FINDING_STATUSES = ("found", "pending", "erased", "refused", "cannot_remove")

SCHEMA = """
CREATE TABLE IF NOT EXISTS subject (
    id            INTEGER PRIMARY KEY,
    kind          TEXT NOT NULL CHECK (kind IN ('self', 'target')),
    email         TEXT NOT NULL,
    owner_id      INTEGER REFERENCES subject(id),   -- for a target: the user who asked
    verified_at   TEXT,
    verified_via  TEXT CHECK (verified_via IN ('email_otp', 'dev_outbox')),
    created_at    TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS subject_self_email ON subject(email) WHERE kind = 'self';

CREATE TABLE IF NOT EXISTS otp (
    id          INTEGER PRIMARY KEY,
    email       TEXT NOT NULL,
    purpose     TEXT NOT NULL CHECK (purpose IN ('login', 'consent')),
    ref_id      INTEGER,                 -- consent id for purpose 'consent'
    code_hash   TEXT NOT NULL,
    attempts    INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    used_at     TEXT
);

CREATE TABLE IF NOT EXISTS session (
    token_hash  TEXT PRIMARY KEY,
    subject_id  INTEGER NOT NULL REFERENCES subject(id),
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS consent (
    id            INTEGER PRIMARY KEY,
    subject_id    INTEGER NOT NULL REFERENCES subject(id),   -- the target
    requested_by  INTEGER NOT NULL REFERENCES subject(id),   -- the self user
    scope_json    TEXT NOT NULL,       -- {"email": ..., "usernames": [...]}
    scope_text    TEXT NOT NULL,       -- the plain-English list that was emailed
    created_at    TEXT NOT NULL,
    granted_at    TEXT,
    expires_at    TEXT,
    revoked_at    TEXT,
    dev_outbox    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS scan (
    id          INTEGER PRIMARY KEY,
    subject_id  INTEGER NOT NULL REFERENCES subject(id),
    consent_id  INTEGER REFERENCES consent(id),
    mode        TEXT NOT NULL CHECK (mode IN ('self', 'target')),
    scope_json  TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'queued',
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS finding (
    id          INTEGER PRIMARY KEY,
    subject_id  INTEGER NOT NULL REFERENCES subject(id),
    scan_id     INTEGER REFERENCES scan(id),
    source      TEXT NOT NULL,
    type        TEXT NOT NULL,
    value_enc   BLOB NOT NULL,         -- encrypted with the data key
    confidence  REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    risk        REAL,
    status      TEXT NOT NULL DEFAULT 'found'
                CHECK (status IN ('found', 'pending', 'erased', 'refused', 'cannot_remove')),
    found_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS action (
    id           INTEGER PRIMARY KEY,
    finding_id   INTEGER NOT NULL REFERENCES finding(id),
    erase_type   TEXT NOT NULL CHECK (erase_type IN ('vanish', 'full')),
    status       TEXT NOT NULL,
    dry_run      INTEGER NOT NULL DEFAULT 1,
    evidence     TEXT,
    verified_at  TEXT,
    date         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY,
    ts         TEXT NOT NULL,
    actor      TEXT NOT NULL,
    event      TEXT NOT NULL,
    detail     TEXT NOT NULL,
    prev_hash  TEXT NOT NULL,
    hash       TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS audit_log_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;

CREATE TRIGGER IF NOT EXISTS audit_log_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;

CREATE TRIGGER IF NOT EXISTS finding_erased_needs_verified_action
BEFORE UPDATE OF status ON finding
WHEN NEW.status = 'erased' AND NOT EXISTS (
    SELECT 1 FROM action
    WHERE finding_id = NEW.id AND dry_run = 0 AND verified_at IS NOT NULL
)
BEGIN SELECT RAISE(ABORT, 'a finding is erased only after a verified action'); END;

CREATE TRIGGER IF NOT EXISTS finding_insert_not_erased
BEFORE INSERT ON finding WHEN NEW.status = 'erased'
BEGIN SELECT RAISE(ABORT, 'a finding is erased only after a verified action'); END;
"""


# Schema changes after Phase 1. Each entry runs once; PRAGMA user_version records progress.
MIGRATIONS: list[str] = [
    # 1: Phase 2 (Trace Finder)
    """
    ALTER TABLE scan ADD COLUMN requested_by INTEGER REFERENCES subject(id);
    ALTER TABLE scan ADD COLUMN inputs_json TEXT NOT NULL DEFAULT '{}';
    ALTER TABLE scan ADD COLUMN mock INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE scan ADD COLUMN finished_at TEXT;
    UPDATE scan SET requested_by = subject_id WHERE mode = 'self' AND requested_by IS NULL;
    UPDATE scan SET requested_by = (SELECT requested_by FROM consent c WHERE c.id = scan.consent_id)
        WHERE mode = 'target' AND requested_by IS NULL;

    -- Source-specific details (URLs, subjects, dates) are personal data: encrypted.
    ALTER TABLE finding ADD COLUMN detail_enc BLOB;
    -- Date the evidence itself carries (breach date, email date, commit date), if any.
    ALTER TABLE finding ADD COLUMN evidence_date TEXT;
    -- Username matches need the user's confirmation: 'unconfirmed', 'confirmed', 'rejected'.
    -- NULL means the finding needs no confirmation.
    ALTER TABLE finding ADD COLUMN confirmation TEXT
        CHECK (confirmation IS NULL OR confirmation IN ('unconfirmed', 'confirmed', 'rejected'));
    ALTER TABLE finding ADD COLUMN is_mock INTEGER NOT NULL DEFAULT 0;

    CREATE TABLE IF NOT EXISTS scan_source (
        id           INTEGER PRIMARY KEY,
        scan_id      INTEGER NOT NULL REFERENCES scan(id),
        source       TEXT NOT NULL,
        status       TEXT NOT NULL CHECK (status IN
                         ('queued', 'running', 'done', 'skipped', 'error', 'stopped')),
        message      TEXT,
        found        INTEGER NOT NULL DEFAULT 0,
        mock         INTEGER NOT NULL DEFAULT 0,
        started_at   TEXT,
        finished_at  TEXT
    );
    """,
    # 2: Phase 3 (risk score). finding.risk already exists (0-100).
    """
    ALTER TABLE finding ADD COLUMN risk_level TEXT
        CHECK (risk_level IS NULL OR risk_level IN ('high', 'medium', 'low'));
    -- The reasons name sites and breaches, so they are encrypted like the finding itself.
    ALTER TABLE finding ADD COLUMN risk_factors_enc BLOB;
    ALTER TABLE finding ADD COLUMN scored_at TEXT;
    """,
    # 3: Phase 4 (Vanish Erase)
    """
    CREATE TABLE IF NOT EXISTS erase_job (
        id              INTEGER PRIMARY KEY,
        subject_id      INTEGER NOT NULL REFERENCES subject(id),
        kind            TEXT NOT NULL CHECK (kind IN ('local', 'metadata')),
        plan_enc        BLOB NOT NULL,      -- paths are personal data: encrypted
        summary_json    TEXT NOT NULL,      -- counts and sizes only, no paths
        confirm_phrase  TEXT NOT NULL,
        status          TEXT NOT NULL DEFAULT 'previewed'
                        CHECK (status IN ('previewed', 'done', 'partial', 'failed', 'expired')),
        created_at      TEXT NOT NULL,
        run_at          TEXT,
        backup          TEXT CHECK (backup IS NULL OR backup IN ('copy', 'skip')),
        result_json     TEXT,               -- counts only
        result_enc      BLOB                -- per-path details: encrypted
    );
    CREATE TABLE IF NOT EXISTS erase_run (
        id           INTEGER PRIMARY KEY,
        job_id       INTEGER NOT NULL REFERENCES erase_job(id),
        dry_run      INTEGER NOT NULL,
        started_at   TEXT NOT NULL,
        summary_json TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS checklist_item (
        id          INTEGER PRIMARY KEY,
        subject_id  INTEGER NOT NULL REFERENCES subject(id),
        list        TEXT NOT NULL,
        finding_id  INTEGER NOT NULL DEFAULT 0,   -- 0 = not tied to a finding
        step        TEXT NOT NULL,
        done_at     TEXT NOT NULL,
        UNIQUE (subject_id, list, finding_id, step)
    );
    """,
    # 4: Phase 5 (Full Erase)
    """
    CREATE TABLE IF NOT EXISTS erasure_request (
        id            INTEGER PRIMARY KEY,
        subject_id    INTEGER NOT NULL REFERENCES subject(id),
        finding_id    INTEGER NOT NULL DEFAULT 0,      -- 0 = not tied to a finding
        organisation  TEXT NOT NULL,
        contact       TEXT NOT NULL DEFAULT '',
        law           TEXT NOT NULL CHECK (law IN ('gdpr', 'dpdp', 'generic')),
        letter_enc    BLOB NOT NULL,                   -- holds name and identifiers
        status        TEXT NOT NULL DEFAULT 'draft' CHECK (status IN
                          ('draft', 'sent', 'replied', 'completed', 'refused', 'cannot_remove')),
        created_at    TEXT NOT NULL,
        sent_at       TEXT,
        due_at        TEXT,
        closed_at     TEXT
    );
    CREATE TABLE IF NOT EXISTS broker_optout (
        id            INTEGER PRIMARY KEY,
        subject_id    INTEGER NOT NULL REFERENCES subject(id),
        name          TEXT NOT NULL,
        url           TEXT NOT NULL DEFAULT '',
        status        TEXT NOT NULL DEFAULT 'to_do' CHECK (status IN
                          ('to_do', 'requested', 'removed', 'refused', 'relisted')),
        requested_at  TEXT,
        follow_up_at  TEXT,
        notes_enc     BLOB,
        created_at    TEXT NOT NULL
    );
    """,
    # 5: Phase 6 (Verification)
    """
    ALTER TABLE scan ADD COLUMN rescan_of INTEGER REFERENCES scan(id);
    ALTER TABLE finding ADD COLUMN returned_at TEXT;   -- erased, then found again
    CREATE TABLE IF NOT EXISTS verification (
        id            INTEGER PRIMARY KEY,
        scan_id       INTEGER NOT NULL REFERENCES scan(id),   -- the re-scan
        base_scan_id  INTEGER NOT NULL REFERENCES scan(id),   -- the original scan
        created_at    TEXT NOT NULL,
        summary_json  TEXT NOT NULL,                          -- counts only
        details_enc   BLOB                                    -- per finding, encrypted
    );
    CREATE TABLE IF NOT EXISTS forensic_run (
        id            INTEGER PRIMARY KEY,
        subject_id    INTEGER NOT NULL REFERENCES subject(id),
        created_at    TEXT NOT NULL,
        method        TEXT NOT NULL,
        target_sha256 TEXT,
        summary_json  TEXT NOT NULL,
        results_enc   BLOB NOT NULL
    );
    """,
    # 6: Addition A (assistant: cloud opt-in)
    """
    CREATE TABLE IF NOT EXISTS assistant_setting (
        subject_id      INTEGER PRIMARY KEY REFERENCES subject(id),
        cloud_enabled   INTEGER NOT NULL DEFAULT 0,
        notice_version  TEXT,              -- the notice text the user acknowledged
        changed_at      TEXT NOT NULL
    );
    """,
    # 7: Addition B (reports). One snapshot per report; every version is rendered from it.
    """
    CREATE TABLE IF NOT EXISTS report (
        id            INTEGER PRIMARY KEY,
        subject_id    INTEGER NOT NULL REFERENCES subject(id),
        scan_id       INTEGER NOT NULL REFERENCES scan(id),
        kind          TEXT NOT NULL CHECK (kind IN ('trace', 'erase')),
        created_at    TEXT NOT NULL,
        snapshot_enc  BLOB NOT NULL,      -- personal data: encrypted
        shared_at     TEXT
    );
    """,
    # 8: Addition D (Domain Recon). Organisation exposure only; no staff profiles are stored.
    """
    CREATE TABLE IF NOT EXISTS domain (
        id            INTEGER PRIMARY KEY,
        subject_id    INTEGER NOT NULL REFERENCES subject(id),
        name          TEXT NOT NULL,
        token         TEXT NOT NULL,
        verified_at   TEXT,
        verified_via  TEXT CHECK (verified_via IS NULL
                                  OR verified_via IN ('dns_txt', 'test_domain')),
        created_at    TEXT NOT NULL,
        UNIQUE (subject_id, name)
    );
    CREATE TABLE IF NOT EXISTS domain_scan (
        id            INTEGER PRIMARY KEY,
        domain_id     INTEGER NOT NULL REFERENCES domain(id),
        status        TEXT NOT NULL DEFAULT 'queued',
        mock          INTEGER NOT NULL DEFAULT 0,
        inputs_json   TEXT NOT NULL DEFAULT '{}',
        sources_json  TEXT NOT NULL DEFAULT '{}',
        created_at    TEXT NOT NULL,
        finished_at   TEXT
    );
    CREATE TABLE IF NOT EXISTS domain_finding (
        id            INTEGER PRIMARY KEY,
        scan_id       INTEGER NOT NULL REFERENCES domain_scan(id),
        source        TEXT NOT NULL,
        category      TEXT NOT NULL,
        severity      TEXT NOT NULL CHECK (severity IN ('info', 'low', 'medium', 'high')),
        title         TEXT NOT NULL,
        detail_enc    BLOB NOT NULL,      -- already masked before storing; encrypted anyway
        fix           TEXT NOT NULL,
        evidence_date TEXT,
        found_at      TEXT NOT NULL
    );
    """,
    # 9: scheduled re-scans (a "Later" item of the plan)
    """
    CREATE TABLE IF NOT EXISTS rescan_schedule (
        id             INTEGER PRIMARY KEY,
        subject_id     INTEGER NOT NULL REFERENCES subject(id),
        scan_id        INTEGER NOT NULL UNIQUE REFERENCES scan(id),   -- the original scan
        interval_days  INTEGER NOT NULL CHECK (interval_days BETWEEN 7 AND 365),
        next_run_at    TEXT NOT NULL,
        last_run_at    TEXT,
        last_scan_id   INTEGER REFERENCES scan(id),
        last_result    TEXT,              -- counts only
        paused         INTEGER NOT NULL DEFAULT 0,
        pause_reason   TEXT,
        created_at     TEXT NOT NULL
    );
    """,
]


class Database:
    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            for number, script in enumerate(MIGRATIONS, start=1):
                if number > version:
                    conn.executescript(f"BEGIN; {script}; PRAGMA user_version = {number}; COMMIT;")

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        # One connection per request. FastAPI may open it and use it on different worker
        # threads, but never from two threads at once.
        conn = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA busy_timeout = 5000")
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")


assert all(f"'{s}'" in SCHEMA for s in FINDING_STATUSES), "schema and FINDING_STATUSES differ"
