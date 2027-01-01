"""Recon plugin interface. One plugin per source.

A plugin receives only the authorized scope (the gate has already run) and returns finding
drafts. It never decides scope itself, never follows usernames it discovers, and treats
everything it reads as untrusted data.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import httpx

from ..auth.consent import Scope
from ..clock import Clock

USER_AGENT = "VanishTrace/0.1 (local privacy tool)"
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_text(value: Any, limit: int = 300) -> str:
    """Untrusted text from a source: drop control characters and cap the length."""
    text = _CONTROL.sub("", str(value or "")).strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


@dataclass
class FindingDraft:
    source: str
    type: str
    value: str
    confidence: float
    evidence_date: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)
    needs_confirmation: bool = False
    is_mock: bool = False


@dataclass
class ScanInputs:
    mbox_paths: list[str] = field(default_factory=list)
    file_paths: list[str] = field(default_factory=list)

    def is_empty(self) -> bool:
        return not self.mbox_paths and not self.file_paths


@dataclass
class ScanContext:
    mode: str  # 'self' or 'target'
    scope: Scope
    inputs: ScanInputs
    mock: bool  # dev-verified subjects get mock data from network sources
    clock: Clock
    http: httpx.Client


class Skip(Exception):
    """The source did not run, for a reason the user should see (no key, not installed)."""


class SourceError(Exception):
    """The source ran and failed (rate limit, bad key, timeout)."""


class Plugin:
    name = "base"
    label = "Base"
    modes: tuple[str, ...] = ("self", "target")
    network = False

    def should_run(self, ctx: ScanContext) -> bool:
        """False means the source has nothing to do for this scan (not an error)."""
        return ctx.mode in self.modes

    def run(self, ctx: ScanContext) -> list[FindingDraft]:
        raise NotImplementedError


def iso_date(value: datetime | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    return clean_text(value, 40) or None
