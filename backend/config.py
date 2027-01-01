"""Settings. Secrets come only from environment variables or the OS keyring."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BIND_HOST = "127.0.0.1"  # Never configurable: the app is local-only.
KEYRING_SERVICE = "vanishtrace"

OTP_TTL_SECONDS = 10 * 60
OTP_MAX_ATTEMPTS = 5
OTP_MAX_REQUESTS_PER_WINDOW = 3
OTP_REQUEST_WINDOW_SECONDS = 15 * 60
SESSION_TTL_SECONDS = 12 * 60 * 60
CONSENT_TTL_SECONDS = 7 * 24 * 60 * 60


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes"}


def secret(name: str) -> str | None:
    """Read a secret from the environment first, then from the OS keyring."""
    value = os.environ.get(name)
    if value:
        return value
    try:
        import keyring

        return keyring.get_password(KEYRING_SERVICE, name)
    except Exception:  # noqa: BLE001 - no keyring backend is a normal case
        return None


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("VT_DATA_DIR", "data")))
    port: int = field(default_factory=lambda: int(os.environ.get("VT_PORT", "8765")))
    # Dev mode writes emails to data/outbox instead of sending them. Anything verified this
    # way is flagged as not really verified (subject.verified_via = 'dev_outbox').
    dev_mode: bool = field(default_factory=lambda: _flag("VT_DEV_MODE"))
    smtp_host: str | None = field(default_factory=lambda: os.environ.get("VT_SMTP_HOST"))
    smtp_port: int = field(default_factory=lambda: int(os.environ.get("VT_SMTP_PORT", "587")))
    smtp_user: str | None = field(default_factory=lambda: os.environ.get("VT_SMTP_USER"))
    smtp_from: str | None = field(default_factory=lambda: os.environ.get("VT_SMTP_FROM"))

    @property
    def db_path(self) -> Path:
        return self.data_dir / "vanishtrace.db"

    @property
    def outbox_dir(self) -> Path:
        return self.data_dir / "outbox"

    @property
    def allowed_hosts(self) -> set[str]:
        # Host names only: Starlette's TrustedHostMiddleware ignores the port. This blocks
        # DNS-rebinding pages, which arrive with their own host name.
        return {"127.0.0.1", "localhost"}

    @property
    def allowed_origins(self) -> list[str]:
        # The Vite dev server, plus the app itself when it serves the built dashboard.
        return [
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            f"http://127.0.0.1:{self.port}",
            f"http://localhost:{self.port}",
        ]
