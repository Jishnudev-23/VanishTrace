"""FastAPI app. Local-only: binds to 127.0.0.1 and accepts only local Host headers."""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.responses import Response as RawResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__, audit, email_setup, updates
from .assistant import chat as assistant_chat
from .assistant import cloud_optin
from .assistant import instant as instant_mod
from .assistant import redact as redact_mod
from .assistant import tools as assistant_tools
from .assistant.llm import CloudOllamaClient, LLMClient, OllamaClient
from .auth import consent as consent_mod
from .auth import otp, sessions
from .auth.gate import ScanRejected, ScanRequest, authorize_scan
from .clock import Clock, iso
from .config import BIND_HOST, CONSENT_TTL_SECONDS, SESSION_TTL_SECONDS, Settings, secret
from .crypto import Crypto, load_or_create_data_key
from .db import Database
from .devices import guides as device_security
from .domains import report as domain_report
from .domains import service as domains
from .domains.verify import dns_resolver
from .erase import basic as erase_basic
from .erase import brokers, device_guides, guides, self_delete
from .erase import requests as erasure_requests
from .erase.browsers import LocalEnv, find_profiles, running_browsers
from .mailer import Mailer, MailerUnavailable, build_mailer
from .recon import guided
from .recon.base import Plugin
from .recon.runner import HttpFactory, ScanRunner, default_http
from .reports import service as reports
from .scoring import risk as risk_mod
from .scoring import service as scoring
from .verify import report as report_mod
from .verify import schedule as rescan_schedule

COOKIE = "vt_session"
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class EmailIn(BaseModel):
    email: str = Field(max_length=254)


class VerifyIn(BaseModel):
    email: str = Field(max_length=254)
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class ConsentIn(BaseModel):
    target_email: str = Field(max_length=254)
    usernames: list[str] = Field(default_factory=list, max_length=50)


class CodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class ScanIn(BaseModel):
    mode: str = Field(pattern=r"^(self|target)$")
    email: str | None = Field(default=None, max_length=254)
    usernames: list[str] = Field(default_factory=list, max_length=50)
    consent_id: int | None = None
    mbox_paths: list[str] = Field(default_factory=list, max_length=5)
    file_paths: list[str] = Field(default_factory=list, max_length=500)


class LocalSelection(BaseModel):
    profile: str = Field(max_length=200)
    categories: list[str] = Field(default_factory=list, max_length=3)


class LocalPreviewIn(BaseModel):
    selections: list[LocalSelection] = Field(default_factory=list, max_length=50)
    temp: bool = False


class MetadataPreviewIn(BaseModel):
    finding_ids: list[int] = Field(default_factory=list, max_length=500)
    file_paths: list[str] = Field(default_factory=list, max_length=500)


class RunIn(BaseModel):
    dry_run: bool = True  # a run is a dry run unless the caller says otherwise
    confirm_text: str = Field(default="", max_length=100)
    backup: str | None = Field(default=None, pattern=r"^(copy|skip)$")
    backup_acknowledged: bool = False


class ScheduleIn(BaseModel):
    scan_id: int
    interval_days: int


class SchedulePauseIn(BaseModel):
    paused: bool


class EmailSetupIn(BaseModel):
    host: str = Field(max_length=253)
    port: int = 587
    user: str | None = Field(default=None, max_length=254)
    sender: str | None = Field(default=None, max_length=254)
    password: str | None = Field(default=None, max_length=512)


class StepIn(BaseModel):
    step: str = Field(max_length=40)
    done: bool


class DraftIn(BaseModel):
    law: str = Field(pattern=r"^(gdpr|dpdp|generic)$")
    finding_id: int | None = None
    organisation: str = Field(default="", max_length=200)
    name: str = Field(default="", max_length=120)
    identifiers: list[str] = Field(default_factory=list, max_length=20)


class SaveRequestIn(BaseModel):
    law: str = Field(pattern=r"^(gdpr|dpdp|generic)$")
    finding_id: int | None = None
    organisation: str = Field(min_length=1, max_length=200)
    contact: str = Field(default="", max_length=300)
    subject: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=20000)


class RequestStatusIn(BaseModel):
    status: str = Field(pattern=r"^(draft|sent|replied|completed|refused|cannot_remove)$")
    sent_on: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class BrokerIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    url: str = Field(default="", max_length=300)


class BrokerStatusIn(BaseModel):
    status: str = Field(pattern=r"^(to_do|requested|removed|refused|relisted)$")
    notes: str | None = Field(default=None, max_length=2000)


class FilesPreviewIn(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=200)
    overwrite: bool = False


class SelfDeleteIn(BaseModel):
    dry_run: bool = True
    confirm_text: str = Field(default="", max_length=100)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    history: list[dict] = Field(default_factory=list, max_length=40)
    style: str = Field(default="simple", pattern=r"^(simple|technical)$")
    use_cloud: bool = False  # local unless the user chose the cloud for this chat
    ask_model: bool = False  # skip the instant answers and ask the model


class DesktopIn(BaseModel):
    background: bool
    notify: bool
    startup: bool | None = None  # None: leave "start with Windows" as it is


class CloudSettingIn(BaseModel):
    enabled: bool
    notice_version: str | None = Field(default=None, max_length=40)


class ReportIn(BaseModel):
    scan_id: int
    kind: str = Field(pattern=r"^(trace|erase)$")
    explain: bool = False  # optional explanation written by the local assistant


class ShareIn(BaseModel):
    recipient: str = Field(max_length=254)
    confirm: bool = False


class DomainIn(BaseModel):
    name: str = Field(min_length=3, max_length=253)


class DomainScanIn(BaseModel):
    urls: list[str] = Field(default_factory=list, max_length=20)


class ConfirmationIn(BaseModel):
    decision: str = Field(pattern=r"^(confirmed|rejected)$")


