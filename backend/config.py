"""Environment configuration loader with safe defaults."""

from __future__ import annotations

import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(env_path: Path) -> None:
    """Minimal .env file parser (never overrides existing OS env vars)."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if (value.startswith('"') and value.endswith('"')) or (
            value.startswith("'") and value.endswith("'")
        ):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv(BASE_DIR / ".env")


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        val = int(raw.strip())
        return max(minimum, val)
    except ValueError:
        return default


HOST = os.environ.get("HOST", "127.0.0.1").strip() or "127.0.0.1"
PORT = _env_int("PORT", 8000, minimum=1)
DEBUG = _env_bool("DEBUG", False)

# Ephemeral secret generated if APP_SECRET is not provided via environment/.env
APP_SECRET = os.environ.get("APP_SECRET", "").strip() or secrets.token_hex(32)
SESSION_TTL_HOURS = _env_int("SESSION_TTL_HOURS", 12, minimum=1)

_db_raw = os.environ.get("DATABASE_PATH", "data/donation_tracker.db").strip()
DATABASE_PATH = Path(_db_raw) if Path(_db_raw).is_absolute() else (BASE_DIR / _db_raw)
PUBLIC_DIR = BASE_DIR / "public"

SEED_DEMO_DATA = _env_bool("SEED_DEMO_DATA", True)
EXPIRY_URGENT_DAYS = _env_int("EXPIRY_URGENT_DAYS", 14, minimum=1)
EXPIRY_WARNING_DAYS = _env_int("EXPIRY_WARNING_DAYS", 30, minimum=EXPIRY_URGENT_DAYS)

SESSION_COOKIE_NAME = "dit_session"
