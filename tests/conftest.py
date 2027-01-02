import re

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from backend.assistant.llm import FakeLLM
from backend.clock import FrozenClock
from backend.config import Settings
from backend.crypto import Crypto
from backend.mailer import MemoryMailer
from backend.main import create_app

USER = "alice@example.com"
TARGET = "bob@example.com"


@pytest.fixture(autouse=True)
def no_real_secrets(monkeypatch):
    """Tests never read real API keys from the environment or the OS keyring."""
    import os

    def env_only(name):
        return os.environ.get(name)

    for mod in ("backend.config", "backend.main", "backend.recon.hibp", "backend.recon.github"):
        monkeypatch.setattr(f"{mod}.secret", env_only)
    for name in ("VT_HIBP_API_KEY", "VT_GITHUB_TOKEN", "VT_SMTP_HOST", "VT_SMTP_PASSWORD"):
        monkeypatch.delenv(name, raising=False)


class FakeWeb:
    """Stands in for the internet. Records every request; answers from `routes`."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.routes: dict[str, tuple[int, object]] = {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        for prefix, (status, body) in self.routes.items():
            if str(request.url).startswith(prefix):
                return httpx.Response(status, json=body)
        return httpx.Response(404, json={"message": "Not Found"})

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler))


class FakeDNS:
    """Stands in for DNS: records[(name, rdtype)] = [texts]. Records every query."""

    def __init__(self):
        self.records: dict[tuple[str, str], list[str]] = {}
        self.queries: list[tuple[str, str]] = []

    def resolve(self, name: str, rdtype: str) -> list[str]:
        self.queries.append((name, rdtype))
        return list(self.records.get((name, rdtype), []))


class FakeComputer:
    """A generated test computer: browser profiles and a temp folder under tmp_path.
    Tests never point erase code at real user folders."""

    def __init__(self, root):
        from backend.erase.browsers import LocalEnv

        self.root = root
        self.running: set[str] = set()
        self.env = LocalEnv(
            platform="win32",
            local_appdata=root / "LocalAppData",
            appdata=root / "AppData",
            home=root / "home",
            temp=root / "Temp",
            processes=lambda: set(self.running),
            now=lambda: 1_800_000_000.0,
        )
        self.env.temp.mkdir(parents=True)


class Harness:
    def __init__(self, tmp_path, dev_mode=False, plugins=None, llm=None, cloud_llm=None):
        self.computer = FakeComputer(tmp_path / "computer")
        self.clock = FrozenClock()
        self.mailer = MemoryMailer(is_dev=dev_mode)
        self.web = FakeWeb()
        self.dns = FakeDNS()
        self.settings = Settings(data_dir=tmp_path / "vt-data", port=8765)
        self.crypto = Crypto(Fernet.generate_key())
        self.app = create_app(
            self.settings,
            self.clock,
            self.mailer,
            self.crypto,
            plugins=plugins,
            http_factory=self.web.client,
            inline_scans=True,
            local_env=self.computer.env,
            llm=llm or FakeLLM([]),
            cloud_llm=cloud_llm or FakeLLM([]),  # tests never reach the real cloud
            resolver=self.dns.resolve,  # tests never query real DNS
        )
        self.client = TestClient(self.app, base_url="http://127.0.0.1:8765")
        self.db = self.app.state.db

    def last_code(self, to: str) -> str:
        mail = [m for m in self.mailer.sent if m.to == to][-1]
        return re.findall(r"\b\d{6}\b", mail.body)[-1]

    def sign_in(self, email: str = USER) -> None:
        assert self.client.post("/api/auth/request-code", json={"email": email}).status_code == 200
        r = self.client.post(
            "/api/auth/verify", json={"email": email, "code": self.last_code(email)}
        )
        assert r.status_code == 200, r.text

    def granted_consent(self, usernames=("bobby", "bob_dev")) -> int:
        r = self.client.post(
            "/api/consents", json={"target_email": TARGET, "usernames": list(usernames)}
        )
        assert r.status_code == 201, r.text
        cid = r.json()["id"]
        r = self.client.post(f"/api/consents/{cid}/confirm", json={"code": self.last_code(TARGET)})
        assert r.status_code == 200, r.text
        return cid

    def scan(self, **body) -> dict:
        r = self.client.post("/api/scans", json=body)
        assert r.status_code == 201, r.text
        detail = self.client.get(f"/api/scans/{r.json()['scan_id']}")
        assert detail.status_code == 200, detail.text
        return detail.json()


@pytest.fixture
def h(tmp_path):
    return Harness(tmp_path)


@pytest.fixture
def dev_h(tmp_path):
    return Harness(tmp_path, dev_mode=True)
