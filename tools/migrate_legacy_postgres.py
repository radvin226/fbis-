# -*- coding: utf-8 -*-
"""One-time migration from the old single-PostgreSQL documents table.

Set LEGACY_DATABASE_URL to the OLD database URL and configure all four
FBI_*_URL destination variables before running:
    python tools/migrate_legacy_postgres.py

The source database is read-only in this script; no old rows are deleted.
Destination collections are only populated when empty.
"""
import json
import os
import sys

import psycopg2

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.db import db, FILES

legacy_url = os.getenv("LEGACY_DATABASE_URL", "").strip()
if not legacy_url:
    raise SystemExit("LEGACY_DATABASE_URL is not set")

conn = psycopg2.connect(legacy_url, connect_timeout=10)
try:
    with conn.cursor() as cur:
        cur.execute("SELECT name, payload FROM documents")
        rows = cur.fetchall()
finally:
    conn.close()

copied, skipped = [], []
for name, raw in rows:
    if name not in FILES:
        skipped.append(name)
        continue
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        skipped.append(name)
        continue
    if db.data.get(name):
        skipped.append(name)
        print(f"SKIP {name}: destination already contains data")
        continue
    db.data[name] = payload
    db.save(name)
    copied.append(name)
    print(f"COPIED {name}: {len(payload)} top-level entries")

print("\nMigration finished. Old PostgreSQL data was not modified.")
print("Copied:", ", ".join(copied) if copied else "none")
print("Skipped:", ", ".join(skipped) if skipped else "none")
