"""Encryption of stored findings, and keyed hashing of codes and tokens.

The data key is read from VT_DATA_KEY or the OS keyring. If neither has one, a new key is
created and saved in the keyring. The key is never written to the data folder.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

from cryptography.fernet import Fernet

from .config import KEYRING_SERVICE, secret

DATA_KEY_NAME = "VT_DATA_KEY"


class KeyUnavailable(RuntimeError):
    pass


def load_or_create_data_key() -> bytes:
    existing = secret(DATA_KEY_NAME)
    if existing:
        return existing.encode()
    key = Fernet.generate_key()
    try:
        import keyring

        keyring.set_password(KEYRING_SERVICE, DATA_KEY_NAME, key.decode())
    except Exception as exc:  # noqa: BLE001
        raise KeyUnavailable(
            "No data key. Set VT_DATA_KEY or install a working OS keyring."
        ) from exc
    return key


class Crypto:
    def __init__(self, key: bytes) -> None:
        self._fernet = Fernet(key)
        # A separate key for hashing, derived so the encryption key is never used twice.
        self._mac_key = hashlib.sha256(b"vanishtrace-mac|" + key).digest()

    def encrypt(self, text: str) -> bytes:
        return self._fernet.encrypt(text.encode())

    def decrypt(self, blob: bytes) -> str:
        return self._fernet.decrypt(blob).decode()

    def mac(self, value: str) -> str:
        return hmac.new(self._mac_key, value.encode(), hashlib.sha256).hexdigest()

    def mac_matches(self, value: str, expected: str) -> bool:
        return hmac.compare_digest(self.mac(value), expected)


def new_otp_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def new_token() -> str:
    return secrets.token_urlsafe(32)
