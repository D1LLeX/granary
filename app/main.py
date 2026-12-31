import base64
import csv
import io
import json
import logging
import os
import re
import secrets
import sqlite3
import tempfile
import threading
from contextlib import asynccontextmanager
from datetime import date, timedelta
from html import escape
from pathlib import Path
from typing import Annotated, Literal

import barcode
import segno
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from . import __version__, alerts, backups, codes, db, inventory, lookup, scheduler, units, updates

logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)  # its request log would include barcodes
STATIC = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_):
    db.init()
    stop = threading.Event()
    threading.Thread(target=scheduler.loop, args=(stop,), daemon=True).start()
    yield
    stop.set()


app = FastAPI(title="Granary", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)


@app.middleware("http")
async def guard(request: Request, call_next):
    password = os.environ.get("GRANARY_PASSWORD", "")
    if password and request.url.path != "/api/health":
        try:
            sent = base64.b64decode(request.headers.get("authorization", "").removeprefix("Basic ")).decode()
        except ValueError:
            sent = ""
        if not secrets.compare_digest(sent.partition(":")[2].encode(), password.encode()):
            return Response("Password required", 401, {"WWW-Authenticate": 'Basic realm="Granary"'})
    # Other websites can't add this header, so they can't change the inventory through your browser.
    if request.method not in ("GET", "HEAD") and request.headers.get("x-granary") != "1":
        return JSONResponse({"detail": "Missing X-Granary header"}, 403)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-cache"
    return response


@app.exception_handler(inventory.StockError)
async def stock_error(_, e):
    return JSONResponse({"detail": str(e)}, 409)


@app.exception_handler(alerts.AlertError)
async def alert_error(_, e):
    return JSONResponse({"detail": str(e)}, 502)


@app.exception_handler(backups.BackupError)
async def backup_error(_, e):
    return JSONResponse({"detail": str(e)}, 409)


@app.exception_handler(updates.UpdateError)
async def update_error(_, e):
    return JSONResponse({"detail": str(e)}, 409)


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
Code = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Qty = Annotated[float, Field(gt=0, le=100000, allow_inf_nan=False)]
Amount = Annotated[float, Field(ge=0, le=1e7, allow_inf_nan=False)]
Days = Annotated[int, Field(gt=0, le=36500)]


Packaging = Literal["", "original", "mylar", "mylar_o2", "vacuum", "can", "other"]
Months = Annotated[int, Field(gt=0, le=1200)]


Kind = Literal["best_by", "shelf_life", "expires", "rotate"]


class Warn(BaseModel):
    alert: bool
    days: Annotated[list[Annotated[int, Field(ge=0, le=3650)]], Field(min_length=1, max_length=10),
                    AfterValidator(lambda v: sorted(set(v), reverse=True))]
    soon: Annotated[int, Field(ge=0, le=3650)]


class ProductIn(BaseModel):
    name: Name
    brand: Text = ""
    category: Literal["food", "water", "medicine", "ammo", "other"]
    size: Text = ""
    servings: Amount | None = None
    kcal: Amount | None = None
    protein: Amount | None = None
    carbs: Amount | None = None
    fat: Amount | None = None
    gallons: Amount | None = None
    net_g: Amount | None = None
    weight_unit: Literal["", "lb", "oz", "g", "kg"] = ""  # how net_g and gallons were typed in
    volume_unit: Literal["", "gal", "qt", "fl oz", "L", "ml"] = ""
    serving_cups: Amount | None = None
    serving_size: Text = ""
    bulk: bool = False
    rounds: Annotated[int, Field(ge=0, le=10**7)] | None = None
    caliber: Text = ""
    packaging: Packaging = ""
    shelf_months: Months | None = None
    rotate_days: Days | None = None
    min_qty: Amount | None = None
    warn: dict[Kind, Warn] = {}  # only what differs from the defaults in Settings
    notes: Text = ""


class NewProduct(ProductIn):
    code: Code | None = None


class ScanIn(BaseModel):
    code: Code
    mode: Literal["in", "out"]
    qty: Qty = 1
    location_id: int | None = None
    due_on: date | None = None
    packaging: Packaging = ""           # these two override the item's usual ones only if sent
    shelf_months: Months | None = None


