"""SQLite storage. One small file, safe on a Raspberry Pi."""
import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from . import units

SCHEMA = """
CREATE TABLE IF NOT EXISTS locations (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS products (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  brand TEXT NOT NULL DEFAULT '',
  category TEXT NOT NULL CHECK (category IN ('food','water','medicine','ammo','other')),
  size TEXT NOT NULL DEFAULT '',
  servings REAL, kcal REAL, protein REAL, carbs REAL, fat REAL,  -- macros are per serving
  gallons REAL,                                                  -- per unit
  rounds INTEGER, caliber TEXT NOT NULL DEFAULT '',              -- per unit
  net_g REAL, serving_cups REAL,                                 -- for using part of a package
  bulk INTEGER NOT NULL DEFAULT 0,                               -- ask how much at check-out
  shelf_days INTEGER, rotate_days INTEGER, min_qty REAL,
  notes TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT 'manual');
CREATE TABLE IF NOT EXISTS codes (
  code TEXT PRIMARY KEY,
  product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
  qty REAL NOT NULL DEFAULT 1);                                  -- units per scan (12 for a case)
CREATE TABLE IF NOT EXISTS lots (
  id INTEGER PRIMARY KEY,
  product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
  location_id INTEGER REFERENCES locations(id) ON DELETE SET NULL,
  qty REAL NOT NULL CHECK (qty >= 0),
  due_on TEXT,                                                   -- expires, or rotate water by
  added_on TEXT NOT NULL DEFAULT (date('now','localtime')));
CREATE INDEX IF NOT EXISTS lots_product ON lots(product_id);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY,
  txn TEXT NOT NULL,                                             -- groups one scan's changes
  ts TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  action TEXT NOT NULL,
  product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
  lot_id INTEGER REFERENCES lots(id) ON DELETE CASCADE,
  delta REAL NOT NULL,
  undone INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS events_txn ON events(txn);
CREATE TABLE IF NOT EXISTS notified (
  channel TEXT, lot_id INTEGER REFERENCES lots(id) ON DELETE CASCADE,
  due_on TEXT, threshold INTEGER, PRIMARY KEY (channel, lot_id, due_on, threshold));
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

SCHEMA_VERSION = 2  # bump with a migration in init() when the schema changes

DEFAULTS = {
    "household": [
        {"label": "Adults", "count": 1, "kcal": 2000},
        {"label": "Young children", "count": 0, "kcal": 1000},
    ],
    "water_gal_per_person": 1.0,
    "goal_food_days": 0,  # 0 = no goal
    "goal_water_days": 0,
    "alert_days": [60, 30, 7, 0],
    "alert_time": "08:00",
    "online_lookup": True,
    "ntfy_url": "https://ntfy.sh",
    "ntfy_topic": "",
    "ntfy_token": "",
    "gmail_client_id": "",
    "gmail_client_secret": "",
    "gmail_refresh_token": "",
    "gmail_to": "",
}


def path() -> Path:
    return Path(os.environ.get("GRANARY_DB", "/data/granary.db"))


@contextmanager
def connect():
    """One transaction: commits on success, rolls back on any error."""
    c = sqlite3.connect(path(), timeout=15, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        c.execute("BEGIN IMMEDIATE")
        yield c
        c.execute("COMMIT")
    except BaseException:
        if c.in_transaction:
            c.execute("ROLLBACK")
        raise
    finally:
        c.close()


def init():
    path().parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path())
    os.chmod(path(), 0o600)  # holds the Gmail token once connected
    c.executescript(SCHEMA)
    version = c.execute("PRAGMA user_version").fetchone()[0]
    if version == 0:
        c.execute("INSERT OR IGNORE INTO locations(name) VALUES ('Storage room')")
    if version == 1:  # 0.3: part-used packages
        for col in ("net_g REAL", "serving_cups REAL", "bulk INTEGER NOT NULL DEFAULT 0"):
            c.execute(f"ALTER TABLE products ADD COLUMN {col}")
        c.executemany("UPDATE products SET net_g=? WHERE id=?", [
            (units.weight_g(size), id_) for id_, size in c.execute("SELECT id, size FROM products WHERE category IN ('food','other')").fetchall()])
    c.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
    c.commit()
    c.close()


def get_settings(c) -> dict:
    saved = {r["key"]: json.loads(r["value"]) for r in c.execute("SELECT * FROM settings")}
    return {**DEFAULTS, **saved}


def put_settings(c, values: dict):
    c.executemany(
        "INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        [(k, json.dumps(v)) for k, v in values.items()],
    )
