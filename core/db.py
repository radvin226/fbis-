# -*- coding: utf-8 -*-
"""لایه‌ی دیتابیس FBI SPLUS؛ ذخیره‌سازی دائمی فقط در PostgreSQL."""
from __future__ import annotations

import copy
import json
import os
import random
import string
import threading
import time

import config

try:
    import psycopg2
except ImportError:
    psycopg2 = None

FILES = ("groups", "users", "logs", "learn", "backups", "history", "stats", "ai_memory", "campaign")

class DB:
    def __init__(self, path=None):
        self.backend = "postgres"
        self.pg_url = os.environ.get("DATABASE_URL", "").strip()
        self._pg = None
        self.defer_writes = False
        self._dirty = set()
        self._lock = threading.RLock()
        self.data: dict = {}
        self._init_postgres()
        for name in FILES:
            self.data[name] = self._load(name)
        self.data.setdefault("meta", {})
        self.data["meta"]["schema_version"] = getattr(config, "DB_SCHEMA_VERSION", 1)
        self.data["meta"]["backend"] = "postgres"

    def _init_postgres(self):
        if psycopg2 is None:
            raise RuntimeError("psycopg2 نصب نیست؛ requirements.txt را نصب کنید.")
        if not self.pg_url:
            raise RuntimeError("DATABASE_URL تنظیم نشده است.")
        conn = self._pg_connect()
        with conn.cursor() as cur:
            cur.execute("CREATE TABLE IF NOT EXISTS documents (name TEXT PRIMARY KEY, payload TEXT NOT NULL, updated_at DOUBLE PRECISION NOT NULL)")

    def _pg_connect(self):
        if self._pg is not None and not self._pg.closed:
            return self._pg
        self._pg = psycopg2.connect(self.pg_url, connect_timeout=10)
        self._pg.autocommit = True
        return self._pg

    def _pg_execute(self, sql, params=(), fetch=False):
        for attempt in (1, 2):
            try:
                conn = self._pg_connect()
                with conn.cursor() as cur:
                    cur.execute(sql, params)
                    return cur.fetchone() if fetch else None
            except Exception:
                self._pg = None
                if attempt == 2:
                    raise

    def _load(self, name):
        row = self._pg_execute("SELECT payload FROM documents WHERE name=%s", (name,), fetch=True)
        if row:
            value = json.loads(row[0])
            if isinstance(value, dict):
                return value
        return {}

    def _save_postgres(self, name, payload):
        self._pg_execute(
            "INSERT INTO documents(name,payload,updated_at) VALUES(%s,%s,%s) ON CONFLICT(name) DO UPDATE SET payload=EXCLUDED.payload, updated_at=EXCLUDED.updated_at",
            (name, json.dumps(payload, ensure_ascii=False), time.time()),
        )

    def save(self, name=None):
        names = list(FILES) if name is None else ([name] if isinstance(name, str) else list(name))
        names = [n for n in names if n in self.data]
        if self.defer_writes:
            with self._lock:
                self._dirty.update(names)
            return
        with self._lock:
            for n in names:
                try:
                    self._save_postgres(n, self.data[n])
                except Exception:
                    continue

    def flush(self):
        with self._lock:
            names = sorted(self._dirty)
            self._dirty.clear()
            for n in names:
                try:
                    self._save_postgres(n, self.data[n])
                except Exception:
                    continue

    def group(self, guid):
        if not guid:
            return copy.deepcopy(getattr(config, "DEFAULT_SETTINGS", {}))
        groups = self.data["groups"]
        if guid not in groups:
            groups[guid] = copy.deepcopy(getattr(config, "DEFAULT_SETTINGS", {}))
            self.save("groups")
        else:
            # ensure defaults exist
            base = getattr(config, "DEFAULT_SETTINGS", {})
            g = groups[guid]
            changed = False
            for k, v in base.items():
                if k not in g:
                    g[k] = copy.deepcopy(v)
                    changed = True
            if changed:
                self.save("groups")
        return groups[guid]

    def groups(self):
        return self.data["groups"]

    def is_active(self, guid):
        return bool(self.data["groups"].get(guid, {}).get("active"))

    def user(self, guid):
        users = self.data["users"]
        if guid not in users:
            users[guid] = {"nick": "", "title": "", "name": "", "bio": "", "username": "", "started": False}
            self.save("users")
        return users[guid]

    def stat(self, guid, user_guid=None):
        s = self.data["stats"].setdefault(guid, {})
        if user_guid is None:
            return s
        return s.setdefault(user_guid, {"total": 0, "today": 0, "day": time.strftime("%Y-%m-%d")})

    def bump(self, guid, user_guid, field="total", value=1):
        st = self.stat(guid, user_guid)
        st[field] = int(st.get(field, 0)) + int(value or 0)
        st["last"] = time.time()

    def log(self, kind, message):
        self.data["logs"].setdefault(kind, []).append({"t": time.time(), "x": str(message)[:3000]})
        self.data["logs"][kind] = self.data["logs"][kind][-2000:]

    def learn(self, guid):
        return self.data.setdefault("learn", {}).setdefault(str(guid), {})

    def history_add(self, guid, item):
        self.data["history"].setdefault(guid, []).append(item)
        self.data["history"][guid] = self.data["history"][guid][-5000:]

    def backup_make(self, guid):
        code = "FBI-" + "".join(random.choice(string.ascii_uppercase + string.digits) for _ in range(8))
        self.data["backups"][code] = {"guid": guid, "settings": copy.deepcopy(self.group(guid)), "created": time.time()}
        self.save("backups")
        return code

    def backup_restore(self, guid, code):
        item = self.data["backups"].get(code)
        if not item:
            return False
        settings = copy.deepcopy(item.get("settings") or {})
        if not isinstance(settings, dict):
            return False
        settings["owner"] = None
        settings["owner_verified"] = False
        self.data["groups"][guid] = settings
        self.group(guid)
        self.save("groups")
        return True

db = DB()