class UseIn(BaseModel):
    amount: Qty
    unit: Literal["each", "servings", "cups", "lb", "oz", "g", "gal", "rounds"]
    lot_id: int | None = None  # otherwise, whichever runs out of time first


class CodeIn(BaseModel):
    code: Code | None = None
    qty: Qty = 1


class ReviseIn(BaseModel):  # only what is sent gets changed
    due_on: date | None = None
    packaging: Packaging = ""
    shelf_months: Months | None = None


class LotIn(BaseModel):
    qty: Amount
    due_on: date | None
    location_id: int | None
    packaging: Packaging = ""           # these three stay as they are unless sent
    shelf_months: Months | None = None
    packed_on: date | None = None


class LocationIn(BaseModel):
    name: Name


class Group(BaseModel):
    label: Name
    count: Annotated[int, Field(ge=0, le=1000)]
    kcal: Annotated[int, Field(ge=0, le=20000)]


class SettingsIn(BaseModel):
    household: Annotated[list[Group], Field(max_length=20)] | None = None
    water_gal_per_person: Annotated[float, Field(ge=0, le=100)] | None = None
    goal_food_days: Annotated[int, Field(ge=0, le=36500)] | None = None
    goal_water_days: Annotated[int, Field(ge=0, le=36500)] | None = None
    alerts_on: bool | None = None
    warn: dict[Kind, Warn] | None = None
    alert_time: Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")] | None = None
    online_lookup: bool | None = None
    ntfy_url: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^https?://\S+$")] | None = None
    ntfy_topic: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[-_A-Za-z0-9]{0,64}$")] | None = None
    ntfy_token: Text | None = None
    gmail_to: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^([^\s@,]+@[^\s@,]+)?$")] | None = None


class RestoreIn(BaseModel):
    name: Annotated[str, StringConstraints(max_length=200)]


class GmailStart(BaseModel):
    client_id: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"\.apps\.googleusercontent\.com$")]
    client_secret: Text = ""


class GmailFinish(BaseModel):
    url: Annotated[str, StringConstraints(max_length=4000)]


PRODUCT_COLS = list(ProductIn.model_fields)


def get_or_404(c, table, id_):
    row = c.execute(f"SELECT * FROM {table} WHERE id=?", (id_,)).fetchone()
    if not row:
        raise HTTPException(404, "Not found")
    return row


def product_values(p: ProductIn) -> dict:
    data = p.model_dump()
    data["warn"] = json.dumps(data["warn"])
    if data["serving_cups"] is None:
        data["serving_cups"] = units.cups(data["serving_size"])
    if data["net_g"] is None and data["category"] in ("food", "other"):
        data["net_g"] = units.weight_g(data["size"])
    return data


def add_product(c, data: dict) -> int:
    data = {**product_values(ProductIn(**{k: v for k, v in data.items() if k in PRODUCT_COLS})),
            "source": data.get("source", "manual")}
    return c.execute(f"INSERT INTO products({','.join(data)}) VALUES ({','.join('?' * len(data))})",
                     list(data.values())).lastrowid


def add_code(c, product_id, code, qty=1) -> str:
    if not code:
        n = c.execute("SELECT COALESCE(MAX(CAST(substr(code,5) AS INTEGER)),0)+1 AS n FROM codes "
                      "WHERE code LIKE 'GRN-%'").fetchone()["n"]
        code = f"GRN-{n:06d}"
    else:
        code = codes.parse(code).code
    if code in codes.CONTROL:
        raise HTTPException(409, "That code is one of Granary's control cards")
    try:
        c.execute("INSERT INTO codes VALUES (?,?,?)", (code, product_id, qty))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "That barcode already belongs to an item")
    return code


