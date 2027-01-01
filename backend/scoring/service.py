"""Score the findings of one scan and store the results.

Runs at the end of every scan and again whenever the user confirms or rejects a finding,
because a rejection removes links and can change other scores.
"""

from __future__ import annotations

import json
import sqlite3

from .. import audit
from ..clock import Clock, iso
from ..crypto import Crypto
from ..db import Database
from . import graph as graph_mod
from . import risk


def load_inputs(
    conn: sqlite3.Connection, crypto: Crypto, scan_id: int
) -> list[graph_mod.ScoredInput]:
    rows = conn.execute(
        "SELECT * FROM finding WHERE scan_id = ? ORDER BY id", (scan_id,)
    ).fetchall()
    return [
        graph_mod.ScoredInput(
            id=r["id"],
            source=r["source"],
            type=r["type"],
            value=crypto.decrypt(r["value_enc"]),
            detail=json.loads(crypto.decrypt(r["detail_enc"])) if r["detail_enc"] else {},
            confidence=r["confidence"],
            evidence_date=r["evidence_date"],
            confirmation=r["confirmation"],
            is_mock=bool(r["is_mock"]),
        )
        for r in rows
    ]


def analyse(findings: list[graph_mod.ScoredInput], clock: Clock):
    g = graph_mod.build(findings)
    scores = risk.score_all(findings, g, clock.now())
    return g, scores


def score_scan(db: Database, crypto: Crypto, clock: Clock, scan_id: int, actor: str) -> dict:
    with db.transaction() as conn:
        findings = load_inputs(conn, crypto, scan_id)
        _, scores = analyse(findings, clock)
        now = iso(clock.now())
        for f in findings:
            s = scores[f.id]
            conn.execute(
                "UPDATE finding SET risk = ?, risk_level = ?, risk_factors_enc = ?, scored_at = ?"
                " WHERE id = ?",
                (s.score, s.level, crypto.encrypt(json.dumps(s.to_json()["factors"])), now, f.id),
            )
        result = risk.summary(findings, scores)
        audit.record(
            conn,
            clock,
            actor,
            "scan_scored",
            scan_id=scan_id,
            levels=result["levels"],
            excluded_mock=result["excluded_mock"],
        )
    return result
