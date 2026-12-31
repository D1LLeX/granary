"""Daily jobs: the backup (after 2 am) and the warnings (at the time the user chose)."""
import logging
import threading
import time
from datetime import datetime

from . import alerts, backups, db

log = logging.getLogger("granary.scheduler")
RETRY = 3600


def _alerts_ok() -> bool:
    return all(r.startswith("sent") for r in alerts.run().values())


def _backup_ok() -> bool:
    try:
        backups.run()
        return True
    except backups.BackupError:
        return False


def loop(stop: threading.Event):
    # Each job runs once a day. If the machine was off at the time, it runs at the next start.
    done, retry_at = {}, {}
    while not stop.wait(20):
        now = datetime.now()
        try:
            with db.connect() as c:
                s = db.get_settings(c)
        except Exception:
            log.exception("Can't read settings")
            continue
        if s.get("last_backup", "")[:10] == f"{now:%Y-%m-%d}":
            done["backup"] = now.date()
        for name, at, job in (("backup", "02:00", _backup_ok), ("alerts", s["alert_time"], _alerts_ok)):
            if done.get(name) == now.date() or f"{now:%H:%M}" < at or time.monotonic() < retry_at.get(name, 0):
                continue
            try:
                ok = job()
            except Exception:
                log.exception("%s failed", name)
                ok = False
            if ok:
                done[name] = now.date()
            else:
                retry_at[name] = time.monotonic() + RETRY
