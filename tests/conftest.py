import re

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from backend.clock import FrozenClock
from backend.config import Settings
from backend.crypto import Crypto
from backend.mailer import MemoryMailer
from backend.main import create_app

USER = "alice@example.com"
TARGET = "bob@example.com"


class Harness:
    def __init__(self, tmp_path):
        self.clock = FrozenClock()
        self.mailer = MemoryMailer()
        self.settings = Settings(data_dir=tmp_path, port=8765)
        self.app = create_app(self.settings, self.clock, self.mailer, Crypto(Fernet.generate_key()))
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


@pytest.fixture
def h(tmp_path):
    return Harness(tmp_path)
