"""Redaction for the opt-in cloud model.

Before anything is sent to a cloud model, personal details are replaced with placeholders
such as [EMAIL_1] or [NAME_2]. The mapping stays on this computer; replies are turned back
into real values only for display. Tool calls the cloud model makes are also restored
locally before the tool runs.

Two layers:
1. Known values: the user's email, every email and username in the user's scan scopes, and
   every finding value and detail string. These are replaced wherever they appear.
2. Patterns: any other email address, link, IP address, phone number, file path or @handle.

Redaction is automatic and can miss something unusual; the opt-in notice says so.
"""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from ..crypto import Crypto
from .llm import LLMClient, LLMReply

PATTERNS: list[tuple[str, re.Pattern]] = [
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("URL", re.compile(r"\b(?:https?://|www\.)[^\s\"'<>]+", re.IGNORECASE)),
    (
        "PATH",
        re.compile(
            r"(?:[A-Za-z]:\\\\?|\\\\\\\\)[^\s\"'<>]+|(?<![\w.])/(?:home|Users|mnt|media|"
            r"var|tmp|etc)/[^\s\"'<>]+"
        ),
    ),
    ("IP", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
    ("PHONE", re.compile(r"(?<!\w)\+?\d[\d\s().-]{7,}\d(?!\w)")),
    ("HANDLE", re.compile(r"(?<![\w@])@[A-Za-z0-9_]{3,30}\b")),
]
PLACEHOLDER = re.compile(r"\[(?:EMAIL|URL|PATH|IP|PHONE|HANDLE|NAME|USER|VALUE)_\d+\]")
MIN_KNOWN_LEN = 4  # shorter strings ("ok", "US") would damage ordinary text


class Redactor:
    def __init__(self) -> None:
        self.to_token: dict[str, str] = {}
        self.to_value: dict[str, str] = {}
        self.counts: dict[str, int] = {}
        self.known: list[tuple[str, str]] = []  # (value, kind), longest first

    def add_known(self, value: Any, kind: str) -> None:
        text = str(value or "").strip()
        if len(text) >= MIN_KNOWN_LEN and not text.isdigit() and not PLACEHOLDER.fullmatch(text):
            self.known.append((text, kind))
            escaped = json.dumps(text)[1:-1]  # how the value looks inside JSON tool results
            if escaped != text:
                self.known.append((escaped, kind))

    def _token(self, value: str, kind: str) -> str:
        try:
            plain = json.loads(f'"{value}"') if "\\" in value else value
        except json.JSONDecodeError:
            plain = value
        value = plain
        key = value.lower()
        if key not in self.to_token:
            self.counts[kind] = self.counts.get(kind, 0) + 1
            token = f"[{kind}_{self.counts[kind]}]"
            self.to_token[key] = token
            self.to_value[token] = value
        return self.to_token[key]

    def redact(self, text: str) -> str:
        if not text:
            return text
        for value, kind in sorted(set(self.known), key=lambda x: -len(x[0])):
            pattern = re.compile(re.escape(value), re.IGNORECASE)
            text = pattern.sub(lambda m, v=value, k=kind: self._token(v, k), text)
        for kind, pattern in PATTERNS:
            text = pattern.sub(
                lambda m, k=kind: (
                    m.group(0) if PLACEHOLDER.fullmatch(m.group(0)) else self._token(m.group(0), k)
                ),
                text,
            )
        return text

    def restore(self, text: str) -> str:
        return PLACEHOLDER.sub(lambda m: self.to_value.get(m.group(0), m.group(0)), text or "")

    def restore_obj(self, obj: Any) -> Any:
        if isinstance(obj, str):
            return self.restore(obj)
        if isinstance(obj, dict):
            return {k: self.restore_obj(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self.restore_obj(v) for v in obj]
        return obj


def _strings(obj: Any):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)


def for_user(conn: sqlite3.Connection, crypto: Crypto, user) -> Redactor:
    """A redactor that knows every personal value VanishTrace holds for this user."""
    r = Redactor()
    r.add_known(user["email"], "EMAIL")
    for row in conn.execute("SELECT scope_json FROM scan WHERE requested_by = ?", (user["id"],)):
        scope = json.loads(row["scope_json"])
        r.add_known(scope.get("email"), "EMAIL")
        for name in scope.get("usernames", []):
            r.add_known(name, "USER")
    for row in conn.execute(
        "SELECT f.value_enc, f.detail_enc FROM finding f JOIN scan s ON s.id = f.scan_id"
        " WHERE s.requested_by = ?",
        (user["id"],),
    ):
        r.add_known(crypto.decrypt(row["value_enc"]), "VALUE")
        if row["detail_enc"]:
            for text in _strings(json.loads(crypto.decrypt(row["detail_enc"]))):
                r.add_known(text, "VALUE")
    return r


class RedactingLLM(LLMClient):
    """Wraps a cloud client: everything sent is redacted, everything received is restored."""

    def __init__(self, inner: LLMClient, redactor: Redactor) -> None:
        self.inner = inner
        self.redactor = redactor
        self.model = inner.model

    def status(self) -> dict:
        return self.inner.status()

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMReply:
        sent = []
        for m in messages:
            m2 = dict(m)
            m2["content"] = self.redactor.redact(str(m.get("content", "")))
            if m.get("tool_calls"):
                m2["tool_calls"] = json.loads(self.redactor.redact(json.dumps(m["tool_calls"])))
            sent.append(m2)
        reply = self.inner.chat(sent, tools)
        return LLMReply(
            self.redactor.restore(reply.content),
            [
                {"name": c["name"], "arguments": self.redactor.restore_obj(c["arguments"])}
                for c in reply.tool_calls
            ],
        )
