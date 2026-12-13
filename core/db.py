# -*- coding: utf-8 -*-
"""FBI SPLUS storage: PostgreSQL + MySQL only; operational logs stay in RAM."""
from __future__ import annotations

import copy
import json
import os
import random
import string
import threading
import time
from urllib.parse import urlparse, unquote

import config

try:
    import psycopg2
except ImportError:
    psycopg2 = None
try:
    import mysql.connector as mysql_connector
except ImportError:
    mysql_connector = None
FILES = ("groups", "users", "learn", "backups", "history", "stats", "ai_memory", "campaign", "feature_data")
RUNTIME_FILES = ("logs",)  # RAM only; never written to any database


class DB:
    def __init__(self, path=None):
        config.ensure_dirs()
        self.path = path or config.JSON_DB_DIR  # retained only for API compatibility; never used by PostgreSQL
        # فقط دو سرویس پایگاه‌داده لازم است.
        self.backend = "postgres+mysql"
        self.urls = {
            "postgres": os.environ.get("FBI_POSTGRES_URL", os.environ.get("DATABASE_URL", "")).strip(),
            "mysql": os.environ.get("FBI_MYSQL_URL", os.environ.get("MYSQL_URL", "")).strip(),
        }
        missing = [key for key, value in self.urls.items() if not value]
        if missing:
            raise RuntimeError("فقط این دو اتصال را در Railway تنظیم کنید: FBI_POSTGRES_URL و FBI_MYSQL_URL")
        self.pg_url = self.urls["postgres"]
        self._pg = None
        self.defer_writes = False
        self._dirty = set()
        self.sqlite_path = config.DB_SQLITE_PATH
        self._lock = threading.RLock()
        self.data: dict[str, dict] = {}
        self._init_postgres()
        self._init_mysql()
        for name in FILES:
            self.data[name] = self._load(name)
        for name in RUNTIME_FILES:
            self.data[name] = {}
        self.data.setdefault("meta", {})
        self.data["meta"]["schema_version"] = getattr(config, "DB_SCHEMA_VERSION", 1)
        self.data["meta"]["backend"] = self.backend
        # Cache the loaded document payloads so routine save() calls do not
        # generate redundant PostgreSQL upserts when base group data is unchanged.
        self._persisted_payloads = {
            name: json.dumps(self.data[name], ensure_ascii=False, separators=(",", ":"))
            for name in FILES
        }

    # ------------------------- IO -------------------------
    def _file(self, name):
        return os.path.join(self.path, f"{name}.json")

    # ------------------------- PostgreSQL -------------------------
    def _init_postgres(self):
        if psycopg2 is None:
            raise RuntimeError("FBI_DB_BACKEND=postgres است ولی psycopg2 نصب نیست؛ requirements.txt را نصب کنید.")
        if not self.pg_url:
            raise RuntimeError("FBI_DB_BACKEND=postgres است ولی متغیر DATABASE_URL تنظیم نشده است.")
        conn = self._pg_connect()
        with conn.cursor() as cur:
            cur.execute(
                "CREATE TABLE IF NOT EXISTS documents ("
                "name TEXT PRIMARY KEY, payload TEXT NOT NULL, updated_at DOUBLE PRECISION NOT NULL)"
            )

    def _pg_connect(self):
        # اتصال را نگه می‌داریم و اگر قطع شد دوباره وصل می‌شویم.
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
            except psycopg2.OperationalError:
                # اتصال قطع شده؛ یک بار دیگر تلاش می‌کنیم
                self._pg = None
                if attempt == 2:
                    raise

    def _load_postgres(self, name):
        # خطای خواندن را بی‌صدا نادیده نمی‌گیریم: در غیر این صورت ربات با داده خالی
        # اجرا می‌شود و در نوشتن بعدی اطلاعات قبلی بازنویسی می‌شوند.
        row = self._pg_execute("SELECT payload FROM documents WHERE name=%s", (name,), fetch=True)
        if row:
            value = json.loads(row[0])
            if isinstance(value, dict):
                return value
        # در Railway فقط PostgreSQL منبع داده است؛ هیچ فایل JSON محلی
        # خوانده یا به‌صورت خودکار وارد دیتابیس نمی‌شود.
        return {}

    def _save_postgres(self, name, payload):
        self._pg_execute(
            "INSERT INTO documents(name,payload,updated_at) VALUES(%s,%s,%s) "
            "ON CONFLICT(name) DO UPDATE SET payload=EXCLUDED.payload, updated_at=EXCLUDED.updated_at",
            (name, json.dumps(payload, ensure_ascii=False), time.time()),
        )

    def _route(self, name):
        routes = {
            "groups": "postgres", "users": "postgres",
            "learn": "postgres", "campaign": "postgres",
            "backups": "mysql", "ai_memory": "mysql", "feature_data": "mysql",
            "stats": "mysql", "history": "mysql",
        }
        if name not in routes:
            raise ValueError("Collection is not persistent or unknown: " + str(name))
        return routes[name]

    def _mysql_connect(self):
        if mysql_connector is None:
            raise RuntimeError("mysql-connector-python نصب نیست.")
        parsed = urlparse(self.urls["mysql"])
        if not parsed.hostname or not parsed.path.strip("/"):
            raise RuntimeError("FBI_MYSQL_URL باید آدرس شامل نام دیتابیس باشد.")
        return mysql_connector.connect(
            host=parsed.hostname, port=parsed.port or 3306,
            user=unquote(parsed.username or ""), password=unquote(parsed.password or ""),
            database=parsed.path.strip("/").split("/")[0],
            connection_timeout=10, autocommit=True
        )

    def _init_mysql(self):
        conn = self._mysql_connect()
        try:
            cur = conn.cursor()
            cur.execute("CREATE TABLE IF NOT EXISTS documents (name VARCHAR(100) PRIMARY KEY, payload LONGTEXT NOT NULL, updated_at DOUBLE NOT NULL)")
            cur.close()
        finally:
            conn.close()

    def _load(self, name):
        store = self._route(name)
        if store == "postgres":
            return self._load_postgres(name)
        if store == "mysql":
            conn = self._mysql_connect()
            try:
                cur = conn.cursor()
                cur.execute("SELECT payload FROM documents WHERE name=%s", (name,))
                row = cur.fetchone()
                cur.close()
                value = json.loads(row[0]) if row else {}
                value = value if isinstance(value, dict) else {}
                # Legacy AI memory/backups remain readable from PostgreSQL.
                # MySQL takes precedence and receives all subsequent writes.
                if name in {"ai_memory", "backups"}:
                    legacy = self._load_postgres(name)
                    if isinstance(legacy, dict):
                        merged = dict(legacy)
                        merged.update(value)
                        value = merged
                return value
            finally:
                conn.close()

    def _resolve_names(self, name):
        if name is None:
            names = list(FILES)
        elif isinstance(name, (list, tuple, set)):
            names = list(name)
        else:
            names = [name]
        # لاگ‌ها عمداً از ذخیره‌سازی دائمی حذف شده‌اند.
        return [n for n in names if n in FILES and n in self.data]

    def save(self, name=None):
        names = self._resolve_names(name)
        if self.defer_writes:
            with self._lock:
                self._dirty.update(names)
            return
        with self._lock:
            self._write_locked(names)

    def flush(self):
        """Write changed persistent collections to PostgreSQL/MySQL."""
        with self._lock:
            names = sorted(self._dirty)
            if names:
                self._write_locked(names)
                self._dirty.difference_update(names)

    def _write_locked(self, names):
        for n in names:
            try:
                store = self._route(n)
                payload = json.dumps(self.data[n], ensure_ascii=False, separators=(",", ":"))
                if payload == self._persisted_payloads.get(n):
                    continue
                # Fail closed: once a provider's logical database reaches 350 MiB,
                # refuse further document writes instead of growing it silently.
                # This measures database contents, not Railway volume/WAL usage.
                if store == "postgres":
                    row = self._pg_execute("SELECT pg_database_size(current_database())", fetch=True)
                    used = int(row[0] or 0) if row else 0
                else:
                    parsed = urlparse(self.urls["mysql"])
                    database = unquote(parsed.path.strip("/").split("/")[0])
                    conn = self._mysql_connect()
                    try:
                        cur = conn.cursor()
                        cur.execute(
                            "SELECT COALESCE(SUM(data_length + index_length), 0) "
                            "FROM information_schema.tables WHERE table_schema=%s",
                            (database,)
                        )
                        row = cur.fetchone()
                        used = int((row[0] if row else 0) or 0)
                        cur.close()
                    finally:
                        conn.close()
                if used >= self.DB_CLEANUP_TRIGGER_BYTES:
                    raise RuntimeError(
                        f"{store} database write blocked: usage {used / (1024*1024):.1f} MiB "
                        f"reached configured safety threshold 350 MiB; provision/migrate storage first"
                    )
                now = time.time()
                if store == "postgres":
                    self._save_postgres(n, self.data[n])
                elif store == "mysql":
                    conn = self._mysql_connect()
                    try:
                        cur = conn.cursor()
                        cur.execute(
                            "INSERT INTO documents(name,payload,updated_at) VALUES(%s,%s,%s) "
                            "ON DUPLICATE KEY UPDATE payload=VALUES(payload), updated_at=VALUES(updated_at)",
                            (n, payload, now)
                        )
                        cur.close()
                    finally:
                        conn.close()
                self._persisted_payloads[n] = payload
            except Exception:
                # خطای PostgreSQL نباید بی‌صدا نادیده گرفته شود؛ در غیر این صورت
                # ممکن است برنامه تصور کند داده ذخیره شده ولی در واقع نشده باشد.
                raise

    # ------------------------- داده‌های قابلیت‌های جدید -------------------------
    FEATURE_GROUP_KEYS = (
        "elite_progress", "tournament", "points", "inventory", "mission_claims",
        "quiz_last_idx", "quiz", "meow_last", "bonus_last", "pets", "active_pets", "pet_gender", "pet_gender_prompt", "fish", "fish_last", "last_quiz_at",
        "smart_warns", "ghost_shield", "ghost_state", "ghost_hits",
        "anti_raid_enabled", "anti_raid_window", "anti_raid_threshold",
        "anti_raid_duration", "raid_mode_until", "raid_join_events",
        "raid_new_users", "raid_filtered", "group_memory", "permission_matrix", "active_profile_frames",
        "plugins", "automations", "backup_auto", "backup_last_at", "backup_last_code",
    )

    def feature_group(self, guid):
        """PostgreSQL supplies base group metadata; MySQL overlays feature-owned state."""
        key = str(guid)
        base = copy.deepcopy(config.DEFAULT_SETTINGS)
        base.update(copy.deepcopy(self.data.get("groups", {}).get(key, {})))
        feature = self.data.get("feature_data", {}).get(key, {})
        if isinstance(feature, dict):
            base.update(copy.deepcopy(feature))
        return base

    def save_feature_group(self, guid, group):
        """Write only feature-owned keys to MySQL, never rewrite the PostgreSQL group document."""
        key = str(guid)
        payload = {name: copy.deepcopy(group[name]) for name in self.FEATURE_GROUP_KEYS if name in group}
        self.data.setdefault("feature_data", {})[key] = payload
        self.save("feature_data")

    def feature_backup_make(self, guid, group=None):
        """Save a feature snapshot in MySQL, reading base settings from PostgreSQL."""
        code = "FBI-" + "".join(random.choice(string.ascii_uppercase + string.digits) for _ in range(8))
        snapshot = copy.deepcopy(group if isinstance(group, dict) else self.feature_group(guid))
        self.data.setdefault("backups", {})[code] = {"guid": str(guid), "settings": snapshot, "created": time.time()}
        self.save("backups")
        return code


    # ------------------------- نگهبان فضای دیتابیس -------------------------
    DB_LIMIT_BYTES = 500 * 1024 * 1024
    DB_CLEANUP_TRIGGER_BYTES = 350 * 1024 * 1024

    def _storage_sizes(self):
        """Return allocated database sizes in bytes for both independent services."""
        sizes = {"postgres": 0, "mysql": 0}
        row = self._pg_execute("SELECT pg_database_size(current_database())", fetch=True)
        if row:
            sizes["postgres"] = int(row[0] or 0)
        parsed = urlparse(self.urls["mysql"])
        database = unquote(parsed.path.strip("/").split("/")[0])
        conn = self._mysql_connect()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT COALESCE(SUM(data_length + index_length), 0) "
                "FROM information_schema.tables WHERE table_schema=%s",
                (database,)
            )
            row = cur.fetchone()
            sizes["mysql"] = int((row[0] if row else 0) or 0)
            cur.close()
        finally:
            conn.close()
        return sizes

    def _prune_mysql_history(self, now=None):
        """Discard only old message-history entries; user/group/settings data is untouched."""
        now = float(now or time.time())
        changed = False
        cutoff = now - 30 * 86400
        history = self.data.get("history", {})
        if not isinstance(history, dict):
            return False
        for guid, entries in list(history.items()):
            if not isinstance(entries, list):
                continue
            kept = []
            for item in entries:
                if not isinstance(item, dict):
                    continue
                try:
                    if float(item.get("t") or 0) >= cutoff:
                        kept.append(item)
                except (TypeError, ValueError):
                    continue
            # Bound a single busy group's retained history even if timestamps are missing.
            kept = kept[-1000:]
            if len(kept) != len(entries):
                history[guid] = kept
                changed = True
        if changed:
            self.save("history")
        return changed

    def _prune_mysql_backups(self):
        """Keep the three newest restorable snapshots per group."""
        backups = self.data.get("backups", {})
        if not isinstance(backups, dict):
            return False
        by_group = {}
        for code, item in backups.items():
            if isinstance(item, dict):
                by_group.setdefault(str(item.get("guid") or ""), []).append(
                    (float(item.get("created") or 0), str(code))
                )
        remove = set()
        for rows in by_group.values():
            rows.sort(reverse=True)
            remove.update(code for _created, code in rows[3:])
        if remove:
            for code in remove:
                backups.pop(code, None)
            self.save("backups")
            return True
        return False

    def storage_guard(self):
        """Check each provider independently; prune only explicitly disposable data."""
        before = self._storage_sizes()
        report = {"before": before, "after": before, "cleaned": [], "limit_mb": 500, "trigger_mb": 350}
        trigger = self.DB_CLEANUP_TRIGGER_BYTES
        for engine, used in before.items():
            if used < trigger:
                continue
            if engine == "mysql":
                if self._prune_mysql_history():
                    report["cleaned"].append("mysql:history")
                if self._prune_mysql_backups():
                    report["cleaned"].append("mysql:old_backups")
            else:
                # PostgreSQL contains the authoritative groups/users/settings.
                # Never delete those records automatically. VACUUM only makes
                # already-free row space reusable without dropping user data.
                self._pg_execute("VACUUM (ANALYZE) documents")
                report["cleaned"].append("postgres:vacuum_analyze")
        # Persist pruned documents before measuring the resulting usage.
        self.flush()
        report["after"] = self._storage_sizes()
        report["over_limit"] = {
            engine: round(size / (1024 * 1024), 2)
            for engine, size in report["after"].items()
            if size >= self.DB_LIMIT_BYTES
        }
        return report

    # ------------------------- گروه -------------------------
    def group(self, guid):
        if not guid:
            return copy.deepcopy(config.DEFAULT_SETTINGS)
        groups = self.data["groups"]
        if guid not in groups:
            groups[guid] = copy.deepcopy(config.DEFAULT_SETTINGS)
            self.save("groups")
        else:
            changed = False
            for key, value in config.DEFAULT_SETTINGS.items():
                if key not in groups[guid]:
                    groups[guid][key] = copy.deepcopy(value)
                    changed = True
            if "owner_verified" not in groups[guid]:
                groups[guid]["owner_verified"] = False
                changed = True
            if "owner_source" not in groups[guid]:
                groups[guid]["owner_source"] = ""
                changed = True
            if "live_owner" not in groups[guid]:
                groups[guid]["live_owner"] = None
                changed = True
            if "live_owner_verified" not in groups[guid]:
                groups[guid]["live_owner_verified"] = False
                changed = True
            if "activated_by" not in groups[guid]:
                groups[guid]["activated_by"] = ""
                changed = True
            # Only records explicitly written by the new live creator scanner
            # are authoritative. This deliberately invalidates owner records
            # produced by older FBI versions, even when they incorrectly marked
            # owner_verified=True.
            if groups[guid].get("owner") is not None and groups[guid].get("owner_source") not in {"live_creator", "manual_owner"}:
                groups[guid]["owner"] = None
                groups[guid]["owner_verified"] = False
                groups[guid]["owner_source"] = ""
                changed = True
            elif not groups[guid].get("owner_verified") and groups[guid].get("owner") is not None:
                groups[guid]["owner"] = None
                groups[guid]["owner_source"] = ""
                changed = True
            for key, value in (("status_messages", {}), ("guide_message_ids", {}), ("closed_until", 0),
                               ("wave_lock_notified_at", 0), ("scanned_message_ids", []), ("scan_all_last", 0), ("guide_message_meta", {}), ("mute_restore_last", 0), ("mute_server_applied", {}), ("mute_permission_last", {}), ("closed_permissions_snapshot", {}), ("group_permission_restore_last", 0), ("loyalty_surveys", {}), ("metadata_lock", False), ("metadata_lock_snapshot", {}), ("metadata_last_check", 0), ("metadata_last_restore", 0), ("advanced_replies", []), ("reply_rules", []), ("quick_replies", {})):
                if key not in groups[guid]:
                    groups[guid][key] = copy.deepcopy(value)
                    changed = True
            # Requested FBI defaults: these moderation locks and metadata lock are on by default.
            # Apply only the four named lock defaults to existing group records as well.
            group_locks = groups[guid].setdefault("locks", {})
            for lock_key in ("link", "forward", "username", "hyperlink"):
                if group_locks.get(lock_key) is not True:
                    group_locks[lock_key] = True
                    changed = True
            if "bio_link_mute" not in groups[guid]:
                groups[guid]["bio_link_mute"] = True
                changed = True
            if groups[guid].get("max_warn") != 3:
                groups[guid]["max_warn"] = 3
                changed = True
            # nested voice/music state migration
            for key in ("locks", "music_state", "voice_state"):
                base = config.DEFAULT_SETTINGS.get(key, {})
                cur = groups[guid].setdefault(key, {})
                if isinstance(base, dict) and isinstance(cur, dict):
                    for k, v in base.items():
                        if k not in cur:
                            cur[k] = copy.deepcopy(v); changed = True
            if changed:
                self.save("groups")
        return groups[guid]

    def groups(self):
        return self.data["groups"]

    def is_active(self, guid):
        return bool(self.data["groups"].get(guid, {}).get("active"))

    def reset_group(self, guid, section="all"):
        g = self.group(guid)
        base = config.DEFAULT_SETTINGS
        if section in ("all", "locks"):
            g["locks"] = copy.deepcopy(base["locks"])
            g["lock_warn"], g["lock_ban"], g["lock_max_warn"] = {}, {}, {}
        if section in ("all", "cmds"):
            g["disabled_cmds"] = []
        if section in ("all", "dashboard"):
            for key in ("sleep", "fun", "manage_mode", "max_warn", "auto_delete",
                        "auto_delete_time", "speaker", "talkative", "learning",
                        "bio_link_mute"):
                g[key] = copy.deepcopy(base[key])
        if section in ("all", "stats"):
            self.data["stats"].pop(guid, None)
        self.save()

    # ------------------------- کاربر -------------------------
    def user(self, guid):
        users = self.data["users"]
        if guid not in users:
            users[guid] = {
                "nick": "", "title": "", "name": "", "bio": "", "username": "",
                "privacy_nick": "all", "privacy_title": "all", "started": False,
                "owner_verified": False,
                "bio_checked_at": 0,
            }
            self.save("users")
        else:
            # Group migration, including legacy owner cleanup, is performed in
            # group(); this branch only maintains user defaults.
            defaults = {
                "bio": "", "username": "", "bio_checked_at": 0,
                "privacy_nick": "all", "privacy_title": "all", "started": False,
            }
            changed = False
            for k, v in defaults.items():
                if k not in users[guid]: users[guid][k] = copy.deepcopy(v); changed = True
            if changed: self.save("users")
        return users[guid]

    # ------------------------- آمار -------------------------
    def stat(self, guid, user_guid=None):
        s = self.data["stats"].setdefault(guid, {})
        if user_guid is None:
            return s
        return s.setdefault(user_guid, {
            "total": 0, "today": 0, "day": self._today(), "week": {},
            "deleted": 0, "edited": 0, "media": 0, "text": 0,
            "joined": 0, "left": 0, "warn": 0, "last": 0,
            "clean_today": 0, "clean_day": self._today(),
            "loyalty_level": 0, "loyalty_granted_at": 0,
            "loyalty_last_prompt_day": "", "loyalty_reason": "",
            "loyalty_exempt": False,
        })

    @staticmethod
    def _today():
        return time.strftime("%Y-%m-%d")

    def learn(self, guid):
        """Learned answers of one group: {normalized word: [answers]} (the ``learn`` file)."""
        return self.data.setdefault("learn", {}).setdefault(str(guid), {})

    def top_users(self, guid, limit=10):
        """Most active members of a group by total messages: [(user_guid, total)]."""
        rows = []
        for uid, st in (self.data.get("stats", {}).get(str(guid)) or {}).items():
            if isinstance(st, dict) and int(st.get("total") or 0) > 0:
                rows.append((str(uid), int(st.get("total") or 0)))
        rows.sort(key=lambda item: item[1], reverse=True)
        return rows[:max(1, int(limit))]

    def bump(self, guid, user_guid, field="total", value=1):
        st = self.stat(guid, user_guid)
        today = self._today()
        if st.get("day") != today:
            st["day"] = today
            st["today"] = 0
            st["clean_today"] = 0
            st["clean_day"] = today
            st["week"] = {k: v for k, v in (st.get("week") or {}).items()
                          if k >= time.strftime("%Y-%m-%d", time.localtime(time.time() - 6 * 86400))}
        value = int(value or 0)
        if field == "total":
            st["total"] = int(st.get("total", 0)) + value
            st["today"] = int(st.get("today", 0)) + value
            week = st.setdefault("week", {})
            week[today] = int(week.get(today, 0)) + value
        else:
            st[field] = int(st.get(field, 0)) + value
        st["last"] = time.time()

    # ------------------------- تاریخچه/لاگ -------------------------
    def history_add(self, guid, item):
        self.data["history"].setdefault(guid, []).append(item)
        self.data["history"][guid] = self.data["history"][guid][-5000:]

    def log(self, kind, message):
        # لاگ فقط در حافظهٔ موقت است و به دیتابیس یا فایل نوشته نمی‌شود.
        self.data["logs"].setdefault(kind, []).append({"t": time.time(), "x": str(message)[:1000]})
        self.data["logs"][kind] = self.data["logs"][kind][-100:]

    # ------------------------- بکاپ -------------------------
    def backup_make(self, guid):
        code = "FBI-" + "".join(random.choice(string.ascii_uppercase + string.digits) for _ in range(8))
        self.data["backups"][code] = {"guid": guid, "settings": copy.deepcopy(self.group(guid)), "created": time.time()}
        self.save("backups")
        return code

    def backup_restore(self, guid, code):
        item = self.data["backups"].get(code)
        if not item: return False
        settings = copy.deepcopy(item.get("settings") or {})
        if not isinstance(settings, dict): return False
        # Group ownership is live server state, not backup configuration.
        settings["owner"] = None
        settings["owner_verified"] = False
        settings["owner_source"] = ""
        settings["live_owner"] = None
        settings["live_owner_verified"] = False
        self.data["groups"][guid] = settings
        self.group(guid)
        self.save("groups")
        return True


db = DB()
