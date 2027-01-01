"""Local language model access through Ollama.

Checked against the Ollama API documentation (docs/api.md, 2027-01-01):
- POST /api/chat {model, messages, tools, stream: false} returns
  {"message": {"role": "assistant", "content": ..., "tool_calls": [{"function":
  {"name": ..., "arguments": {...}}}]}}.
- Tool results are sent back as messages with role "tool" (and "tool_name").
- GET /api/tags lists installed models: {"models": [{"name": ...}]}.

Only a loopback address is accepted, so findings never leave this computer. That alone is
not enough: a signed-in Ollama can run cloud models through the same local API
(docs.ollama.com/cloud/models: "use the :cloud name, such as gemma4:cloud"; older names end
in "-cloud"). Such models are refused here. A cloud model is a separate, opt-in feature
(Addition A), not this client.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import httpx

LOOPBACK = {"127.0.0.1", "localhost", "::1"}
DEFAULT_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "llama3.1"


class LLMUnavailable(RuntimeError):
    pass


def is_cloud_model(name: str, entry: dict | None = None) -> bool:
    """True for models that run on Ollama's servers rather than this computer."""
    tag = name.rsplit(":", 1)[1].lower() if ":" in name else ""
    if tag == "cloud" or tag.endswith("-cloud"):
        return True
    # Defensive: treat any listed model that names a remote host as cloud.
    return bool(entry and (entry.get("remote_host") or entry.get("remote_model")))


@dataclass
class LLMReply:
    content: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)  # [{name, arguments}]


class LLMClient:
    model = ""

    def status(self) -> dict:
        raise NotImplementedError

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMReply:
        raise NotImplementedError


def _parse_calls(message: dict) -> list[dict]:
    calls = []
    for c in message.get("tool_calls") or []:
        fn = c.get("function") if isinstance(c, dict) else None
        if not isinstance(fn, dict):
            continue
        args = fn.get("arguments")
        calls.append(
            {"name": str(fn.get("name", "")), "arguments": args if isinstance(args, dict) else {}}
        )
    return calls


class OllamaClient(LLMClient):
    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        http: httpx.Client | None = None,
    ) -> None:
        self.base_url = (base_url or os.environ.get("VT_OLLAMA_URL") or DEFAULT_URL).rstrip("/")
        host = urlparse(self.base_url).hostname
        if host not in LOOPBACK:
            raise ValueError(
                f"The assistant only talks to a model on this computer (got {host!r})."
            )
        self.wanted = model or os.environ.get("VT_OLLAMA_MODEL") or DEFAULT_MODEL
        self.model = self.wanted
        # Small CPU-only PCs can need minutes per answer.
        self.http = http or httpx.Client(timeout=420.0)

    def _models(self) -> tuple[list[str], list[str]]:
        """(local models, cloud models) as Ollama lists them."""
        r = self.http.get(f"{self.base_url}/api/tags", timeout=5.0)
        r.raise_for_status()
        local, cloud = [], []
        for entry in r.json().get("models", []):
            name = entry.get("name") if isinstance(entry, dict) else None
            if name:
                (cloud if is_cloud_model(name, entry) else local).append(name)
        return local, cloud

    def status(self) -> dict:
        if is_cloud_model(self.wanted):
            return {
                "available": False,
                "models": [],
                "model": None,
                "error": f"'{self.wanted}' is a cloud model: it runs on Ollama's servers, so "
                "your findings would leave this computer. Choose a local model.",
            }
        try:
            models, cloud = self._models()
        except (httpx.HTTPError, ValueError) as exc:
            return {
                "available": False,
                "models": [],
                "model": None,
                "error": f"Ollama is not running at {self.base_url} ({type(exc).__name__}). "
                "Install Ollama, start it and pull a model, for example "
                f"'ollama pull {DEFAULT_MODEL}'.",
            }
        if not models:
            extra = (
                f" Cloud models ({', '.join(cloud)}) are not used, because they run on "
                "Ollama's servers."
                if cloud
                else ""
            )
            return {
                "available": False,
                "models": [],
                "model": None,
                "error": f"Ollama has no local models. Run 'ollama pull {DEFAULT_MODEL}'." + extra,
            }
        chosen = next(
            (m for m in models if m == self.wanted or m.split(":")[0] == self.wanted), models[0]
        )
        self.model = chosen
        return {"available": True, "models": models, "model": chosen, "error": None}

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMReply:
        if is_cloud_model(self.model):  # second line of defence
            raise LLMUnavailable("Refusing to send findings to a cloud model.")
        body = {
            "model": self.model,
            "messages": messages,
            "tools": tools,
            "stream": False,
            "options": {"temperature": 0.2},
        }
        try:
            r = self.http.post(f"{self.base_url}/api/chat", json=body)
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMUnavailable(f"The local model did not answer ({type(exc).__name__}).") from exc
        msg = r.json().get("message") or {}
        return LLMReply(str(msg.get("content") or ""), _parse_calls(msg))


class FakeLLM(LLMClient):
    """For tests: answers from a script. Each step is an LLMReply or a function of the
    messages so far that returns one."""

    model = "fake"

    def __init__(self, script: list[LLMReply | Callable[[list[dict]], LLMReply]]) -> None:
        self.script = list(script)
        self.seen: list[list[dict]] = []

    def status(self) -> dict:
        return {"available": True, "models": ["fake"], "model": "fake", "error": None}

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMReply:
        self.seen.append([dict(m) for m in messages])
        if not self.script:
            return LLMReply("I am not sure.")
        step = self.script.pop(0)
        return step(messages) if callable(step) else step
