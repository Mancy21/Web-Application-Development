"""Security utilities: password hashing, session tokens, and RBAC helpers."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from typing import Iterable

PBKDF2_ITERATIONS = 210_000
VALID_ROLES = {"admin", "staff", "shelter"}


def hash_password(password: str) -> str:
    """Hash a plaintext password using salted PBKDF2-HMAC-SHA256."""
    if not password or len(password) < 6:
        raise ValueError("Password must be at least 6 characters long.")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Constant-time verification of a password against its stored hash."""
    if not password or not stored_hash:
        return False
    try:
        scheme, iterations_str, salt_hex, digest_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iterations_str)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except (ValueError, TypeError):
        return False

    actual = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    )
    return hmac.compare_digest(actual, expected)


def generate_session_token() -> str:
    """Generate a cryptographically secure opaque session token."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Hash a session token before storing it in SQLite so raw tokens aren't persisted."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def role_allowed(user_role: str | None, allowed_roles: Iterable[str]) -> bool:
    """Check if the user's role is permitted."""
    if not user_role:
        return False
    return user_role in set(allowed_roles)


def sanitize_donor_for_role(donor: dict, role: str) -> dict:
    """Restrict donor contact PII (phone/email) strictly to admin users."""
    out = dict(donor)
    if role != "admin":
        if out.get("phone"):
            out["phone"] = "Restricted (Admin only)"
        if out.get("email"):
            out["email"] = "Restricted (Admin only)"
        out["pii_masked"] = True
    else:
        out["pii_masked"] = False
    return out
