"""Encryption at rest for secrets and optional single-user/API authentication."""

import base64
import hashlib
import hmac
import logging
import secrets
import time

from cryptography.fernet import Fernet, InvalidToken
from fastapi import Request

from app.config import get_env

logger = logging.getLogger(__name__)

ENC_PREFIX = "enc:v1:"
SESSION_COOKIE_NAME = "pricecious_session"
SESSION_MAX_AGE_SECONDS = 30 * 24 * 3600

# Process-lifetime fallback signing secret used when auth_password is set without secret_key.
_EPHEMERAL_SIGNING_SECRET = secrets.token_bytes(32)


def _derive_fernet_key(secret: str) -> bytes:
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def encrypt_secret(plaintext: str, key: str | None = None) -> str:
    if not plaintext:
        return ""
    secret = get_env().secret_key if key is None else key
    if not secret:
        return plaintext
    if plaintext.startswith(ENC_PREFIX):
        return plaintext
    token = Fernet(_derive_fernet_key(secret)).encrypt(plaintext.encode("utf-8")).decode("ascii")
    return f"{ENC_PREFIX}{token}"


def decrypt_secret(value: str, key: str | None = None) -> str:
    if not value or not value.startswith(ENC_PREFIX):
        return value
    secret = get_env().secret_key if key is None else key
    if not secret:
        logger.warning("Encrypted secret encountered but PRICECIOUS_SECRET_KEY is not set")
        return ""
    token = value.removeprefix(ENC_PREFIX).encode("ascii")
    try:
        return Fernet(_derive_fernet_key(secret)).decrypt(token).decode("utf-8")
    except InvalidToken:
        logger.warning("Failed to decrypt stored secret with configured PRICECIOUS_SECRET_KEY")
        return ""


def auth_enabled() -> bool:
    env = get_env()
    return bool(env.auth_password or env.auth_api_key or env.auth_trusted_header)


def password_login_enabled() -> bool:
    return bool(get_env().auth_password)


def verify_password(candidate: str, expected: str | None = None) -> bool:
    target = get_env().auth_password if expected is None else expected
    if not target or not candidate:
        return False
    if target.startswith(("scrypt:", "scrypt$")):
        sep = ":" if target.startswith("scrypt:") else "$"
        parts = target.split(sep, 2)
        if len(parts) != 3:
            return False
        try:
            salt = bytes.fromhex(parts[1])
            expected_digest = bytes.fromhex(parts[2])
        except ValueError:
            return False
        actual = hashlib.scrypt(candidate.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=len(expected_digest))
        return hmac.compare_digest(actual, expected_digest)
    return hmac.compare_digest(candidate.encode("utf-8"), target.encode("utf-8"))


def _signing_key() -> bytes:
    env = get_env()
    material = env.secret_key or env.auth_password or env.auth_api_key
    if material:
        return hashlib.sha256(f"pricecious-session:{material}".encode()).digest()
    return _EPHEMERAL_SIGNING_SECRET


def create_session_token(subject: str = "admin", ttl_seconds: int = SESSION_MAX_AGE_SECONDS) -> str:
    exp = int(time.time()) + ttl_seconds
    payload = f"{subject}:{exp}"
    sig = hmac.new(_signing_key(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}"


def verify_session_token(token: str | None) -> str | None:
    if not token:
        return None
    parts = token.rsplit(":", 2)
    if len(parts) != 3:
        return None
    subject, exp_str, sig = parts
    try:
        exp = int(exp_str)
    except ValueError:
        return None
    if exp < int(time.time()):
        return None
    payload = f"{subject}:{exp_str}"
    expected_sig = hmac.new(_signing_key(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        return None
    return subject


def authenticated_user(request: Request) -> str | None:
    """Return authenticated username/principal or None when auth is required and absent."""
    env = get_env()
    if not auth_enabled():
        return "anonymous"

    if env.auth_trusted_header:
        header_val = request.headers.get(env.auth_trusted_header, "").strip()
        if header_val:
            return header_val

    if env.auth_api_key:
        auth_header = request.headers.get("authorization", "")
        bearer = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else ""
        api_key = request.headers.get("x-api-key", "").strip()
        provided = bearer or api_key
        if provided and hmac.compare_digest(provided.encode("utf-8"), env.auth_api_key.encode("utf-8")):
            return "api-key"

    if env.auth_password:
        cookie = request.cookies.get(SESSION_COOKIE_NAME)
        if subject := verify_session_token(cookie):
            return subject

    return None