def product_view(c, id_) -> dict:
    p = dict(get_or_404(c, "products", id_))
    p["codes"] = [dict(r) for r in c.execute("SELECT code, qty FROM codes WHERE product_id=? ORDER BY code", (id_,))]
    p["lots"] = [dict(r) for r in c.execute(
        f"""SELECT l.id, l.qty, l.packaging, l.packed_on, l.shelf_months, {inventory.ENDS} AS ends_on,
            l.due_on, l.added_on, l.location_id, loc.name AS location FROM lots l JOIN products p ON p.id=l.product_id
           LEFT JOIN locations loc ON loc.id=l.location_id
           WHERE product_id=? AND qty>0 ORDER BY {inventory.LAST} IS NULL, {inventory.LAST}, l.due_on""", (id_,))]
    warn = inventory.warn_settings(db.get_settings(c), p)
    for l in p["lots"]:
        l["tags"] = inventory.tags({**p, **l}, warn, date.today())
    p["warn"] = json.loads(p["warn"])
    p["qty"] = sum(l["qty"] for l in p["lots"])
    p["units"] = units.per_package(p)
    p["serving"] = units.serving(p)
    return p


@app.get("/api/health")
def health():
    with db.connect() as c:
        c.execute("SELECT 1")
    return {"ok": True, "version": __version__}


@app.get("/api/summary")
def summary():
    with db.connect() as c:
        out = inventory.summary(c)
        s = db.get_settings(c)
    out["problems"] = [f"Alerts aren't being sent. {s[f'{ch}_error']}"
                       for ch in alerts.channels(s) if s["alerts_on"] and s.get(f"{ch}_error")]
    if s.get("backup_error"):
        out["problems"].append(f"Backups aren't working. {s['backup_error']}")
    return out


@app.post("/api/scan")
def scan(body: ScanIn):
    parsed = codes.parse(body.code)
    if parsed.code in codes.CONTROL:
        return {"status": "control", "action": codes.CONTROL[parsed.code]}

    def find(c):
        return c.execute("SELECT product_id, qty FROM codes WHERE code=?", (parsed.code,)).fetchone()

    with db.connect() as c:
        hit, online = find(c), db.get_settings(c)["online_lookup"]
    found, reason = None, "not_found"
    if not hit and body.mode == "in":
        if online:
            try:
                found = lookup.lookup(parsed.code)  # outside the transaction: it can take seconds
            except lookup.Offline:
                reason = "offline"
        else:
            reason = "lookup_off"
    with db.connect() as c:
        hit = find(c)
        if not hit and found:
            add_code(c, add_product(c, found), parsed.code)
            hit = find(c)
        if not hit:
            return {"status": "unknown", "code": parsed.code, "reason": reason, "due_on": parsed.due_on}
        if body.location_id is not None and not c.execute(
                "SELECT 1 FROM locations WHERE id=?", (body.location_id,)).fetchone():
            raise HTTPException(409, "That storage place was removed. Pick another and scan again.")
        product = get_or_404(c, "products", hit["product_id"])
        qty = body.qty * hit["qty"]
        if body.mode == "in":
            due = body.due_on.isoformat() if body.due_on else parsed.due_on
            result = inventory.check_in(c, product, qty, body.location_id, due,
                                        body.model_dump(include={"packaging", "shelf_months"} & body.model_fields_set))
        elif product["bulk"]:
            view = product_view(c, product["id"])
            if not view["qty"]:
                raise inventory.StockError("None in stock")
            return {"status": "ask", "product": view}
        else:
            result = inventory.check_out(c, product, qty)
        return {"status": body.mode, "code": parsed.code, **result, "product": product_view(c, product["id"])}


@app.post("/api/products/{id_}/use")
def use(id_: int, body: UseIn):
    """Check out any amount: whole packages, or part of one."""
    with db.connect() as c:
        product = get_or_404(c, "products", id_)
        per = units.per_package(product).get(body.unit)
        if not per:
            raise HTTPException(409, f"Granary doesn't know how many {units.NAMES[body.unit][1]} a package holds")
        have = c.execute("SELECT COALESCE(SUM(qty),0) FROM lots WHERE product_id=?1 AND (?2 IS NULL OR id=?2)",
                         (id_, body.lot_id)).fetchone()[0]
        if 0 < have < body.amount / per - inventory.TINY:
            raise inventory.StockError(f"Only {units.say(have * per, body.unit)} left")
        result = inventory.check_out(c, product, body.amount / per, body.lot_id)
        return {"status": "out", "used": units.say(body.amount, body.unit), **result, "product": product_view(c, id_)}


@app.post("/api/txns/{txn}/undo")
def undo(txn: str):
    with db.connect() as c:
        return {"product": product_view(c, inventory.undo(c, txn))}


