"""Email (SMTP) setup from the app, for the desktop version where environment variables are
impractical.

- Host, port, user name and From address go to <data dir>/email.json (not secret).
- The password goes to the OS keyring (VT_SMTP_PASSWORD), never to the data folder.
- Environment variables still win: if VT_SMTP_HOST is set, the file is ignored.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

from .config import KEYRING_SERVICE, Settings

FILE_NAME = "email.json"
PASSWORD_NAME = "VT_SMTP_PASSWORD"  # noqa: S105 - the keyring entry name, not a password


class SetupError(ValueError):
    pass


@dataclass
class EmailConfig:
    host: str
    port: int
    user: str | None
    sender: str | None

    def validate(self) -> None:
        if not self.host or any(c in self.host for c in " /\\@:"):
            raise SetupError("Enter the mail server's host name, for example smtp.gmail.com.")
        if not 1 <= self.port <= 65535:
            raise SetupError("Port must be between 1 and 65535 (usually 587).")
        for value in (self.user, self.sender):
            if value and (len(value) > 254 or "\n" in value or "\r" in value):
                raise SetupError("User name and From address must be one short line each.")


def from_env() -> bool:
    return bool(os.environ.get("VT_SMTP_HOST"))


def apply(settings: Settings) -> None:
    """Fill the SMTP settings from the file, unless the environment already sets them."""
    if from_env():
        return
    path = settings.data_dir / FILE_NAME
    if not path.exists():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        cfg = EmailConfig(data["host"], int(data["port"]), data.get("user"), data.get("from"))
        cfg.validate()
    except (OSError, ValueError, KeyError, TypeError):
        return  # a broken file means "not configured", never a crash
    settings.smtp_host, settings.smtp_port = cfg.host, cfg.port
    settings.smtp_user, settings.smtp_from = cfg.user, cfg.sender


def save(settings: Settings, cfg: EmailConfig, password: str | None, set_password) -> None:
    if from_env():
        raise SetupError("Email is set by environment variables (VT_SMTP_HOST); change it there.")
    cfg.validate()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    (settings.data_dir / FILE_NAME).write_text(
        json.dumps({"host": cfg.host, "port": cfg.port, "user": cfg.user, "from": cfg.sender}),
        encoding="utf-8",
    )
    if password:
        set_password(password)
    apply(settings)


def keyring_set_password(password: str) -> None:
    try:
        import keyring

        keyring.set_password(KEYRING_SERVICE, PASSWORD_NAME, password)
    except Exception as exc:  # noqa: BLE001
        raise SetupError("Could not save the password in the Windows keyring.") from exc


def view(settings: Settings, has_password: bool) -> dict:
    return {
        "configured": bool(settings.smtp_host),
        "from_env": from_env(),
        "host": settings.smtp_host,
        "port": settings.smtp_port,
        "user": settings.smtp_user,
        "from": settings.smtp_from,
        "has_password": has_password,
    }
