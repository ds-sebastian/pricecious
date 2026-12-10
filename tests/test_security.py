import hashlib
import os

from app.config import reset_env
from app.security import (
    create_session_token,
    decrypt_secret,
    encrypt_secret,
    verify_password,
    verify_session_token,
)


def test_secret_encryption_roundtrip_and_plaintext_compat():
    assert encrypt_secret("sk-plain", key="") == "sk-plain"
    assert decrypt_secret("sk-plain", key="my-passphrase") == "sk-plain"

    encrypted = encrypt_secret("sk-secret-123", key="my-passphrase")
    assert encrypted.startswith("enc:v1:")
    assert "sk-secret-123" not in encrypted
    assert decrypt_secret(encrypted, key="my-passphrase") == "sk-secret-123"
    assert decrypt_secret(encrypted, key="wrong-key") == ""


def test_password_verification_supports_plain_and_scrypt(monkeypatch):
    monkeypatch.setenv("PRICECIOUS_AUTH_PASSWORD", "hunter2")
    reset_env()
    assert verify_password("hunter2") is True
    assert verify_password("wrong") is False

    salt = os.urandom(16)
    digest = hashlib.scrypt(b"topsecret", salt=salt, n=16384, r=8, p=1, dklen=32)
    hashed = f"scrypt:{salt.hex()}:{digest.hex()}"
    assert verify_password("topsecret", expected=hashed) is True
    assert verify_password("nope", expected=hashed) is False


def test_session_token_roundtrip_and_expiry(monkeypatch):
    monkeypatch.setenv("PRICECIOUS_SECRET_KEY", "signing-secret")
    reset_env()
    token = create_session_token("admin", ttl_seconds=60)
    assert verify_session_token(token) == "admin"
    assert verify_session_token(token + "tamper") is None

    expired = create_session_token("admin", ttl_seconds=-5)
    assert verify_session_token(expired) is None