@app.post("/api/txns/{txn}/date")
def revise(txn: str, body: ReviseIn):
    with db.connect() as c:
        return inventory.revise(c, txn, body.model_dump(mode="json", exclude_unset=True))


@app.get("/api/products")
def products():
    with db.connect() as c:
        s, today, found = db.get_settings(c), date.today(), {}
        for r in c.execute(f"""SELECT p.id AS product_id, p.category, p.rotate_days, p.warn, l.id, l.qty, l.due_on, l.packaging, {inventory.ENDS} AS ends_on,
                                   loc.name AS location
                               FROM lots l JOIN products p ON p.id=l.product_id LEFT JOIN locations loc ON loc.id=l.location_id
                               WHERE l.qty>0 ORDER BY {inventory.LAST} IS NULL, {inventory.LAST}, l.due_on, l.id"""):
            found.setdefault(r["product_id"], []).append({
                **{k: r[k] for k in ("id", "qty", "due_on", "ends_on", "packaging", "location")},
                "tags": inventory.tags(r, inventory.warn_settings(s, r), today)})
        return [{**dict(r), "warn": json.loads(r["warn"]), "serving": units.serving(r), "lots": found.get(r["id"], []),
                 "tags": [t for t in inventory.TAGS if any(t in l["tags"] for l in found.get(r["id"], []))]} for r in c.execute(
            f"""SELECT p.*, COALESCE(SUM(l.qty),0) AS qty, MIN(CASE WHEN l.qty>0 THEN {inventory.LAST} END) AS next_due,
                      {inventory.ENDS} IS NOT NULL AS next_is_shelf_life  -- SQLite takes this from the MIN row
               FROM products p LEFT JOIN lots l ON l.product_id=p.id GROUP BY p.id ORDER BY p.name COLLATE NOCASE""")]


@app.post("/api/products", status_code=201)
def create_product(body: NewProduct):
    with db.connect() as c:
        id_ = add_product(c, body.model_dump())
        add_code(c, id_, body.code)
        return product_view(c, id_)


@app.get("/api/products/{id_}")
def read_product(id_: int):
    with db.connect() as c:
        return product_view(c, id_)


@app.put("/api/products/{id_}")
def update_product(id_: int, body: ProductIn):
    with db.connect() as c:
        old = get_or_404(c, "products", id_)
        data = product_values(body)
        c.execute(f"UPDATE products SET {','.join(f'{k}=?' for k in data)} WHERE id=?", [*data.values(), id_])
        inventory.follow_usual(c, old, {**data, "id": id_})
        return product_view(c, id_)


@app.delete("/api/products/{id_}", status_code=204)
def delete_product(id_: int):
    with db.connect() as c:
        get_or_404(c, "products", id_)
        c.execute("DELETE FROM products WHERE id=?", (id_,))


@app.post("/api/products/{id_}/codes", status_code=201)
def new_code(id_: int, body: CodeIn):
    with db.connect() as c:
        get_or_404(c, "products", id_)
        return {"code": add_code(c, id_, body.code, body.qty)}


@app.put("/api/lots/{id_}")
def update_lot(id_: int, body: LotIn):
    with db.connect() as c:
        lot = get_or_404(c, "lots", id_)
        if body.location_id is not None:
            get_or_404(c, "locations", body.location_id)
        inventory.adjust(c, lot, body.qty)
        new = {**dict(lot), **body.model_dump(mode="json", exclude_unset=True)}
        new["packed_on"] = (new["packed_on"] or lot["added_on"]) if new["shelf_months"] else None
        c.execute("UPDATE lots SET location_id=:location_id, due_on=:due_on, packaging=:packaging, packed_on=:packed_on, "
                  "shelf_months=:shelf_months WHERE id=:id", new)
        return product_view(c, lot["product_id"])


@app.post("/api/lots/{id_}/rotate")
def rotate(id_: int):
    with db.connect() as c:
        lot = get_or_404(c, "lots", id_)
        days = get_or_404(c, "products", lot["product_id"])["rotate_days"]
        if not days:
            raise HTTPException(409, "This item has no rotation schedule")
        due = (date.today() + timedelta(days=days)).isoformat()
        c.execute("UPDATE lots SET due_on=? WHERE id=?", (due, id_))
        inventory._log(c, secrets.token_hex(16), "rotate", lot["product_id"], id_, 0)
        return {"due_on": due}


