"""Vanish Erase (basic): preview -> dry run (default) -> confirmed run -> verification.

Safety rules (VANISHTRACE_PLAN.md rule 5 and the builder instructions):
- Every run is a dry run unless the caller passes dry_run=False explicitly.
- A real run needs: a preview made in the last 15 minutes, a backup choice ("copy", or "skip"
  with an explicit acknowledgement), and the confirmation phrase typed exactly.
- Paths are re-checked right before deletion; links are never followed.
- Results count only what the check after deletion confirms. Nothing is called "erased"
  without that check, and the report never claims zero trace.
- Only the signed-in user's own device and own findings (self scans) can be erased.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from .. import audit
from ..clock import Clock, iso, parse
from ..crypto import Crypto
from ..db import Database
from ..paths import UnsafePath, check_file
from ..recon import file_meta
from . import browsers, files, local_fs, metadata_strip

PREVIEW_TTL = timedelta(minutes=15)
RECOVERY_NOTE = (
    "Deleted files can often be recovered with forensic tools until the disk space is "
    "overwritten, and SSDs make overwriting unreliable. Full Erase covers secure erase."
)


class EraseRefused(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass
class RunRequest:
    dry_run: bool = True
    confirm_text: str = ""
    backup: str | None = None  # 'copy' or 'skip'
    backup_acknowledged: bool = False


def _summary(items: list[local_fs.PlannedItem]) -> dict:
    groups: dict[str, dict] = {}
    for it in items:
        key = f"{it.label}|{it.category}"
        g = groups.setdefault(
            key, {"label": it.label, "category": it.category, "files": 0, "bytes": 0}
        )
        g["files"] += it.files
        g["bytes"] += it.bytes
    return {
        "groups": list(groups.values()),
        "files": sum(it.files for it in items),
        "bytes": sum(it.bytes for it in items),
    }


def _phrase(kind: str, files: int, verb: str | None = None) -> str:
    verb = verb or ("ERASE" if kind == "local" else "STRIP")
    return f"{verb} {files} FILE{'S' if files != 1 else ''}"


def _save_job(conn, crypto, clock, user, kind, plan, summary, verb=None) -> int:
    phrase = _phrase(kind, summary["files"], verb)
    return conn.execute(
        "INSERT INTO erase_job (subject_id, kind, plan_enc, summary_json, confirm_phrase,"
        " created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (
            user["id"],
            kind,
            crypto.encrypt(json.dumps(plan)),
            json.dumps(summary),
            phrase,
            iso(clock.now()),
        ),
    ).lastrowid


# ---- previews -------------------------------------------------------------------------------


def preview_local(
    db: Database,
    crypto: Crypto,
    clock: Clock,
    env: browsers.LocalEnv,
    user,
    selections: list[dict],
    temp: bool,
) -> dict:
    profiles = {p.label: p for p in browsers.find_profiles(env)}
    items: list[local_fs.PlannedItem] = []
    chosen_browsers: set[str] = set()
    firefox_history = False
    for sel in selections:
        prof = profiles.get(sel.get("profile", ""))
        if prof is None:
            raise EraseRefused(404, f"Browser profile not found: {sel.get('profile')}")
        cats = {c for c in sel.get("categories", []) if c in {"history", "cookies", "cache"}}
        if not cats:
            continue
        chosen_browsers.add(prof.browser)
        firefox_history |= prof.browser == "firefox" and "history" in cats
        items += browsers.plan_browser(prof, cats, env)
    if temp:
        items += browsers.plan_temp(env)

    summary = _summary(items)
    running = sorted(browsers.running_browsers(env) & chosen_browsers)
    warnings = []
    if running:
        warnings.append(
            f"Close {', '.join(browsers.LABELS[b] for b in running)} before erasing. "
            "A dry run works while it is open."
        )
    if chosen_browsers & {"chrome", "edge"}:
        warnings.append(
            "If browser sync is on, history can come back from your Google or Microsoft "
            "account. Turn sync off or clear it in the account too."
        )
    summary.update(
        warnings=warnings,
        browsers=sorted(chosen_browsers),
        firefox_history_steps=browsers.FIREFOX_HISTORY_STEPS if firefox_history else [],
        note=RECOVERY_NOTE,
    )
    plan = {"items": [it.to_json() for it in items], "browsers": sorted(chosen_browsers)}
    with db.transaction() as conn:
        job_id = _save_job(conn, crypto, clock, user, "local", plan, summary)
        audit.record(
            conn,
            clock,
            user["email"],
            "erase_previewed",
            job_id=job_id,
            kind="local",
            files=summary["files"],
        )
    return job_view(db, crypto, clock, user, job_id)


def preview_files(
    db: Database,
    crypto: Crypto,
    clock: Clock,
    env: browsers.LocalEnv,
    user,
    paths: list[str],
    overwrite: bool,
) -> dict:
    """Full Erase: selected files and folders."""
    try:
        items, problems, warnings = files.plan(paths, env)
    except local_fs.UnsafeTarget as exc:
        raise EraseRefused(422, str(exc)) from exc
    summary = _summary(items)
    summary.update(
        problems=problems,
        warnings=warnings,
        overwrite=overwrite,
        note=files.SSD_WARNING,
        source="selected",
    )
    plan = {"items": [it.to_json() for it in items], "browsers": [], "overwrite": overwrite}
    with db.transaction() as conn:
        job_id = _save_job(conn, crypto, clock, user, "local", plan, summary, verb="DELETE")
        audit.record(
            conn,
            clock,
            user["email"],
            "erase_previewed",
            job_id=job_id,
            kind="selected_files",
            files=summary["files"],
            overwrite=overwrite,
        )
    return job_view(db, crypto, clock, user, job_id)


def _self_finding(conn: sqlite3.Connection, user, finding_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT f.*, s.mode AS scan_mode FROM finding f JOIN scan s ON s.id = f.scan_id"
        " WHERE f.id = ? AND s.requested_by = ?",
        (finding_id, user["id"]),
    ).fetchone()
    if row is None:
        raise EraseRefused(404, "No such finding.")
    if row["scan_mode"] != "self" or row["subject_id"] != user["id"]:
        raise EraseRefused(403, "Erase works only on your own data, never on a target.")
    return row


def preview_metadata(
    db: Database, crypto: Crypto, clock: Clock, user, finding_ids: list[int], file_paths: list[str]
) -> dict:
    paths: dict[str, int | None] = {}
    with db.connect() as conn:
        for fid in finding_ids:
            row = _self_finding(conn, user, fid)
            if row["type"] != "file_metadata":
                raise EraseRefused(422, "Only file metadata findings can be stripped.")
            detail = json.loads(crypto.decrypt(row["detail_enc"]))
            paths[detail["path"]] = fid
    for raw in file_paths:
        paths.setdefault(raw, None)

    items, fields, problems, links = [], {}, [], {}
    for raw, fid in paths.items():
        try:
            p = check_file(raw, file_meta.ALL_SUFFIXES, file_meta.MAX_FILE_BYTES)
            personal = metadata_strip.read_personal(p)
        except (UnsafePath, metadata_strip.StripError) as exc:
            problems.append(str(exc))
            continue
        except Exception as exc:  # noqa: BLE001 - damaged file
            problems.append(f"Could not read {Path(raw).name}: {type(exc).__name__}")
            continue
        if not personal:
            problems.append(f"No personal metadata left in {p.name}.")
            continue
        items.append(
            local_fs.PlannedItem(
                str(p), "file", "metadata", p.name, str(p.parent), 1, p.stat().st_size
            )
        )
        fields[p.name] = sorted(personal)
        if fid is not None:
            links[str(p)] = fid

    summary = _summary(items)
    summary.update(
        fields=fields,
        problems=problems,
        warnings=[],
        note=(
            "JPEG and PNG are cleaned without re-compressing. Copies you already sent or "
            "uploaded keep their metadata."
        ),
    )
    plan = {"items": [it.to_json() for it in items], "findings": links}
    with db.transaction() as conn:
        job_id = _save_job(conn, crypto, clock, user, "metadata", plan, summary)
        audit.record(
            conn,
            clock,
            user["email"],
            "erase_previewed",
            job_id=job_id,
            kind="metadata",
            files=summary["files"],
        )
    return job_view(db, crypto, clock, user, job_id)


# ---- job view and run -----------------------------------------------------------------------


def _load(conn, user, job_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM erase_job WHERE id = ? AND subject_id = ?", (job_id, user["id"])
    ).fetchone()
    if row is None:
        raise EraseRefused(404, "No such erase job.")
    return row


def job_view(db: Database, crypto: Crypto, clock: Clock, user, job_id: int) -> dict:
    with db.connect() as conn:
        row = _load(conn, user, job_id)
        runs = conn.execute(
            "SELECT dry_run, started_at, summary_json FROM erase_run WHERE job_id = ? ORDER BY id",
            (job_id,),
        ).fetchall()
    plan = json.loads(crypto.decrypt(row["plan_enc"]))
    expires = parse(row["created_at"]) + PREVIEW_TTL
    return {
        "id": row["id"],
        "kind": row["kind"],
        "status": row["status"],
        "summary": json.loads(row["summary_json"]),
        "items": plan["items"],
        "confirm_phrase": row["confirm_phrase"],
        "created_at": row["created_at"],
        "expires_at": iso(expires),
        "expired": row["status"] == "previewed" and clock.now() >= expires,
        "result": json.loads(row["result_json"]) if row["result_json"] else None,
        "details": json.loads(crypto.decrypt(row["result_enc"])) if row["result_enc"] else None,
        "runs": [
            {
                "dry_run": bool(r["dry_run"]),
                "started_at": r["started_at"],
                **json.loads(r["summary_json"]),
            }
            for r in runs
        ],
    }


def _backup(items: list[local_fs.PlannedItem], dest: Path) -> int:
    copied = 0
    for i, it in enumerate(items):
        src = Path(it.path)
        target = dest / f"{i:04d}_{src.name}"
        if it.kind == "file" and src.is_file() and not src.is_symlink():
            shutil.copy2(src, target)
            copied += 1
        elif it.kind == "dir_contents" and src.is_dir():
            shutil.copytree(
                src, target, symlinks=True, dirs_exist_ok=True, ignore_dangling_symlinks=True
            )
            copied += 1
    return copied


def run(
    db: Database,
    crypto: Crypto,
    clock: Clock,
    env: browsers.LocalEnv,
    user,
    job_id: int,
    req: RunRequest,
    backup_root: Path,
) -> dict:
    with db.connect() as conn:
        row = _load(conn, user, job_id)
    if row["status"] != "previewed":
        raise EraseRefused(409, "This job has already run. Make a new preview.")
    if clock.now() >= parse(row["created_at"]) + PREVIEW_TTL:
        with db.transaction() as conn:
            conn.execute("UPDATE erase_job SET status = 'expired' WHERE id = ?", (job_id,))
        raise EraseRefused(409, "The preview is older than 15 minutes. Make a new preview.")

    plan = json.loads(crypto.decrypt(row["plan_enc"]))
    items = [local_fs.PlannedItem(**it) for it in plan["items"]]

    # Re-check every path now, for dry runs too: the dry run must show what a real run would do.
    unsafe = []
    for it in items:
        try:
            if Path(it.path).exists() or Path(it.path).is_symlink():
                local_fs.check_target(Path(it.path), Path(it.root))
        except local_fs.UnsafeTarget as exc:
            unsafe.append(str(exc))
    if unsafe:
        raise EraseRefused(409, "The files changed since the preview: " + "; ".join(unsafe[:3]))

    if req.dry_run:
        summary = {
            "would_delete_files": sum(i.files for i in items),
            "would_delete_bytes": sum(i.bytes for i in items),
            "changed": 0,
        }
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO erase_run (job_id, dry_run, started_at, summary_json)"
                " VALUES (?, 1, ?, ?)",
                (job_id, iso(clock.now()), json.dumps(summary)),
            )
            for fid in plan.get("findings", {}).values():
                conn.execute(
                    "INSERT INTO action (finding_id, erase_type, status, dry_run, evidence, date)"
                    " VALUES (?, 'vanish', 'dry_run', 1, ?, ?)",
                    (fid, json.dumps({"job_id": job_id}), iso(clock.now())),
                )
            audit.record(conn, clock, user["email"], "erase_dry_run", job_id=job_id, **summary)
        return job_view(db, crypto, clock, user, job_id)

    # ---- real run: all conditions must hold -------------------------------------------------
    if req.confirm_text != row["confirm_phrase"]:
        raise EraseRefused(400, f"Type the phrase exactly: {row['confirm_phrase']}")
    if req.backup not in ("copy", "skip"):
        raise EraseRefused(400, "Choose whether to make a backup first.")
    if req.backup == "skip" and not req.backup_acknowledged:
        raise EraseRefused(400, "Confirm that you have a backup or do not need one.")
    if row["kind"] == "local":
        running = browsers.running_browsers(env) & set(plan.get("browsers", []))
        if running:
            names = ", ".join(browsers.LABELS[b] for b in sorted(running))
            raise EraseRefused(409, f"Close {names} first, then run again.")

    backup_dir = None
    if req.backup == "copy":
        backup_dir = backup_root / f"job-{job_id}"
        backup_dir.mkdir(parents=True, exist_ok=True)
        _backup(items, backup_dir)

    if row["kind"] == "local":
        result, details = _run_local(items, bool(plan.get("overwrite")))
    else:
        result, details = _run_metadata(db, clock, items, plan.get("findings", {}), job_id)
    result["backup"] = req.backup
    result["note"] = files.SSD_WARNING if plan.get("overwrite") is not None else RECOVERY_NOTE
    if backup_dir:
        details["backup_folder"] = str(backup_dir)
    status = "done" if result["ok"] else "partial" if result["changed"] else "failed"

    with db.transaction() as conn:
        conn.execute(
            "UPDATE erase_job SET status = ?, run_at = ?, backup = ?, result_json = ?,"
            " result_enc = ? WHERE id = ?",
            (
                status,
                iso(clock.now()),
                req.backup,
                json.dumps(result),
                crypto.encrypt(json.dumps(details)),
                job_id,
            ),
        )
        conn.execute(
            "INSERT INTO erase_run (job_id, dry_run, started_at, summary_json) VALUES (?, 0, ?, ?)",
            (job_id, iso(clock.now()), json.dumps(result)),
        )
        audit.record(
            conn,
            clock,
            user["email"],
            "erase_run",
            job_id=job_id,
            status=status,
            changed=result["changed"],
            failed=result["failed"],
            remaining=result.get("remaining", 0),
        )
    return job_view(db, crypto, clock, user, job_id)


def _run_local(items: list[local_fs.PlannedItem], overwrite: bool = False) -> tuple[dict, dict]:
    res = local_fs.DeleteResult()
    for it in items:
        try:
            local_fs.delete_item(it, res, overwrite)
        except local_fs.UnsafeTarget as exc:
            res.failed.append(str(exc))
    remaining = local_fs.verify_gone(items)
    result = {
        "changed": res.deleted_files,
        "deleted_bytes": res.deleted_bytes,
        "failed": len(res.failed),
        "skipped_links": len(res.skipped_links),
        "overwritten": res.overwritten_files,
        "remaining": remaining,
        "verified": True,
        "ok": remaining == 0 and not res.failed,
    }
    return result, {"failed": res.failed[:200], "skipped_links": res.skipped_links[:200]}


def _run_metadata(db: Database, clock: Clock, items, findings: dict, job_id: int):
    cleaned, still, failed = [], {}, []
    for it in items:
        p = Path(it.path)
        try:
            metadata_strip.strip_in_place(p)
            left = metadata_strip.read_personal(p)  # verification: read the file again
        except Exception as exc:  # noqa: BLE001 - report per file, keep going
            failed.append(f"{p.name}: {type(exc).__name__}")
            left = None
        if left == {}:
            cleaned.append(p.name)
        elif left:
            still[p.name] = sorted(left)
        fid = findings.get(str(p))
        if fid is None:
            continue
        now = iso(clock.now())
        verified = left == {}
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO action (finding_id, erase_type, status, dry_run, evidence,"
                " verified_at, date) VALUES (?, 'vanish', ?, 0, ?, ?, ?)",
                (
                    fid,
                    "stripped" if verified else "not_verified",
                    json.dumps(
                        {
                            "job_id": job_id,
                            "check": "metadata re-read",
                            "remaining_fields": sorted(left or []),
                        }
                    ),
                    now if verified else None,
                    now,
                ),
            )
            if verified:  # the database trigger also refuses this without a verified action
                conn.execute("UPDATE finding SET status = 'erased' WHERE id = ?", (fid,))
    result = {
        "changed": len(cleaned),
        "failed": len(failed),
        "still_has_metadata": len(still),
        "verified": True,
        "ok": not failed and not still,
    }
    return result, {"cleaned": cleaned, "still_has": still, "failed": failed}
