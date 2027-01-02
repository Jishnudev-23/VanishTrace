"""Email sending for one-time codes.

- SMTP when VT_SMTP_HOST is set (password from VT_SMTP_PASSWORD or the OS keyring).
- Dev outbox when VT_DEV_MODE=1: each email is written to data/outbox as a .eml file.
  Verification through the outbox proves nothing about the mailbox, so it is flagged.
- Otherwise sending fails with a clear message instead of pretending to work.
"""

from __future__ import annotations

import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from pathlib import Path

from .config import Settings, secret


class MailerUnavailable(RuntimeError):
    pass


@dataclass
class SentMail:
    to: str
    subject: str
    body: str
    attachments: tuple = ()  # (filename, bytes, maintype, subtype)


def _attach(msg: EmailMessage, attachments) -> None:
    for filename, data, maintype, subtype in attachments:
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=filename)


class Mailer:
    is_dev = False

    def send(self, to: str, subject: str, body: str, attachments=()) -> None:
        raise NotImplementedError


class NotConfiguredMailer(Mailer):
    configured = False

    def send(self, to: str, subject: str, body: str, attachments=()) -> None:
        raise MailerUnavailable(
            "Email is not set up. Set VT_SMTP_HOST, VT_SMTP_USER, VT_SMTP_FROM and "
            "VT_SMTP_PASSWORD (or store the password in the OS keyring), or run with "
            "VT_DEV_MODE=1 for local testing."
        )


class SmtpMailer(Mailer):
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def send(self, to: str, subject: str, body: str, attachments=()) -> None:
        s = self.settings
        msg = EmailMessage()
        msg["From"] = s.smtp_from or s.smtp_user or "vanishtrace@localhost"
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)
        _attach(msg, attachments)
        try:
            with smtplib.SMTP(s.smtp_host or "", s.smtp_port, timeout=20) as smtp:
                smtp.starttls(context=ssl.create_default_context())
                password = secret("VT_SMTP_PASSWORD")
                if s.smtp_user and password:
                    smtp.login(s.smtp_user, password)
                smtp.send_message(msg)
        except (OSError, smtplib.SMTPException) as exc:
            raise MailerUnavailable(f"Could not send email: {type(exc).__name__}") from exc


class DevOutboxMailer(Mailer):
    is_dev = True

    def __init__(self, outbox: Path) -> None:
        self.outbox = outbox

    def send(self, to: str, subject: str, body: str, attachments=()) -> None:
        import time

        self.outbox.mkdir(parents=True, exist_ok=True)
        msg = EmailMessage()
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)
        _attach(msg, attachments)
        name = f"{time.time_ns()}.eml"
        (self.outbox / name).write_bytes(bytes(msg))


class MemoryMailer(Mailer):
    """For tests."""

    def __init__(self, is_dev: bool = False) -> None:
        self.sent: list[SentMail] = []
        self.is_dev = is_dev

    def send(self, to: str, subject: str, body: str, attachments=()) -> None:
        self.sent.append(SentMail(to, subject, body, tuple(attachments)))


def build_mailer(settings: Settings) -> Mailer:
    if settings.smtp_host:
        return SmtpMailer(settings)
    if settings.dev_mode:
        return DevOutboxMailer(settings.outbox_dir)
    return NotConfiguredMailer()