@app.get("/api/history")
def history():
    with db.connect() as c:
        return [dict(r) for r in c.execute(
            """SELECT e.txn, e.ts, e.action, SUM(e.delta) AS delta, e.undone, p.name, p.id AS product_id
               FROM events e JOIN products p ON p.id=e.product_id
               GROUP BY e.txn ORDER BY MAX(e.id) DESC LIMIT 30""")]


@app.get("/api/locations")
def locations():
    with db.connect() as c:
        return [dict(r) for r in c.execute("SELECT * FROM locations ORDER BY id")]


@app.post("/api/locations", status_code=201)
def add_location(body: LocationIn):
    with db.connect() as c:
        try:
            c.execute("INSERT INTO locations(name) VALUES (?)", (body.name,))
        except sqlite3.IntegrityError:
            raise HTTPException(409, "That place already exists")
    return locations()


@app.delete("/api/locations/{id_}", status_code=204)
def delete_location(id_: int):
    with db.connect() as c:
        if c.execute("SELECT 1 FROM lots WHERE location_id=? AND qty>0", (id_,)).fetchone():
            raise HTTPException(409, "Move the items stored there first")
        c.execute("DELETE FROM locations WHERE id=?", (id_,))


def settings_view(s: dict) -> dict:
    """Settings for the screen. Tokens never leave the server."""
    out = {k: s[k] for k in SettingsIn.model_fields if k != "ntfy_token"}
    return {**out, "ntfy_token_set": bool(s["ntfy_token"]), "gmail_client_id": s["gmail_client_id"],
            "gmail_connected": bool(s["gmail_refresh_token"]), "version": __version__,
            "redirect_uri": alerts.redirect_uri()}


@app.get("/api/settings")
def read_settings():
    with db.connect() as c:
        return settings_view(db.get_settings(c))


@app.put("/api/settings")
def write_settings(body: SettingsIn):
    values = body.model_dump(exclude_none=True)
    with db.connect() as c:
        if "warn" in values:
            values["warn"] = {**db.get_settings(c)["warn"], **values["warn"]}
        db.put_settings(c, values)
        return settings_view(db.get_settings(c))


@app.post("/api/gmail/start")
def gmail_start(body: GmailStart):
    with db.connect() as c:
        return {"url": alerts.gmail_start(c, body.client_id, body.client_secret)}


@app.post("/api/gmail/finish")
def gmail_finish(body: GmailFinish):
    alerts.gmail_finish(body.url)
    return {"ok": True}


@app.post("/api/gmail/disconnect")
def gmail_disconnect():
    with db.connect() as c:
        db.put_settings(c, {"gmail_refresh_token": "", "gmail_error": ""})
    return {"ok": True}


@app.post("/api/alerts/test/{channel}")
def test_alert(channel: Literal["gmail", "ntfy"]):
    with db.connect() as c:
        s = db.get_settings(c)
    if channel not in alerts.channels(s):
        raise HTTPException(409, "Finish setting this up first")
    alerts.SENDERS[channel](s, "Granary Test", "Alerts are working. Expiration and rotation warnings will arrive here.")
    return {"ok": True}


@app.get("/api/shopping")
def shopping():
    with db.connect() as c:
        return inventory.shopping(c)


@app.post("/api/shopping/send")
def send_shopping():
    with db.connect() as c:
        s, text = db.get_settings(c), inventory.shopping_text(inventory.shopping(c))
    if not alerts.channels(s):
        raise HTTPException(409, "Set up Gmail or ntfy in Settings first")
    if not text:
        raise HTTPException(409, "There's nothing to buy")
    for ch in alerts.channels(s):
        alerts.SENDERS[ch](s, "Granary: Shopping List", text)
    return {"ok": True}


@app.get("/api/backups")
def list_backups():
    with db.connect() as c:
        s = db.get_settings(c)
    return {"files": backups.listing(), "last": s.get("last_backup"), "error": s.get("backup_error", "")}


@app.post("/api/backups")
def back_up_now():
    backups.run()
    return list_backups()


@app.post("/api/backups/restore")
def restore_backup(body: RestoreIn):
    backups.restore(body.name)
    return {"ok": True}


