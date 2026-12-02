from __future__ import annotations

import hashlib
import hmac
import secrets

COOKIE_NAME = "keben_session"
SESSION_DAYS = 30
ITERATIONS = 200_000


def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    """返回 (盐, 摘要)。盐随机生成，摘要用 PBKDF2-SHA256。"""
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"),
                                 ITERATIONS)
    return salt, digest.hex()


def verify_password(password: str, salt: str, expected: str) -> bool:
    _, got = hash_password(password, salt)
    return hmac.compare_digest(got, expected)


def new_token() -> str:
    return secrets.token_urlsafe(32)
