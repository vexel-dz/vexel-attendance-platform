"""Central configuration - every setting is read here, from the environment."""

import os
from datetime import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
MEDIA_DIR = Path(os.environ.get("MEDIA_DIR", "/app/media"))

DOMAIN = os.environ.get("DOMAIN", "vexel-soft.dz")
SECRET_KEY = os.environ.get("SECRET_KEY", "")

WORK_START = time.fromisoformat(os.environ.get("WORK_START", "08:00"))
WORK_END = time.fromisoformat(os.environ.get("WORK_END", "16:00"))

_PLACEHOLDER_SECRETS = {"change-me", "changeme", "secret", "test-secret"}


def _validate_secrets() -> None:
    """Fail closed on placeholder secrets (tests may set VEXEL_ALLOW_INSECURE_SECRET=1)."""
    if os.environ.get("VEXEL_ALLOW_INSECURE_SECRET") == "1":
        return
    if (
        not SECRET_KEY
        or SECRET_KEY.upper().startswith("CHANGE_ME")
        or SECRET_KEY.lower() in _PLACEHOLDER_SECRETS
    ):
        raise RuntimeError(
            "SECRET_KEY is missing or a placeholder. Generate one with "
            "`openssl rand -hex 32` and put it in .env (never commit .env)."
        )
    if "CHANGE_ME" in os.environ.get("DATABASE_URL", "").upper():
        raise RuntimeError(
            "DATABASE_URL still contains a CHANGE_ME password placeholder - "
            "set DB_PASSWORD in .env."
        )


_validate_secrets()
