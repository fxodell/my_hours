"""Two-factor sign-in with an authenticator app (TOTP, RFC 6238) and one-time backup codes.

TOTP is implemented with the standard library (HMAC-SHA1, 30-second steps, 6 digits), which is what
Google Authenticator, Microsoft Authenticator, 1Password and similar apps expect.

The shared secret is stored encrypted (Fernet, key derived from SECRET_KEY). Changing SECRET_KEY
therefore makes every enrolled authenticator invalid: users then need an admin to reset their 2FA.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

import segno
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings

ISSUER = "MyHours"
STEP_SECONDS = 30
DIGITS = 6
VALID_WINDOW = 1  # accept the previous and next 30-second step for clock drift
BACKUP_CODE_COUNT = 10


# ---------------------------------------------------------------------------- secret storage
def _fernet() -> Fernet:
    key = hashlib.sha256(b"myhours-totp:" + settings.secret_key.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_secret(secret: str) -> str:
    return _fernet().encrypt(secret.encode()).decode()


def decrypt_secret(token: str) -> str | None:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        return None


# ---------------------------------------------------------------------------- TOTP
def new_secret() -> str:
    """160-bit random secret, base32 without padding (the format authenticator apps use)."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _code_at(secret: str, step: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(value % 10**DIGITS).zfill(DIGITS)


def current_step(now: float | None = None) -> int:
    return int((time.time() if now is None else now) // STEP_SECONDS)


def code_for(secret: str, now: float | None = None) -> str:
    return _code_at(secret, current_step(now))


def verify_code(secret: str, code: str, last_step: int | None, now: float | None = None) -> int | None:
    """Return the matched step if `code` is valid and newer than `last_step` (no replays), else None."""
    code = "".join(ch for ch in code if ch.isdigit())
    if len(code) != DIGITS:
        return None
    step = current_step(now)
    for s in range(step - VALID_WINDOW, step + VALID_WINDOW + 1):
        if last_step is not None and s <= last_step:
            continue
        if hmac.compare_digest(_code_at(secret, s), code):
            return s
    return None


def otpauth_uri(secret: str, account: str) -> str:
    label = quote(f"{ISSUER}:{account}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(ISSUER)}&algorithm=SHA1&digits={DIGITS}&period={STEP_SECONDS}"


def qr_svg(uri: str) -> str:
    """QR code of the otpauth URI as an inline SVG string."""
    return segno.make(uri, error="m").svg_inline(scale=5, border=2)


# ---------------------------------------------------------------------------- backup codes
def _normalize_backup(code: str) -> str:
    return "".join(ch for ch in code.lower() if ch.isalnum())


def hash_backup_code(code: str) -> str:
    return hashlib.sha256(_normalize_backup(code).encode()).hexdigest()


def new_backup_codes() -> tuple[list[str], list[str]]:
    """(plain codes to show once, hashes to store). Codes look like 'k3f9-2xq7'."""
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"  # no 0/o/1/l/i
    plain = []
    for _ in range(BACKUP_CODE_COUNT):
        raw = "".join(secrets.choice(alphabet) for _ in range(8))
        plain.append(f"{raw[:4]}-{raw[4:]}")
    return plain, [hash_backup_code(c) for c in plain]


def use_backup_code(stored_hashes: list[str] | None, code: str) -> list[str] | None:
    """If `code` matches an unused backup code, return the remaining hashes; otherwise None."""
    if not stored_hashes or len(_normalize_backup(code)) != 8:
        return None
    h = hash_backup_code(code)
    for stored in stored_hashes:
        if hmac.compare_digest(stored, h):
            return [x for x in stored_hashes if x != stored]
    return None
