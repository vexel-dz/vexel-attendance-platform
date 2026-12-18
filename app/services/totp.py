"""HMAC-SHA256 TOTP for rotating kiosk QR codes (15-second window).

Same algorithm as the Rust suite (15 s step, +/-1 step skew), fully offline -
the shared secret lives in app_settings.
"""

import hashlib
import hmac

STEP_SECONDS = 15


def totp(secret: bytes, counter: int) -> int:
    digest = hmac.new(secret, counter.to_bytes(8, "big"), hashlib.sha256).digest()
    offset = digest[19] & 0x0F
    code = (
        ((digest[offset] & 0x7F) << 24)
        | (digest[offset + 1] << 16)
        | (digest[offset + 2] << 8)
        | digest[offset + 3]
    )
    return code % 1_000_000


def code_at(secret: bytes, unix_seconds: int) -> str:
    return f"{totp(secret, unix_seconds // STEP_SECONDS):06d}"


def seconds_left(unix_seconds: int) -> int:
    return STEP_SECONDS - (unix_seconds % STEP_SECONDS)


def verify(secret: bytes, unix_seconds: int, code: str) -> bool:
    counter = unix_seconds // STEP_SECONDS
    code = (code or "").strip()
    return any(
        f"{totp(secret, candidate):06d}" == code
        for candidate in range(max(counter - 1, 0), counter + 2)
    )
