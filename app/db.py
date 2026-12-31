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
  weight_unit TEXT NOT NULL DEFAULT '', volume_unit TEXT NOT NULL DEFAULT '',  -- as typed, for display only
  serving_size TEXT NOT NULL DEFAULT '',                         -- as on the label: 1/4 cup (45 g)
  bulk INTEGER NOT NULL DEFAULT 0,                               -- ask how much at check-out
  packaging TEXT NOT NULL DEFAULT '',                            -- usual packaging and shelf life,
  shelf_months INTEGER,                                          -- copied to new lots
  rotate_days INTEGER, min_qty REAL,
  warn TEXT NOT NULL DEFAULT '{}',                               -- JSON: this item's own alert settings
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
  due_on TEXT,                                                   -- best by, expires, or rotate by
  packaging TEXT NOT NULL DEFAULT '',
  packed_on TEXT, shelf_months INTEGER,                          -- shelf life, and when it started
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

SCHEMA_VERSION = 4  # bump with a migration in init() when the schema changes

DEFAULTS = {
    "household": [
        {"label": "Adults", "count": 1, "kcal": 2000},
        {"label": "Young children", "count": 0, "kcal": 1000},
    ],
    "water_gal_per_person": 1.0,
    "goal_food_days": 0,  # 0 = no goal
    "goal_water_days": 0,
    "alert_time": "08:00",
    "alerts_on": True,
    # For each kind of date: send alerts, how many days before, and when to tag it as approaching.
    "warn": {k: {"alert": True, "days": [60, 30, 7, 0], "soon": 60} for k in ("best_by", "shelf_life", "expires", "rotate")},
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
    c.execute("BEGIN IMMEDIATE")  # a migration happens completely or not at all
    if version == 0:
        c.execute("INSERT OR IGNORE INTO locations(name) VALUES ('Storage room')")
    if version == 1:  # 0.3: part-used packages
        for col in ("net_g REAL", "serving_cups REAL", "bulk INTEGER NOT NULL DEFAULT 0"):
            c.execute(f"ALTER TABLE products ADD COLUMN {col}")
        c.executemany("UPDATE products SET net_g=? WHERE id=?", [
            (units.weight_g(size), id_) for id_, size in c.execute("SELECT id, size FROM products WHERE category IN ('food','other')").fetchall()])
    if version in (1, 2):  # 0.4: best by and shelf life are separate dates
        for sql in ("products ADD COLUMN warn TEXT NOT NULL DEFAULT '{}'", "products ADD COLUMN packaging TEXT NOT NULL DEFAULT ''", "lots ADD COLUMN packaging TEXT NOT NULL DEFAULT ''",
                    "lots ADD COLUMN packed_on TEXT", "lots ADD COLUMN shelf_months INTEGER"):
            c.execute(f"ALTER TABLE {sql}")
        # A date that is exactly check-in plus the usual shelf life was Granary's estimate, not one from the package.
        c.execute("""UPDATE lots SET packed_on=added_on, due_on=NULL,
                       shelf_months=(SELECT max(1, round(shelf_days/30.4375)) FROM products WHERE id=product_id)
                     WHERE due_on=(SELECT date(lots.added_on, '+'||p.shelf_days||' days') FROM products p
                                   WHERE p.id=product_id AND p.rotate_days IS NULL AND p.category IN ('food','other'))""")
        c.execute("ALTER TABLE products RENAME COLUMN shelf_days TO shelf_months")
        c.execute("UPDATE products SET shelf_months=max(1, round(shelf_months/30.4375)) WHERE shelf_months IS NOT NULL")
        old = c.execute("SELECT value FROM settings WHERE key='alert_days'").fetchone()
        if old:  # one list of days used to cover every kind of date
            days = json.loads(old[0])
            c.execute("INSERT OR REPLACE INTO settings VALUES ('warn',?)",
                      (json.dumps({k: {"alert": True, "days": days, "soon": max(days)} for k in DEFAULTS["warn"]}),))
            c.execute("DELETE FROM settings WHERE key='alert_days'")
    if version in (1, 2, 3):  # 0.4.1: units as typed, and the label's serving size
        for col in ("weight_unit", "volume_unit", "serving_size"):
            c.execute(f"ALTER TABLE products ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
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
