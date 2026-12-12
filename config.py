# -*- coding: utf-8 -*-
"""پیکربندی FBI SPLUS — نسخه‌ی SplusLib (PostgreSQL / Railway)."""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

def _load_local_env(path: str) -> None:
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

RUNTIME_ROOT = os.path.join(tempfile.gettempdir(), "fbi_splus_runtime")
PHONE_NUMBER = os.getenv("FBI_PHONE", "").strip()
SESSION_NAME = os.getenv("FBI_SESSION", os.path.join(RUNTIME_ROOT, "fbi_splus"))
DEVICE_MODEL = os.getenv("FBI_DEVICE_MODEL", "FBI SPlus Manager")
PASSWORD = os.getenv("FBI_2FA_PASSWORD", "")
PROXY = None
SPLUSLIB_MIN_VERSION = "4.7.13-REPLY-FINAL-FIX"
BOT_GUID = os.getenv("FBI_BOT_GUID", "").strip() or "62989530"
AUTO_ADD_CREATORS = False
AUTO_PROMOTE_CREATORS = False
AUTO_PROMOTE_ADMINS = False
BOT_NAME = "FBI SPLUS"
MAKER = "رادوین"
VERSION = "4.7.60"
_env_sudos = [x.strip() for x in os.getenv("FBI_SUDOS", "").split(",") if x.strip()]
SUDOS = _env_sudos or ["56597421", "69871358"]
CREATOR_TITLES = {"69871358": "داداش سازنده"}
CREATOR_IDS = tuple(dict.fromkeys(str(x) for x in SUDOS))
CHANNEL_ID = ""
MAKER_USERNAME = os.getenv("FBI_MAKER_USERNAME", "").strip().lstrip("@").strip()
DATA_DIR = os.path.join(RUNTIME_ROOT, "data")
DB_DIR = os.path.join(DATA_DIR, "db")
JSON_DB_DIR = os.path.join(RUNTIME_ROOT, "legacy_json")
DB_SQLITE_PATH = os.path.join(DATA_DIR, "fbi.sqlite3")
BACKUP_DIR = os.path.join(DATA_DIR, "backups")
SESSION_DIR = os.path.dirname(os.path.abspath(SESSION_NAME))
TEMP_DIR = os.path.join(RUNTIME_ROOT, "temp")
MUSIC_DIR = os.path.join(RUNTIME_ROOT, "music")
DOWNLOAD_DIR = os.path.join(RUNTIME_ROOT, "downloads")
FFMPEG_DIR = os.path.join(BASE_DIR, "ffmpeg")
FFMPEG_BIN_DIR = os.path.join(FFMPEG_DIR, "bin")
DB_BACKEND = "postgres"
DB_SCHEMA_VERSION = 18
FFMPEG_PATH = os.getenv("FBI_FFMPEG", "").strip()
FFMPEG_CANDIDATES = [FFMPEG_PATH, "/usr/bin/ffmpeg", "/usr/local/bin/ffmpeg", "/bin/ffmpeg"]
WEB_PANEL_ENABLED = os.getenv("FBI_WEB_PANEL_ENABLED", "1").strip().lower() not in {"0", "false", "no", "off"}
WEB_PANEL_HOST = os.getenv("FBI_WEB_PANEL_HOST", "0.0.0.0").strip() or "0.0.0.0"
WEB_PANEL_PORT = int(os.getenv("FBI_WEB_PANEL_PORT", "8080"))
WEB_PANEL_BASE_URL = os.getenv("FBI_WEB_PANEL_BASE_URL", "").strip().rstrip("/")
WEB_PANEL_TOKEN_TTL_HOURS = int(os.getenv("FBI_WEB_PANEL_TOKEN_TTL_HOURS", "168"))
WEB_PANEL_CREATOR_TOKEN_TTL_HOURS = int(os.getenv("FBI_WEB_PANEL_CREATOR_TOKEN_TTL_HOURS", "24"))
WEB_PANEL_TUNNEL_ENABLED = os.getenv("FBI_WEB_PANEL_TUNNEL", "1").strip().lower() in {"1", "true", "yes", "on"}
WEB_PANEL_AUTO_INSTALL_CLOUDFLARED = os.getenv("FBI_WEB_PANEL_AUTO_INSTALL_CLOUDFLARED", "1").strip().lower() in {"1", "true", "yes", "on"}
PANEL_BOT_TOKEN = os.getenv("FBI_PANEL_BOT_TOKEN", "").strip()
DEFAULT_SETTINGS = {"active": False, "manual_disabled": False, "subscription_active": True, "owner": None, "admins": [], "locks": {"link": True, "forward": True, "username": True, "hyperlink": True}, "max_warn": 3, "fun": True, "speaker": True, "bio_link_mute": True, "mute": {}, "warns": {}, "timers": []}

def first_existing_ffmpeg():
    for candidate in FFMPEG_CANDIDATES:
        if candidate and os.path.isfile(candidate):
            return os.path.abspath(candidate)
    return shutil.which("ffmpeg")

def ensure_dirs():
    for path in (DATA_DIR, DB_DIR, JSON_DB_DIR, BACKUP_DIR, SESSION_DIR, TEMP_DIR, MUSIC_DIR, DOWNLOAD_DIR):
        os.makedirs(path, exist_ok=True)