@app.get("/api/update")
def update_status():
    return updates.status()


@app.post("/api/update/check")
def check_for_updates():
    return updates.check()


@app.post("/api/update")
def update_now():
    if not updates.status()["can_update"]:
        raise updates.UpdateError("This copy of Granary can't update itself")
    backups.run()  # stops here if the inventory can't be saved first
    updates.request()
    return updates.status()


@app.get("/api/backup")
def download_backup():
    """A fresh backup as a download, so another machine can fetch copies on a schedule."""
    with tempfile.TemporaryDirectory() as tmp:
        backups.snapshot(Path(tmp) / "g.db")
        data = (Path(tmp) / "g.db").read_bytes()
    return Response(data, media_type="application/vnd.sqlite3",
                    headers={"Content-Disposition": f'attachment; filename="granary-{date.today()}.db"'})


@app.get("/api/export.csv")
def export():
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["name", "brand", "category", "size", "qty", "due_on", "packaging", "shelf_life_ends", "location", "servings_per_unit", "kcal_per_serving",
                "protein_g", "carbs_g", "fat_g", "gallons_per_unit", "rounds_per_unit", "caliber", "notes", "tags"])

    def safe(v):  # stop spreadsheets running text that looks like a formula
        return "'" + v if isinstance(v, str) and v[:1] in "=+-@\t\r" and v else v
    with db.connect() as c:
        s = db.get_settings(c)
        for r in c.execute(f"""SELECT p.name,p.brand,p.category,p.size,l.qty,l.due_on,l.packaging,{inventory.ENDS},loc.name,p.servings,p.kcal,p.protein,
                              p.carbs,p.fat,p.gallons,p.rounds,p.caliber,p.notes,p.warn,p.rotate_days,{inventory.ENDS} AS ends_on FROM lots l
                              JOIN products p ON p.id=l.product_id LEFT JOIN locations loc ON loc.id=l.location_id
                              WHERE l.qty>0 ORDER BY p.category,p.name,{inventory.LAST}"""):
            tags = inventory.tags(r, inventory.warn_settings(s, r), date.today())
            w.writerow([safe(v) for v in tuple(r)[:-3]] + ["; ".join(tags)])
    return Response(out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="granary-{date.today()}.csv"'})


# --- Labels ---------------------------------------------------------------

def qr_svg(code):
    return segno.make(code, error="m", micro=False).svg_inline(scale=4, border=2)


def bar_svg(code):
    out = io.BytesIO()
    barcode.get("code128", code, writer=barcode.writer.SVGWriter()).write(
        out, {"module_width": 0.3, "module_height": 12, "write_text": False, "quiet_zone": 4})
    svg = out.getvalue().decode()
    # The page's security policy blocks style="fill:black", so use plain attributes.
    return re.sub(r'style="fill:\s*(\w+);?"', r'fill="\1"', svg[svg.index("<svg"):])


def label_page(cards):
    body = "".join(f'<section><h1>{escape(t)}</h1><div class="codes">{qr_svg(c)}'
                   f'{bar_svg(c) if re.fullmatch(r"[ -~]{1,40}", c) else ""}</div><p><img src="/brand/mark-black.svg" alt=""> {escape(c)}</p></section>'
                   for t, c in cards)
    page = ('<!doctype html><html lang="en"><meta charset="utf-8"><title>Granary labels</title>'
            '<link rel="icon" href="/brand/favicon.svg"><link rel="stylesheet" href="/labels.css"><script src="/labels.js" defer></script>'
            f'<nav><a href="/">Back</a><button>Print</button></nav>{body}</html>')
    return HTMLResponse(page)


@app.get("/labels/cards")
def control_cards():
    return label_page([("Check In", "GRANARY-IN"), ("Check Out", "GRANARY-OUT"), ("Undo Last Scan", "GRANARY-UNDO")])


@app.get("/labels/{product_id}")
def labels(product_id: int):
    with db.connect() as c:
        p = product_view(c, product_id)
    return label_page([(p["name"] + (f" (x{k['qty']:g})" if k["qty"] != 1 else ""), k["code"]) for k in p["codes"]])


app.mount("/", StaticFiles(directory=STATIC, html=True))