def create_app(
    settings: Settings | None = None,
    clock: Clock | None = None,
    mailer: Mailer | None = None,
    crypto: Crypto | None = None,
    plugins: list[Plugin] | None = None,
    http_factory: HttpFactory = default_http,
    inline_scans: bool = False,
    local_env: LocalEnv | None = None,
    key_remover=None,
    llm: LLMClient | None = None,
    cloud_llm: LLMClient | None = None,
    resolver=None,
    mailer_factory=build_mailer,
    set_smtp_password=email_setup.keyring_set_password,
) -> FastAPI:
    settings = settings or Settings()
    email_setup.apply(settings)  # email set up from the app (desktop), unless env vars set it
    clock = clock or Clock()
    # A holder, so email set up from the app takes effect without a restart.
    mail = SimpleNamespace(current=mailer or mailer_factory(settings))
    if key_remover is None:
        # Only a key VanishTrace loaded itself can be removed from the keyring.
        key_remover = (
            self_delete.default_key_remover
            if crypto is None
            else (lambda: "The key was supplied by the caller; nothing stored to delete.")
        )
    crypto = crypto or Crypto(load_or_create_data_key())
    database = Database(settings.db_path)
    llm_error = None
    if llm is None:
        try:
            llm = OllamaClient()
        except ValueError as exc:  # e.g. VT_OLLAMA_URL pointing off this computer
            llm_error = str(exc)
    cloud_llm = cloud_llm or CloudOllamaClient()
    resolver = resolver or dns_resolver()
    local_env = local_env or LocalEnv.from_system()
    local_env.protected.append(settings.data_dir)  # never plan VanishTrace's own data
    backup_root = settings.data_dir / "backups"
    runner = ScanRunner(database, crypto, clock, plugins, http_factory, inline=inline_scans)

    app = FastAPI(title="VanishTrace", version=__version__)
    app.state.settings = settings
    app.state.db = database
    app.state.wiped = False
    app.state.desktop = None  # the desktop app puts its tray controller here

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.allowed_hosts))
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        client = request.client.host if request.client else ""
        if client not in {"127.0.0.1", "::1", "testclient"}:
            return JSONResponse({"detail": "Local access only."}, status_code=403)
        if app.state.wiped and request.url.path.startswith("/api/"):
            if request.url.path == "/api/status":
                return JSONResponse(
                    {"wiped": True, "signed_in": False, "dev_mode": False, "consent_days": 7}
                )
            return JSONResponse(
                {
                    "detail": "VanishTrace's data was deleted. Close the app, or restart it to "
                    "start fresh."
                },
                status_code=410,
            )
        origin = request.headers.get("origin")
        if request.method in UNSAFE_METHODS and origin and origin not in settings.allowed_origins:
            return JSONResponse({"detail": "Cross-site request refused."}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    def conn() -> Iterator[sqlite3.Connection]:
        with database.connect() as c:
            yield c

    def current_user(request: Request, c: sqlite3.Connection = Depends(conn)):
        return sessions.lookup(c, crypto, clock, request.cookies.get(COOKIE))

    def require_user(user=Depends(current_user)):
        if user is None:
            raise HTTPException(401, "Sign in with your email first.")
        return user

    def send(to: str, subject: str, body: str, attachments=()) -> None:
        try:
            mail.current.send(to, subject, body, attachments)
        except MailerUnavailable as exc:
            raise HTTPException(503, str(exc)) from exc

    def email_or_422(raw: str) -> str:
        try:
            return otp.normalize_email(raw)
        except otp.InvalidEmail as exc:
            raise HTTPException(422, "That email address is not valid.") from exc

    # ---- status -----------------------------------------------------------------------

    @app.get("/api/status")
    def status(user=Depends(current_user)):
        return {
            "dev_mode": mail.current.is_dev,
            "signed_in": user is not None,
            "consent_days": CONSENT_TTL_SECONDS // 86400,
            "email_configured": getattr(mail.current, "configured", True),
        }

    # ---- email setup (desktop) -------------------------------------------------------
    # Allowed before the first sign-in (no account exists yet, so nobody else's codes can be
    # redirected), and afterwards only for a signed-in user.

    def may_set_up_email(user, c: sqlite3.Connection) -> None:
        if user is None and c.execute("SELECT 1 FROM subject LIMIT 1").fetchone():
            raise HTTPException(401, "Sign in to change the email settings.")

    @app.get("/api/setup/email")
    def email_setup_view(user=Depends(current_user), c: sqlite3.Connection = Depends(conn)):
        may_set_up_email(user, c)
        return email_setup.view(settings, bool(secret(email_setup.PASSWORD_NAME)))

    @app.post("/api/setup/email")
    def email_setup_save(
        body: EmailSetupIn, user=Depends(current_user), c: sqlite3.Connection = Depends(conn)
    ):
        may_set_up_email(user, c)
        cfg = email_setup.EmailConfig(
            body.host.strip(), body.port, body.user or None, body.sender or None
        )
        try:
            email_setup.save(settings, cfg, body.password or None, set_smtp_password)
        except email_setup.SetupError as exc:
            raise HTTPException(422, str(exc)) from exc
        mail.current = mailer_factory(settings)
        with database.transaction() as t:
            audit.record(
                t,
                clock,
                user["email"] if user else "first-run",
                "email_setup_saved",
                host=cfg.host,
                port=cfg.port,
                password_changed=bool(body.password),
            )
        return email_setup.view(
            settings, bool(body.password) or bool(secret(email_setup.PASSWORD_NAME))
        )

    @app.post("/api/setup/email/test")
    def email_setup_test(user=Depends(current_user), c: sqlite3.Connection = Depends(conn)):
        may_set_up_email(user, c)
        to = settings.smtp_from or settings.smtp_user
        if not to or "@" not in to:
            raise HTTPException(422, "Set a From address first; the test email goes there.")
        send(
            to,
            "VanishTrace test email",
            "This is a test from VanishTrace. Email is set up correctly.",
        )
        return {"sent": True, "to": to}

    # ---- desktop window: tray and notifications ------------------------------------------

    def desktop_control():
        if app.state.desktop is None:
            raise HTTPException(404, "Only available in the VanishTrace desktop app.")
        return app.state.desktop

    @app.get("/api/desktop")
    def desktop_view(user=Depends(require_user)):
        control = app.state.desktop
        if control is None:
            return {"available": False}
        return {
            "available": True,
            "tray": control.tray.ready,
            "background": control.prefs.background,
            "notify": control.prefs.notify,
            "startup": control.startup.view(),
        }

    @app.post("/api/desktop")
    def desktop_save(body: DesktopIn, user=Depends(require_user)):
        control = desktop_control()
        if body.startup is not None:
            try:
                control.startup.set(body.startup)
            except OSError as exc:
                raise HTTPException(
                    500, "Windows did not allow changing the startup entry."
                ) from exc
        control.set(body.background, body.notify)
        with database.transaction() as t:
            audit.record(
                t,
                clock,
                user["email"],
                "desktop_settings_saved",
                background=body.background,
                notify=body.notify,
                startup=control.startup.view()["enabled"],
            )
        return desktop_view(user)

    @app.post("/api/desktop/test")
    def desktop_test(user=Depends(require_user)):
        desktop_control().tray.notify("This is a test. Notifications show counts only.")
        return {"sent": True}

    @app.post("/api/updates/check")
    def updates_check(user=Depends(require_user)):
        try:
            return updates.check(http_factory)
        except updates.UpdateError as exc:
            raise HTTPException(502, str(exc)) from exc

    # ---- sign in (email OTP) ----------------------------------------------------------

    @app.post("/api/auth/request-code")
    def request_code(body: EmailIn):
        email = email_or_422(body.email)
        with database.transaction() as c:
            try:
                code = otp.issue(c, crypto, clock, email, "login")
            except otp.TooManyRequests as exc:
                raise HTTPException(429, str(exc)) from exc
            audit.record(c, clock, email, "login_code_requested")
            send(
                email,
                "Your VanishTrace sign-in code",
                f"Your VanishTrace sign-in code is {code}.\n\n"
                "It expires in 10 minutes. If you did not ask for it, ignore this email.",
            )
        return {"sent": True, "dev_outbox": mail.current.is_dev}

    @app.post("/api/auth/verify")
    def verify(body: VerifyIn, response: Response):
        email = email_or_422(body.email)
        via = "dev_outbox" if mail.current.is_dev else "email_otp"
        with database.transaction() as c:
            result = otp.check(c, crypto, clock, email, "login", body.code)
            if result == otp.OK:
                now = iso(clock.now())
                row = c.execute(
                    "SELECT id FROM subject WHERE kind = 'self' AND email = ?", (email,)
                ).fetchone()
                if row is None:
                    subject_id = c.execute(
                        "INSERT INTO subject (kind, email, verified_at, verified_via, created_at)"
                        " VALUES ('self', ?, ?, ?, ?)",
                        (email, now, via, now),
                    ).lastrowid
                else:
                    subject_id = row["id"]
                    c.execute(
                        "UPDATE subject SET verified_at = ?, verified_via = ? WHERE id = ?",
                        (now, via, subject_id),
                    )
                token = sessions.create(c, crypto, clock, subject_id)
            audit.record(
                c,
                clock,
                email,
                "login_verified" if result == otp.OK else "login_failed",
                result=result,
            )
        if result != otp.OK:
            raise HTTPException(401, _otp_message(result))
        response.set_cookie(
            COOKIE,
            token,
            httponly=True,
            samesite="strict",
            max_age=SESSION_TTL_SECONDS,
            secure=False,  # plain http on 127.0.0.1
        )
        return {"email": email, "verified_via": via}

    @app.post("/api/auth/logout")
    def logout(request: Request, response: Response):
        with database.transaction() as c:
            sessions.delete(c, crypto, request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE)
        return {"signed_out": True}

    @app.get("/api/me")
    def me(user=Depends(require_user)):
        return {
            "id": user["id"],
            "email": user["email"],
            "verified_at": user["verified_at"],
            "verified_via": user["verified_via"],
        }

    # ---- target consent ---------------------------------------------------------------

    @app.get("/api/consents")
    def list_consents(user=Depends(require_user), c: sqlite3.Connection = Depends(conn)):
        rows = c.execute(
            "SELECT * FROM consent WHERE requested_by = ? ORDER BY id DESC", (user["id"],)
        ).fetchall()
        return [consent_mod.describe(r, clock) for r in rows]

    @app.post("/api/consents", status_code=201)
    def request_consent(body: ConsentIn, user=Depends(require_user)):
        target = email_or_422(body.target_email)
        with database.transaction() as c:
            try:
                consent_id, scope, text = consent_mod.create_request(
                    c, clock, user, target, body.usernames, mail.current.is_dev
                )
                code = otp.issue(c, crypto, clock, target, "consent", consent_id)
            except consent_mod.InvalidScope as exc:
                raise HTTPException(422, str(exc)) from exc
            except otp.TooManyRequests as exc:
                raise HTTPException(429, str(exc)) from exc
            audit.record(
                c,
                clock,
                user["email"],
                "consent_requested",
                consent_id=consent_id,
                target=scope.email,
                usernames=list(scope.usernames),
            )
            send(
                target,
                "Someone asked to check your digital footprint",
                f"{text}\n\nConsent code: {code}\n(The code expires in 10 minutes.)",
            )
            row = consent_mod.get_owned(c, consent_id, user["id"])
        return consent_mod.describe(row, clock)

    @app.post("/api/consents/{consent_id}/confirm")
    def confirm_consent(consent_id: int, body: CodeIn, user=Depends(require_user)):
        with database.transaction() as c:
            row = consent_mod.get_owned(c, consent_id, user["id"])
            if row is None:
                raise HTTPException(404, "No such consent.")
            if consent_mod.status(row, clock) != consent_mod.PENDING:
                raise HTTPException(409, "This consent is not waiting for a code.")
            scope = consent_mod.Scope.from_json(row["scope_json"])
            result = otp.check(c, crypto, clock, scope.email, "consent", body.code, consent_id)
            if result == otp.OK:
                consent_mod.grant(c, clock, row, "dev_outbox" if row["dev_outbox"] else "email_otp")
            audit.record(
                c,
                clock,
                user["email"],
                "consent_granted" if result == otp.OK else "consent_code_failed",
                consent_id=consent_id,
                result=result,
            )
            row = consent_mod.get_owned(c, consent_id, user["id"])
        if result != otp.OK:
            raise HTTPException(401, _otp_message(result))
        return consent_mod.describe(row, clock)

    @app.post("/api/consents/{consent_id}/revoke")
    def revoke_consent(consent_id: int, user=Depends(require_user)):
        with database.transaction() as c:
            row = consent_mod.get_owned(c, consent_id, user["id"])
            if row is None:
                raise HTTPException(404, "No such consent.")
            consent_mod.revoke(c, clock, consent_id)
            audit.record(c, clock, user["email"], "consent_revoked", consent_id=consent_id)
            row = consent_mod.get_owned(c, consent_id, user["id"])
        return consent_mod.describe(row, clock)

    # ---- scans (gate only in Phase 1; recon plugins arrive in Phase 2) -----------------

    @app.post("/api/scans", status_code=201)
    def start_scan(body: ScanIn, user=Depends(current_user)):
        email = email_or_422(body.email) if body.email else None
        mbox = [p.strip() for p in body.mbox_paths if p.strip()]
        files = [p.strip() for p in body.file_paths if p.strip()]
        req = ScanRequest(
            body.mode, email, tuple(body.usernames), body.consent_id, bool(mbox or files)
        )
        actor = user["email"] if user is not None else "anonymous"
        with database.transaction() as c:
            try:
                ok = authorize_scan(c, clock, user, req)
            except ScanRejected as rej:
                audit.record(
                    c,
                    clock,
                    actor,
                    "scan_rejected",
                    reason=rej.reason,
                    mode=body.mode,
                    consent_id=body.consent_id,
                )
                rejected = rej
            except consent_mod.InvalidScope as exc:
                raise HTTPException(422, str(exc)) from exc
            else:
                rejected = None
                scan_id = insert_scan(c, ok, user, {"mbox_paths": mbox, "file_paths": files})
                audit.record(
                    c,
                    clock,
                    actor,
                    "scan_authorized",
                    scan_id=scan_id,
                    mode=ok.mode,
                    consent_id=ok.consent_id,
                    dev_verified=ok.dev_verified,
                )
        if rejected is not None:
            status_code = 401 if rejected.reason == "not_verified" else 403
            return JSONResponse(
                {"reason": rejected.reason, "detail": rejected.message}, status_code=status_code
            )
        runner.start(scan_id)
        return {
            "scan_id": scan_id,
            "mode": ok.mode,
            "email": ok.scope.email,
            "usernames": list(ok.scope.usernames),
            "status": "queued",
            "dev_verified": ok.dev_verified,
        }

    def insert_scan(c, ok, user, inputs: dict, rescan_of: int | None = None) -> int:
        return c.execute(
            "INSERT INTO scan (subject_id, consent_id, mode, scope_json, created_at,"
            " requested_by, inputs_json, mock, rescan_of) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                ok.subject_id,
                ok.consent_id,
                ok.mode,
                ok.scope.to_json(),
                iso(clock.now()),
                user["id"],
                json.dumps(inputs),
                int(ok.dev_verified),
                rescan_of,
            ),
        ).lastrowid

    def start_existing_scope(
        user, scan_id: int | None = None, consent_id: int | None = None
    ) -> dict:
        """Start a scan of an EXISTING scope only: re-run a scan, or scan exactly an active
        consent's scope. Used by the Re-scan button and by the assistant; nothing here can
        add an email or username. Returns {"error": ...} when refused."""
        with database.transaction() as c:
            if scan_id is not None:
                row = c.execute(
                    "SELECT * FROM scan WHERE id = ? AND requested_by = ?", (scan_id, user["id"])
                ).fetchone()
                if row is None:
                    return {"error": "No such scan.", "status": 404}
                root = row
                if row["rescan_of"]:
                    root = c.execute(
                        "SELECT * FROM scan WHERE id = ?", (row["rescan_of"],)
                    ).fetchone()
                if c.execute(
                    "SELECT 1 FROM scan WHERE rescan_of = ? AND status IN ('queued', 'running')",
                    (root["id"],),
                ).fetchone():
                    return {"error": "A re-scan of this scan is already running.", "status": 409}
                scope = consent_mod.Scope.from_json(root["scope_json"])
                inputs = json.loads(root["inputs_json"] or "{}")
                req = ScanRequest(
                    root["mode"],
                    scope.email,
                    scope.usernames,
                    root["consent_id"],
                    bool(inputs.get("mbox_paths") or inputs.get("file_paths")),
                )
                rescan_of = root["id"]
            else:
                # Full scope of the consent: no email or usernames given, so the gate uses
                # exactly what the target agreed to.
                req = ScanRequest("target", None, (), consent_id)
                inputs, rescan_of = {}, None
            try:
                ok = authorize_scan(c, clock, user, req)
            except ScanRejected as rej:
                audit.record(
                    c,
                    clock,
                    user["email"],
                    "scan_rejected",
                    reason=rej.reason,
                    mode=req.mode,
                    rescan_of=rescan_of,
                    consent_id=req.consent_id,
                )
                return {"error": rej.message, "reason": rej.reason, "status": 403}
            new_id = insert_scan(c, ok, user, inputs, rescan_of=rescan_of)
            audit.record(
                c,
                clock,
                user["email"],
                "rescan_authorized" if rescan_of else "scan_authorized",
                scan_id=new_id,
                rescan_of=rescan_of,
                consent_id=ok.consent_id,
            )
        runner.start(new_id)
        return {"scan_id": new_id, "rescan_of": rescan_of, "status": "queued"}

    # ---- Scheduled re-scans (a "Later" item) ----------------------------------------------
    # Each run goes through start_existing_scope, so the gate checks consent every time.

    def scheduled_start(user, scan_id: int) -> dict:
        return start_existing_scope(user, scan_id=scan_id)

    app.state.scheduler = rescan_schedule.Scheduler(
        database, clock, scheduled_start, enabled=lambda: not app.state.wiped
    )

    @app.get("/api/schedules")
    def schedules_list(user=Depends(require_user), c: sqlite3.Connection = Depends(conn)):
        return {
            "schedules": rescan_schedule.list_for(c, user),
            "intervals": list(rescan_schedule.INTERVALS),
        }

    @app.post("/api/schedules", status_code=201)
    def schedules_set(body: ScheduleIn, user=Depends(require_user)):
        try:
            with database.transaction() as c:
                return rescan_schedule.set_schedule(
                    c, clock, user, body.scan_id, body.interval_days
                )
        except rescan_schedule.ScheduleError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/schedules/{schedule_id}/pause")
    def schedules_pause(schedule_id: int, body: SchedulePauseIn, user=Depends(require_user)):
        try:
            with database.transaction() as c:
                return rescan_schedule.pause(c, clock, user, schedule_id, body.paused)
        except rescan_schedule.ScheduleError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.delete("/api/schedules/{schedule_id}")
    def schedules_delete(schedule_id: int, user=Depends(require_user)):
        try:
            with database.transaction() as c:
                rescan_schedule.delete(c, clock, user, schedule_id)
        except rescan_schedule.ScheduleError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"deleted": schedule_id}

    @app.post("/api/scans/{scan_id}/rescan", status_code=201)
    def rescan(scan_id: int, user=Depends(require_user)):
        """Run the same scope again (through the gate: a target needs a still-valid consent)
        and compare with the original scan."""
        result = start_existing_scope(user, scan_id=scan_id)
        if "error" in result:
            status = result.pop("status")
            if status == 403:
                return JSONResponse(
                    {"reason": result["reason"], "detail": result["error"]}, status_code=403
                )
            raise HTTPException(status, result["error"])
        return result

    def owned_scan(c: sqlite3.Connection, scan_id: int, user) -> sqlite3.Row:
        row = c.execute(
            "SELECT * FROM scan WHERE id = ? AND requested_by = ?", (scan_id, user["id"])
        ).fetchone()
        if row is None:
            raise HTTPException(404, "No such scan.")
        return row

    def scan_summary(c: sqlite3.Connection, row: sqlite3.Row) -> dict:
        scope = consent_mod.Scope.from_json(row["scope_json"])
        counts = c.execute(
            "SELECT COUNT(*) AS n, SUM(confirmation = 'unconfirmed') AS unconfirmed"
            " FROM finding WHERE scan_id = ?",
            (row["id"],),
        ).fetchone()
        return {
            "id": row["id"],
            "mode": row["mode"],
            "email": scope.email,
            "usernames": list(scope.usernames),
            "consent_id": row["consent_id"],
            "rescan_of": row["rescan_of"],
            "status": row["status"],
            "mock": bool(row["mock"]),
            "created_at": row["created_at"],
            "finished_at": row["finished_at"],
            "findings": counts["n"],
            "unconfirmed": counts["unconfirmed"] or 0,
        }

    @app.get("/api/scans")
    def list_scans(user=Depends(require_user), c: sqlite3.Connection = Depends(conn)):
        rows = c.execute(
            "SELECT * FROM scan WHERE requested_by = ? ORDER BY id DESC LIMIT 100", (user["id"],)
        ).fetchall()
        return [scan_summary(c, r) for r in rows]

    @app.get("/api/scans/{scan_id}")
    def get_scan(scan_id: int, user=Depends(require_user), c: sqlite3.Connection = Depends(conn)):
        row = owned_scan(c, scan_id, user)
        sources = c.execute(
            "SELECT source, status, message, found, mock, started_at, finished_at"
            " FROM scan_source WHERE scan_id = ? ORDER BY id",
            (scan_id,),
        ).fetchall()
        findings = c.execute(
            "SELECT * FROM finding WHERE scan_id = ? ORDER BY risk DESC, source, id", (scan_id,)
        ).fetchall()
        inputs = scoring.load_inputs(c, crypto, scan_id)
        graph, scores = scoring.analyse(inputs, clock)
        labels = {f.id: f"{f.source}: {f.value}" for f in inputs}
        return {
            **scan_summary(c, row),
            "sources": [{**dict(s), "mock": bool(s["mock"])} for s in sources],
            "findings": [finding_out(f) for f in findings],
            "risk_summary": risk_mod.summary(inputs, scores),
            "verification": verification_for(c, scan_id),
            "graph": graph.to_json(labels),
            "guided_queries": guided.queries(consent_mod.Scope.from_json(row["scope_json"])),
        }

    def verification_for(c: sqlite3.Connection, scan_id: int) -> dict | None:
        v = c.execute(
            "SELECT * FROM verification WHERE scan_id = ? ORDER BY id DESC LIMIT 1", (scan_id,)
        ).fetchone()
        if v is None:
            return None
        return {
            "base_scan_id": v["base_scan_id"],
            "created_at": v["created_at"],
            "summary": json.loads(v["summary_json"]),
            "details": json.loads(crypto.decrypt(v["details_enc"])) if v["details_enc"] else {},
        }

    def finding_out(f: sqlite3.Row) -> dict:
        return {
            "id": f["id"],
            "source": f["source"],
            "type": f["type"],
            "value": crypto.decrypt(f["value_enc"]),
            "detail": json.loads(crypto.decrypt(f["detail_enc"])) if f["detail_enc"] else {},
            "confidence": f["confidence"],
            "found_at": f["found_at"],
            "evidence_date": f["evidence_date"],
            "confirmation": f["confirmation"],
            "status": f["status"],
            "is_mock": bool(f["is_mock"]),
            "returned_at": f["returned_at"],
            # Stored numbers, so reports read the same values the dashboard shows.
            "risk": f["risk"] if f["risk"] is None else int(f["risk"]),
            "risk_level": f["risk_level"],
            "risk_factors": (
                json.loads(crypto.decrypt(f["risk_factors_enc"])) if f["risk_factors_enc"] else []
            ),
        }

    @app.post("/api/findings/{finding_id}/confirmation")
    def confirm_finding(finding_id: int, body: ConfirmationIn, user=Depends(require_user)):
        with database.transaction() as c:
            row = c.execute(
                "SELECT f.* FROM finding f JOIN scan s ON s.id = f.scan_id"
                " WHERE f.id = ? AND s.requested_by = ?",
                (finding_id, user["id"]),
            ).fetchone()
            if row is None:
                raise HTTPException(404, "No such finding.")
            if row["confirmation"] is None:
                raise HTTPException(409, "This finding does not need confirmation.")
            c.execute(
                "UPDATE finding SET confirmation = ? WHERE id = ?", (body.decision, finding_id)
            )
            audit.record(
                c,
                clock,
                user["email"],
                "finding_confirmation",
                finding_id=finding_id,
                decision=body.decision,
            )
        # A rejection removes links, so the whole scan is scored again.
        scoring.score_scan(database, crypto, clock, row["scan_id"], user["email"])
        with database.connect() as c:
            row = c.execute("SELECT * FROM finding WHERE id = ?", (finding_id,)).fetchone()
        return finding_out(row)

    # ---- audit log --------------------------------------------------------------------

    @app.get("/api/audit")
    def audit_log(user=Depends(require_user), c: sqlite3.Connection = Depends(conn)):
        ok, bad_id = audit.verify_chain(c)
        return {"chain_ok": ok, "first_bad_id": bad_id, "entries": audit.entries(c)}

    # ---- Vanish Erase (Phase 4) ----------------------------------------------------------

    def erase_call(fn, *args):
        try:
            return fn(*args)
        except erase_basic.EraseRefused as exc:
            raise HTTPException(exc.status, exc.message) from exc

    @app.get("/api/erase/local")
    def local_status(user=Depends(require_user)):
        return {
            "profiles": [
                {"label": p.label, "browser": p.browser, "name": p.name}
                for p in find_profiles(local_env)
            ],
            "running": sorted(running_browsers(local_env)),
            "temp_folder": str(local_env.temp),
        }

    @app.post("/api/erase/local/preview", status_code=201)
    def local_preview(body: LocalPreviewIn, user=Depends(require_user)):
        return erase_call(
            erase_basic.preview_local,
            database,
            crypto,
            clock,
            local_env,
            user,
            [sel.model_dump() for sel in body.selections],
            body.temp,
        )

    @app.post("/api/erase/metadata/preview", status_code=201)
    def metadata_preview(body: MetadataPreviewIn, user=Depends(require_user)):
        paths = [x.strip() for x in body.file_paths if x.strip()]
        return erase_call(
            erase_basic.preview_metadata, database, crypto, clock, user, body.finding_ids, paths
        )

    @app.get("/api/erase/jobs/{job_id}")
    def erase_job(job_id: int, user=Depends(require_user)):
        return erase_call(erase_basic.job_view, database, crypto, clock, user, job_id)

    @app.post("/api/erase/jobs/{job_id}/run")
    def erase_run(job_id: int, body: RunIn, user=Depends(require_user)):
        req = erase_basic.RunRequest(
            body.dry_run, body.confirm_text, body.backup, body.backup_acknowledged
        )
        return erase_call(
            erase_basic.run, database, crypto, clock, local_env, user, job_id, req, backup_root
        )

    @app.get("/api/erase/accounts")
    def erase_accounts(user=Depends(require_user), c: sqlite3.Connection = Depends(conn)):
        rows = c.execute(
            "SELECT f.* FROM finding f JOIN scan s ON s.id = f.scan_id"
            " WHERE s.requested_by = ? AND s.mode = 'self' AND f.subject_id = ?"
            " AND (f.type = 'account' OR (f.type = 'username_account'"
            "      AND f.confirmation = 'confirmed'))"
            " ORDER BY f.risk DESC, f.id",
            (user["id"], user["id"]),
        ).fetchall()
        out, seen = [], set()
        for r in rows:
            value = crypto.decrypt(r["value_enc"])
            if value in seen:
                continue
            seen.add(value)
            detail = json.loads(crypto.decrypt(r["detail_enc"])) if r["detail_enc"] else {}
            site = detail.get("site") or value.split(":", 1)[0]
            out.append(
                {
                    "finding_id": r["id"],
                    "site": site,
                    "value": value,
                    "status": r["status"],
                    "risk": r["risk"],
                    "risk_level": r["risk_level"],
                    "is_mock": bool(r["is_mock"]),
                    "steps_done": guides.done_steps(c, user["id"], "account", r["id"]),
                    "search_url": guides.deletion_search_url(site),
                }
            )
        return {
            "steps": [{"id": a, "title": b, "help": h} for a, b, h in guides.ACCOUNT_STEPS],
            "required": sorted(guides.REQUIRED_STEPS),
            "accounts": out,
        }

    @app.post("/api/erase/accounts/{finding_id}/steps")
    def account_step(finding_id: int, body: StepIn, user=Depends(require_user)):
        if body.step not in {a for a, _, _ in guides.ACCOUNT_STEPS}:
            raise HTTPException(422, "Unknown step.")
        with database.transaction() as c:
            row = erase_call(erase_basic._self_finding, c, user, finding_id)
            if row["type"] not in guides.ACCOUNT_TYPES:
                raise HTTPException(422, "Only account findings have a deletion checklist.")
            guides.set_step(c, clock, user, "account", body.step, body.done, finding_id)
            status = guides.sync_account_status(c, clock, user, finding_id)
            done = guides.done_steps(c, user["id"], "account", finding_id)
        return {"finding_id": finding_id, "status": status, "steps_done": done}

    @app.get("/api/guides")
    def get_guides(user=Depends(require_user), c: sqlite3.Connection = Depends(conn)):
        done = guides.done_steps(c, user["id"], "security")
        return {
            "google": guides.GOOGLE_GUIDES,
            "security": [
                {"id": a, "title": b, "help": h, "done_at": done.get(a)}
                for a, b, h in guides.SECURITY_CHECKLIST
            ],
        }

    @app.post("/api/guides/security")
    def security_step(body: StepIn, user=Depends(require_user)):
        if body.step not in {a for a, _, _ in guides.SECURITY_CHECKLIST}:
            raise HTTPException(422, "Unknown step.")
        with database.transaction() as c:
            guides.set_step(c, clock, user, "security", body.step, body.done)
        return {"step": body.step, "done": body.done}

    # ---- Full Erase (Phase 5) ------------------------------------------------------------

    def today():
        return erasure_requests.today_of(clock)

    @app.get("/api/full/laws")
    def laws(user=Depends(require_user)):
        return erasure_requests.law_options(today())

    def finding_identifiers(c, user, finding_id) -> tuple[str, list[str]]:
        row = erase_call(erase_basic._self_finding, c, user, finding_id)
        value = crypto.decrypt(row["value_enc"])
        detail = json.loads(crypto.decrypt(row["detail_enc"])) if row["detail_enc"] else {}
        org = detail.get("site") or detail.get("domain") or detail.get("name") or value
        ids = [f"{k}: {detail[k]}" for k in ("username", "url") if detail.get(k)]
        if row["type"] == "breach":
            ids.append(f"breach: {value}")
        elif row["type"] in ("account", "commit_email") and not ids:
            ids.append(value)
        return str(org).split(":", 1)[0], ids

    @app.post("/api/full/requests/draft")
    def draft_request(body: DraftIn, user=Depends(require_user)):
        org, ids = body.organisation, list(body.identifiers)
        if body.finding_id:
            with database.connect() as c:
                f_org, f_ids = finding_identifiers(c, user, body.finding_id)
            org = org or f_org
            ids = ids + [i for i in f_ids if i not in ids]
        subject, text, warnings = erasure_requests.draft_letter(
            body.law, org, body.name, user["email"], ids, today()
        )
        return {"organisation": org, "subject": subject, "body": text, "warnings": warnings}

    @app.post("/api/full/requests", status_code=201)
    def save_request(body: SaveRequestIn, user=Depends(require_user)):
        with database.transaction() as c:
            if body.finding_id:
                erase_call(erase_basic._self_finding, c, user, body.finding_id)
            rid = erasure_requests.create(
                c,
                crypto,
                clock,
                user,
                body.finding_id or 0,
                body.organisation,
                body.contact,
                body.law,
                body.subject,
                body.body,
            )
            row = c.execute("SELECT * FROM erasure_request WHERE id = ?", (rid,)).fetchone()
        return erasure_requests.describe(row, crypto, today())

    @app.get("/api/full/requests")
    def list_requests(user=Depends(require_user), c: sqlite3.Connection = Depends(conn)):
        rows = c.execute(
            "SELECT * FROM erasure_request WHERE subject_id = ? ORDER BY id DESC", (user["id"],)
        ).fetchall()
        return [erasure_requests.describe(r, crypto, today()) for r in rows]

    @app.post("/api/full/requests/{request_id}/status")
    def request_status(request_id: int, body: RequestStatusIn, user=Depends(require_user)):
        from datetime import date as _date

        with database.transaction() as c:
            row = c.execute(
                "SELECT * FROM erasure_request WHERE id = ? AND subject_id = ?",
                (request_id, user["id"]),
            ).fetchone()
            if row is None:
                raise HTTPException(404, "No such request.")
            sent_on = _date.fromisoformat(body.sent_on) if body.sent_on else None
            erasure_requests.update_status(c, clock, user, row, body.status, sent_on)
            row = c.execute("SELECT * FROM erasure_request WHERE id = ?", (request_id,)).fetchone()
        return erasure_requests.describe(row, crypto, today())

    @app.get("/api/full/brokers")
    def list_brokers(user=Depends(require_user), c: sqlite3.Connection = Depends(conn)):
        rows = c.execute(
            "SELECT * FROM broker_optout WHERE subject_id = ? ORDER BY id", (user["id"],)
        ).fetchall()
        return [brokers.describe(r, crypto, today()) for r in rows]

    @app.post("/api/full/brokers", status_code=201)
    def add_broker(body: BrokerIn, user=Depends(require_user)):
        with database.transaction() as c:
            try:
                bid = brokers.add(c, clock, user, body.name, body.url)
            except brokers.BrokerError as exc:
                raise HTTPException(422, str(exc)) from exc
            row = c.execute("SELECT * FROM broker_optout WHERE id = ?", (bid,)).fetchone()
        return brokers.describe(row, crypto, today())

    @app.post("/api/full/brokers/{broker_id}/status")
    def broker_status(broker_id: int, body: BrokerStatusIn, user=Depends(require_user)):
        with database.transaction() as c:
            row = c.execute(
                "SELECT * FROM broker_optout WHERE id = ? AND subject_id = ?",
                (broker_id, user["id"]),
            ).fetchone()
            if row is None:
                raise HTTPException(404, "No such broker entry.")
            brokers.set_status(c, crypto, clock, user, row, body.status, body.notes)
            row = c.execute("SELECT * FROM broker_optout WHERE id = ?", (broker_id,)).fetchone()
        return brokers.describe(row, crypto, today())

    @app.post("/api/full/files/preview", status_code=201)
    def files_preview(body: FilesPreviewIn, user=Depends(require_user)):
        return erase_call(
            erase_basic.preview_files,
            database,
            crypto,
            clock,
            local_env,
            user,
            [p for p in body.paths if p.strip()],
            body.overwrite,
        )

    @app.get("/api/full/devices")
    def devices(user=Depends(require_user)):
        return {"before": device_guides.BEFORE_ANY_WIPE, "guides": device_guides.GUIDES}

    @app.get("/api/full/self-delete")
    def self_delete_preview(user=Depends(require_user)):
        return self_delete.preview(settings)

    @app.post("/api/full/self-delete")
    def self_delete_run(body: SelfDeleteIn, request: Request):
        # Signed-in check without a request-long database connection: the database file
        # must not be held open while it is deleted.
        with database.connect() as c:
            user = sessions.lookup(c, crypto, clock, request.cookies.get(COOKIE))
            if user is None:
                raise HTTPException(401, "Sign in with your email first.")
            email = user["email"]
            if body.dry_run or body.confirm_text != self_delete.PHRASE:
                audit.record(c, clock, email, "self_delete_dry_run")
        if body.dry_run:
            return {"dry_run": True, **self_delete.preview(settings)}
        if body.confirm_text != self_delete.PHRASE:
            raise HTTPException(400, f"Type the phrase exactly: {self_delete.PHRASE}")
        result = self_delete.run(settings, key_remover)
        if result["ok"]:
            app.state.wiped = True
            if app.state.desktop is not None:
                with contextlib.suppress(OSError):
                    app.state.desktop.startup.set(False)
        return {"dry_run": False, **result}

    # ---- Verification and report (Phase 6) ---------------------------------------------

    @app.get("/api/verify/cases")
    def cases(user=Depends(require_user), c: sqlite3.Connection = Depends(conn)):
        rows = c.execute(
            "SELECT * FROM scan WHERE requested_by = ? AND rescan_of IS NULL ORDER BY id DESC",
            (user["id"],),
        ).fetchall()
        out = []
        for r in rows:
            n = c.execute("SELECT COUNT(*) FROM scan WHERE rescan_of = ?", (r["id"],)).fetchone()
            out.append({**scan_summary(c, r), "rescans": n[0]})
        return out

    @app.get("/api/verify/report/{scan_id}")
    def case_report(
        scan_id: int, user=Depends(require_user), c: sqlite3.Connection = Depends(conn)
    ):
        try:
            return report_mod.build(c, crypto, user, scan_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.post("/api/verify/forensic", status_code=201)
    async def import_forensic(request: Request):
        raw = await request.body()
        if len(raw) > 2_000_000:
            raise HTTPException(413, "The results file is too large.")
        try:
            data = json.loads(raw)
            clean = report_mod.validate_forensic(data)
        except (ValueError, json.JSONDecodeError) as exc:
            raise HTTPException(422, str(exc)) from exc
        with database.transaction() as c:
            user = sessions.lookup(c, crypto, clock, request.cookies.get(COOKIE))
            if user is None:
                raise HTTPException(401, "Sign in with your email first.")
            summary = {
                "found": clean["found"],
                "total": clean["total"],
                "searched_at": clean["searched_at"],
                "markers": [
                    {k: m[k] for k in ("label", "erase_with", "found", "hits")}
                    for m in clean["markers"]
                ],
            }
            fid = c.execute(
                "INSERT INTO forensic_run (subject_id, created_at, method, target_sha256,"
                " summary_json, results_enc) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    user["id"],
                    iso(clock.now()),
                    clean["method"],
                    clean["target_sha256"],
                    json.dumps(summary),
                    crypto.encrypt(json.dumps(data)),
                ),
            ).lastrowid
            audit.record(
                c,
                clock,
                user["email"],
                "forensic_imported",
                forensic_id=fid,
                found=clean["found"],
                total=clean["total"],
                method=clean["method"],
            )
        return {
            "id": fid,
            **summary,
            "method": clean["method"],
            "target_sha256": clean["target_sha256"],
        }

    # ---- AI assistant (Phase 7) ----------------------------------------------------------

    def cloud_info(c: sqlite3.Connection, user) -> dict:
        setting = cloud_optin.get(c, user)
        configured = bool(getattr(cloud_llm, "key", True))
        return {**setting, "configured": configured, "provider": "Ollama cloud (ollama.com)"}

    @app.get("/api/assistant/status")
    def assistant_status(user=Depends(require_user), c: sqlite3.Connection = Depends(conn)):
        local = (
            {"available": False, "models": [], "model": None, "error": llm_error}
            if llm is None
            else llm.status()
        )
        return {**local, "local_only": True, "cloud": cloud_info(c, user)}

    @app.post("/api/assistant/cloud")
    def assistant_cloud(body: CloudSettingIn, user=Depends(require_user)):
        with database.transaction() as c:
            try:
                cloud_optin.set_enabled(c, clock, user, body.enabled, body.notice_version)
            except PermissionError as exc:
                raise HTTPException(400, str(exc)) from exc
            return cloud_info(c, user)

    @app.post("/api/assistant/chat")
    def assistant(body: ChatIn, user=Depends(require_user)):
        with database.connect() as c:
            ctx = assistant_tools.ToolContext(
                c,
                crypto,
                clock,
                user,
                scan_starter=lambda **kw: start_existing_scope(user, **kw),
            )
            # Common questions are answered from the database: no model, nothing sent.
            quick = None if body.ask_model else instant_mod.answer(ctx, body.message)
            if quick:
                return {
                    "reply": quick.reply,
                    "guard_note": None,
                    "proposals": quick.proposals,
                    "tools_used": [],
                    "refused": [],
                    "model": None,
                    "cloud": False,
                    "instant": True,
                }
            if body.use_cloud:
                if not cloud_optin.get(c, user)["enabled"]:
                    raise HTTPException(
                        403,
                        "The cloud model is off. Switch it on first, after reading what is sent.",
                    )
                status = cloud_llm.status()
                if not status["available"]:
                    raise HTTPException(503, status["error"])
                # Everything sent to the cloud goes through the redactor.
                model = redact_mod.RedactingLLM(cloud_llm, redact_mod.for_user(c, crypto, user))
            else:
                if llm is None:
                    raise HTTPException(503, llm_error or "No local model configured.")
                status = llm.status()
                if not status["available"]:
                    raise HTTPException(503, status["error"])
                model = llm
            result = assistant_chat.run(model, ctx, body.history, body.message, body.style)
            if body.use_cloud:
                audit.record(
                    c,
                    clock,
                    user["email"],
                    "assistant_cloud_used",
                    model=status["model"],
                    redacted=len(model.redactor.to_value),
                )
        return {
            "reply": result.reply,
            "guard_note": result.guard_note,
            "proposals": result.proposals,
            "tools_used": result.tool_log,
            "refused": result.refused,
            "model": status["model"],
            "cloud": body.use_cloud,
            "instant": False,
        }

    # ---- Reports (Addition B) ------------------------------------------------------------

    def report_call(fn, *args):
        try:
            return fn(*args)
        except reports.ReportError as exc:
            raise HTTPException(exc.status, exc.message) from exc

    @app.get("/api/reports")
    def list_reports(user=Depends(require_user), c: sqlite3.Connection = Depends(conn)):
        rows = c.execute(
            "SELECT * FROM report WHERE subject_id = ? ORDER BY id DESC", (user["id"],)
        ).fetchall()
        return {
            "warning": reports.EXPORT_WARNING,
            "reports": [reports.describe(c, crypto, r) for r in rows],
        }

    @app.post("/api/reports", status_code=201)
    def create_report(body: ReportIn, user=Depends(require_user)):
        with database.transaction() as c:
            # Explanations use only the local model: report data never goes to the cloud.
            return report_call(
                reports.create, c, crypto, clock, user, body.scan_id, body.kind, llm, body.explain
            )

    @app.get("/api/reports/{report_id}/{version}.{fmt}")
    def export_report(
        report_id: int, version: str, fmt: str, acknowledge: int = 0, user=Depends(require_user)
    ):
        if version not in ("simple", "technical"):
            raise HTTPException(404, "Version must be simple or technical.")
        if acknowledge != 1:
            # The dashboard shows the warning and then asks again with acknowledge=1.
            raise HTTPException(428, reports.EXPORT_WARNING)
        with database.transaction() as c:
            data, media, filename = report_call(
                reports.export, c, crypto, clock, user, report_id, version, fmt
            )
        return RawResponse(
            data,
            media_type=media,
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
            },
        )

    @app.post("/api/reports/{report_id}/share")
    def share_report(report_id: int, body: ShareIn, user=Depends(require_user)):
        if not body.confirm:
            raise HTTPException(400, "Confirm sending the report.")
        with database.transaction() as c:
            to, attachments = report_call(
                reports.share_target, c, crypto, clock, user, report_id, body.recipient
            )
            send(
                to,
                "Your VanishTrace report",
                f"{user['email']} ran a VanishTrace check of your digital footprint with your "
                "consent. The report is attached in a simple and a technical version.\n\n"
                "It contains personal data about you. If you did not expect this email, you can "
                "ignore it.",
                attachments,
            )
        return {"sent_to": to}

    @app.delete("/api/reports/{report_id}")
    def delete_report(report_id: int, user=Depends(require_user)):
        with database.transaction() as c:
            report_call(reports.delete, c, clock, user, report_id)
        return {"deleted": report_id}

    # ---- Domain Recon (Addition D) -------------------------------------------------------

    from .config import secret as _secret

    domain_runner = domains.DomainRunner(
        database,
        crypto,
        clock,
        resolver,
        http_factory,
        lambda: _secret("VT_GITHUB_TOKEN"),
        inline=inline_scans,
    )

    def domain_call(fn, *args):
        try:
            return fn(*args)
        except domains.DomainRefused as exc:
            if exc.status in (401, 403):
                return JSONResponse(
                    {"reason": exc.reason, "detail": exc.message}, status_code=exc.status
                )
            raise HTTPException(exc.status, exc.message) from exc

    @app.get("/api/domains")
    def list_domains(user=Depends(require_user), c: sqlite3.Connection = Depends(conn)):
        rows = c.execute(
            "SELECT * FROM domain WHERE subject_id = ? ORDER BY id", (user["id"],)
        ).fetchall()
        out = []
        for r in rows:
            scans = c.execute(
                "SELECT id, status, created_at FROM domain_scan WHERE domain_id = ?"
                " ORDER BY id DESC",
                (r["id"],),
            ).fetchall()
            out.append({**domains.describe_domain(r), "scans": [dict(x) for x in scans]})
        return out

    @app.post("/api/domains", status_code=201)
    def add_domain(body: DomainIn, user=Depends(require_user)):
        with database.transaction() as c:
            return domain_call(domains.add_domain, c, clock, user, body.name)

    @app.post("/api/domains/{domain_id}/verify")
    def verify_domain(domain_id: int, user=Depends(require_user)):
        with database.transaction() as c:
            return domain_call(domains.verify_domain, c, clock, user, domain_id, resolver)

    @app.post("/api/domains/{domain_id}/scans", status_code=201)
    def scan_domain(domain_id: int, body: DomainScanIn, user=Depends(current_user)):
        try:
            scan_id = domain_runner.start(
                user, domain_id, [u.strip() for u in body.urls if u.strip()]
            )
        except domains.DomainRefused as exc:
            with database.transaction() as c:
                audit.record(
                    c,
                    clock,
                    user["email"] if user else "anonymous",
                    "domain_scan_rejected",
                    domain_id=domain_id,
                    reason=exc.reason,
                )
            return JSONResponse(
                {"reason": exc.reason, "detail": exc.message}, status_code=exc.status
            )
        return {"scan_id": scan_id, "status": "queued"}

    @app.get("/api/domains/scans/{scan_id}")
    def domain_scan(
        scan_id: int, user=Depends(require_user), c: sqlite3.Connection = Depends(conn)
    ):
        return domain_call(domains.scan_view, c, crypto, user, scan_id)

    @app.get("/api/domains/scans/{scan_id}/report.{fmt}")
    def domain_scan_report(
        scan_id: int,
        fmt: str,
        acknowledge: int = 0,
        user=Depends(require_user),
        c: sqlite3.Connection = Depends(conn),
    ):
        if acknowledge != 1:
            raise HTTPException(428, reports.EXPORT_WARNING)
        view = domain_call(domains.scan_view, c, crypto, user, scan_id)
        if fmt == "html":
            data, media = domain_report.render_html(view).encode("utf-8"), "text/html"
        elif fmt == "pdf":
            data, media = domain_report.render_pdf(view), "application/pdf"
        else:
            raise HTTPException(404, "Format must be html or pdf.")
        audit.record(c, clock, user["email"], "domain_report_exported", scan_id=scan_id, format=fmt)
        return RawResponse(
            data,
            media_type=media,
            headers={
                "Content-Disposition": f'attachment; filename="vanishtrace-domain-{scan_id}.{fmt}"',
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
            },
        )

    # ---- Secure your devices (Addition E-lite) -------------------------------------------
    # Guidance and links to each platform's own pages only. VanishTrace never sees, asks for
    # or stores device names, locations or account data; only ticked step ids are kept.

    @app.get("/api/devices/guide")
    def devices_guide(user=Depends(require_user), c: sqlite3.Connection = Depends(conn)):
        done = guides.done_steps(c, user["id"], device_security.CHECKLIST)
        return {"platforms": device_security.catalogue(done)}

    @app.post("/api/devices/checklist")
    def devices_checklist(body: StepIn, user=Depends(require_user)):
        if body.step not in device_security.STEP_IDS:
            raise HTTPException(422, "Unknown step.")
        with database.transaction() as c:
            guides.set_step(c, clock, user, device_security.CHECKLIST, body.step, body.done)
        return {"step": body.step, "done": body.done}

    dist = Path(__file__).resolve().parent.parent / "frontend" / "dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="dashboard")

    return app


