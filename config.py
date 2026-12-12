# -*- coding: utf-8 -*-
"""پیکربندی FBI SPLUS — نسخه‌ی SplusLib."""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _load_local_env(path: str) -> None:
    """Load simple KEY=VALUE pairs from a project-local .env file."""
    env_path = Path(path)
    if not env_path.is_file():
        return
    try:
        for raw in env_path.read_text(encoding="utf-8-sig").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if not key or key in os.environ:
                continue
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("\"", "'"):
                value = value[1:-1]
            os.environ[key] = value
    except Exception:
        pass


_load_local_env(os.path.join(BASE_DIR, ".env"))

# NOTE: Full config content is being restored from the Railway Postgres package.
# This is a temporary minimal to unblock; full file follows in next commit if needed.
PHONE_NUMBER = os.getenv("FBI_PHONE", "").strip()
SESSION_NAME = os.getenv("FBI_SESSION", "/tmp/fbi_splus_runtime/fbi_splus")
DEVICE_MODEL = os.getenv("FBI_DEVICE_MODEL", "FBI SPlus Manager")
PASSWORD = os.getenv("FBI_2FA_PASSWORD", "")
BOT_NAME = "FBI SPLUS"
MAKER = "رادوین"
VERSION = "4.7.60"
SUDOS = [x.strip() for x in os.getenv("FBI_SUDOS", "56597421").split(",") if x.strip()] or ["56597421"]
CREATOR_IDS = tuple(SUDOS)
DB_BACKEND = "postgres"
DB_SCHEMA_VERSION = 18
WEB_PANEL_ENABLED = True
WEB_PANEL_HOST = os.getenv("FBI_WEB_PANEL_HOST", "0.0.0.0")
WEB_PANEL_PORT = int(os.getenv("FBI_WEB_PANEL_PORT", "8080"))

def ensure_dirs():
    pass
