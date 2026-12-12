# -*- coding: utf-8 -*-
"""FBI SPLUS 4.0 - SplusLib user-account group manager."""
from __future__ import annotations

import asyncio
import logging
import os
import re
import sys
import time
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config
from core import api as api_mod
from core import msgstyle, ranks, splash, utils, subscription
from core.api import API
from core.context import Ctx, make_update
from core.db import db
from modules import admin, beauty, fun, games, group_tools, lists, locks, media, misc, panel_bot, stats, timers, v2_features, guide, reports, advanced, v3_features
import webpanel

try:
    from spluslib import SplusClient
except ImportError as exc:
    raise SystemExit("spluslib نصب نیست؛ ابتدا requirements.txt را نصب کنید.") from exc

config.ensure_dirs()
os.environ["PATH"] = config.FFMPEG_BIN_DIR + os.pathsep + os.environ.get("PATH", "")

LOG_FILE = os.path.join(config.BASE_DIR, "fbi.log")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(LOG_FILE, encoding="utf-8")],
)
log = logging.getLogger("fbi")

app = SplusClient(config.SESSION_NAME, device_model=config.DEVICE_MODEL)
api = API(app)
ME = {"guid": None, "name": config.BOT_NAME}
MODULES = (v3_features, games, beauty, reports, admin, locks, guide, lists, group_tools, stats, timers, fun, media, v2_features, advanced, misc)