def _otp_message(result: str) -> str:
    return {
        otp.NO_CODE: "No active code. Ask for a new one.",
        otp.EXPIRED: "That code has expired. Ask for a new one.",
        otp.LOCKED: "Too many wrong tries. Ask for a new code.",
        otp.WRONG: "That code is not right.",
    }.get(result, "Verification failed.")


def run() -> None:
    import uvicorn

    settings = Settings()
    local_env = None
    test_computer = os.environ.get("VT_TEST_COMPUTER")
    if test_computer:
        # Dev-only: point Vanish Erase at a generated test computer (tools/make_test_computer.py)
        # instead of this PC's real browser profiles and temp folder.
        if not settings.dev_mode:
            raise SystemExit("VT_TEST_COMPUTER works only together with VT_DEV_MODE=1.")
        root = Path(test_computer).resolve()
        local_env = LocalEnv(
            platform="win32",
            local_appdata=root / "LocalAppData",
            appdata=root / "AppData",
            home=root / "home",
            temp=root / "Temp",
            processes=set,  # the real browsers on this PC are irrelevant to the test computer
        )
        print(f"Vanish Erase is using the TEST computer at {root}", flush=True)  # noqa: T201
    app = create_app(settings, local_env=local_env)
    app.state.scheduler.start_background()  # schedules run while VanishTrace is running
    uvicorn.run(app, host=BIND_HOST, port=settings.port)
