"""Nightly copies of the inventory, and restoring them.

Backups never contain the Gmail or ntfy sign-ins, so they're safe to keep on a shared drive.
"""
import logging
import os
import re
import shutil
import sqlite3
import tempfile
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

from . import db

log = logging.getLogger("granary.backups")
SECRETS = ("ntfy_token", "gmail_client_secret", "gmail_refresh_token", "gmail_verifier", "gmail_state")
STATUS = ("last_backup", "backup_error")
DAILY = re.compile(r"granary-(\d{4}-\d\d)-\d\d\.db")
SAFETY = re.compile(r"granary-\d{4}-\d\d-\d\d-\d{6}-before-restore\.db")


class BackupError(Exception):
    pass


def folder() -> Path:
    return Path(os.environ.get("GRANARY_BACKUPS") or db.path().parent / "backups")


def snapshot(dest: Path):
    """A consistent copy of the live database, without sign-ins."""
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "copy.db"
        with closing(sqlite3.connect(db.path(), timeout=15)) as src, closing(sqlite3.connect(copy)) as dst:
            src.backup(dst)
            dst.execute(f"DELETE FROM settings WHERE key IN ({','.join('?' * len(SECRETS))})", SECRETS)
            dst.commit()
            dst.execute("VACUUM")  # really removes the deleted rows from the file
        part = dest.with_suffix(".part")
        shutil.copyfile(copy, part)
        os.replace(part, dest)


def prune():
    """Keep 14 days, then one a month for a year, and the last 3 made before a restore."""
    daily = sorted((p for p in folder().iterdir() if DAILY.fullmatch(p.name)), reverse=True)
    months = {}
    for p in daily:
        months.setdefault(DAILY.fullmatch(p.name)[1], p)
    keep = set(daily[:14]) | set(list(months.values())[:12])
    safety = sorted((p for p in folder().iterdir() if SAFETY.fullmatch(p.name)), reverse=True)
    for p in (set(daily) - keep) | set(safety[3:]):
        p.unlink()


def run():
    """Make today's backup, and record how it went."""
    error = ""
    try:
        folder().mkdir(parents=True, exist_ok=True)
        snapshot(folder() / f"granary-{date.today()}.db")
        prune()
    except (OSError, sqlite3.Error) as e:
        log.exception("Backup failed")
        error = f"Can't write to the backup folder ({getattr(e, 'strerror', None) or e})"
    with db.connect() as c:
        db.put_settings(c, {"backup_error": error, **({} if error else {"last_backup": f"{datetime.now():%Y-%m-%d %H:%M}"})})
    if error:
        raise BackupError(error)


def listing() -> list[dict]:
    try:
        files = [(p.name, p.stat()) for p in folder().glob("*.db") if p.is_file()]
    except OSError:
        return []
    return [{"name": n, "size": s.st_size, "modified": f"{datetime.fromtimestamp(s.st_mtime):%Y-%m-%d %H:%M}"}
            for n, s in sorted(files, key=lambda f: f[1].st_mtime, reverse=True)]


def restore(name: str):
    """Replace the inventory with a backup. The current one is backed up first; sign-ins are kept."""
    if name not in {f["name"] for f in listing()}:
        raise BackupError("That backup isn't in the backup folder")
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "copy.db"
        try:
            shutil.copyfile(folder() / name, copy)
            with closing(sqlite3.connect(copy)) as c:
                ok = c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                version = c.execute("PRAGMA user_version").fetchone()[0]
        except (OSError, sqlite3.Error) as e:
            raise BackupError("That file is damaged or isn't a Granary backup") from e
        if not ok or not {"products", "lots", "codes", "events", "settings"} <= tables:
            raise BackupError("That file is damaged or isn't a Granary backup")
        if version > db.SCHEMA_VERSION:
            raise BackupError("That backup is from a newer Granary. Update Granary first.")
        try:
            snapshot(folder() / f"granary-{datetime.now():%Y-%m-%d-%H%M%S}-before-restore.db")
        except (OSError, sqlite3.Error) as e:
            raise BackupError("Couldn't back up the current inventory first, so nothing was changed") from e
        with db.connect() as c:
            s = db.get_settings(c)
        with closing(sqlite3.connect(copy)) as src, closing(sqlite3.connect(db.path(), timeout=15)) as live:
            src.backup(live)
        db.init()  # brings an older backup up to date
        with db.connect() as c:
            db.put_settings(c, {k: s[k] for k in SECRETS + STATUS if k in s})
