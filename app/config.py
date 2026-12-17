"""Central configuration - every setting is read here, from the environment."""

import os
from datetime import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
MEDIA_DIR = Path(os.environ.get("MEDIA_DIR", "/app/media"))

DOMAIN = os.environ.get("DOMAIN", "vexel-soft.dz")
SECRET_KEY = os.environ.get("SECRET_KEY", "change-me")

WORK_START = time.fromisoformat(os.environ.get("WORK_START", "08:00"))
WORK_END = time.fromisoformat(os.environ.get("WORK_END", "16:00"))
