# -*- coding: utf-8 -*-
"""
FBI — سیستم پخش موزیک Voice Chat

FFmpeg:
    تبدیل فایل به PCM 16bit / 48kHz / stereo

Voice Chat:
    RubPy voice_chat_player

نکته:
    Connection برگشتی از voice_chat_player توسط API نگه داشته می‌شود.
"""

import os
import glob
import difflib
import asyncio
import logging
import subprocess
import time
import uuid
import wave
import contextlib
import shutil

import config

from core import api as api_mod
from core import ranks, utils
from core.db import db
from core import web_search


log = logging.getLogger("fbi.media")

# Lazy cache — never trust a None value set at import time (PATH may change later).
FFMPEG_EXE: str | None = None


AUDIO_EXTS = (
    "mp3",
    "m4a",
    "ogg",
    "wav",
    "flac",
    "aac",
    "opus",
    "webm",
)


# ================================================================
# FFmpeg
# ================================================================

def _find_ffmpeg() -> str | None:
    """Search project paths, common system paths, then PATH."""
    found = config.first_existing_ffmpeg()
    if found:
        return found

    found = shutil.which("ffmpeg")
    if found:
        return found

    for path in (
        "/usr/bin/ffmpeg",
        "/usr/local/bin/ffmpeg",
        "/bin/ffmpeg",
        "/nix/var/nix/profiles/default/bin/ffmpeg",
    ):
        if os.path.isfile(path):
            return path

    return None


def _require_ffmpeg() -> str:
    global FFMPEG_EXE

    if FFMPEG_EXE and os.path.isfile(FFMPEG_EXE):
        return FFMPEG_EXE

    FFMPEG_EXE = _find_ffmpeg()

    if FFMPEG_EXE:
        log.info("[VoiceChat] FFmpeg found: %s", FFMPEG_EXE)
        return FFMPEG_EXE

    raise RuntimeError(
        "FFmpeg پیدا نشد.\n\n"
        "روی Railway فایل nixpacks.toml باید نصب شده باشد.\n"
        "یا متغیر محیطی FBI_FFMPEG را به مسیر کامل باینری تنظیم کنید.\n"
        "مسیرهای معمول: /usr/bin/ffmpeg یا ffmpeg\\bin\\ffmpeg"
    )
