"""Stock movements and the supply totals."""
import json
import math
import uuid
from datetime import date, timedelta

from .db import get_settings


TINY = 1e-6  # packages; far below any amount someone would measure


class StockError(Exception):
    pass


def _log(c, txn, action, product_id, lot_id, delta):
    c.execute("INSERT INTO events(txn,action,product_id,lot_id,delta) VALUES (?,?,?,?,?)",
              (txn, action, product_id, lot_id, delta))


# When a lot's shelf life ends. Medicine goes by its expiration date, and rotated items by their rotation.
ENDS = """CASE WHEN p.rotate_days IS NULL AND p.category IN ('food','other')
          THEN date(l.packed_on, '+'||l.shelf_months||' months') END"""
LAST = f"COALESCE({ENDS}, l.due_on)"  # the date that decides what to use first
LOT_KEYS = ("due_on", "packaging", "packed_on", "shelf_months")


def _put(c, product_id, location_id, qty, lot: dict) -> int:
    """Add to the matching lot (same item, place, dates and packaging), or start one."""
    values = [product_id, location_id, *(lot[k] for k in LOT_KEYS)]
    row = c.execute("SELECT id FROM lots WHERE product_id=? AND location_id IS ? AND "
                    + " AND ".join(f"{k} IS ?" for k in LOT_KEYS) + " AND qty>0", values).fetchone()
    if row:
        c.execute("UPDATE lots SET qty=qty+? WHERE id=?", (qty, row["id"]))
        return row["id"]
    return c.execute(f"INSERT INTO lots(product_id,location_id,{','.join(LOT_KEYS)},qty) VALUES (?,?,?,?,?,?,?)",
                     [*values, qty]).lastrowid


def _dates(c, lot_id) -> dict:
    return dict(c.execute(f"""SELECT l.due_on, l.packaging, l.shelf_months, {ENDS} AS ends_on
                              FROM lots l JOIN products p ON p.id=l.product_id WHERE l.id=?""", (lot_id,)).fetchone())


def has_shelf_life(product) -> bool:
    return product["category"] in ("food", "other") and not product["rotate_days"]


def usual(product) -> dict:
    keep = has_shelf_life(product)
    return {"packaging": product["packaging"] if keep else "", "shelf_months": product["shelf_months"] if keep else None}


def default_due(c, product) -> str | None:
    if product["rotate_days"]:
        return (date.today() + timedelta(days=product["rotate_days"])).isoformat()
    if product["category"] == "medicine" and product["shelf_months"]:
        return c.execute("SELECT date('now','localtime',?)", (f"+{product['shelf_months']} months",)).fetchone()[0]
    return None


def check_in(c, product, qty, location_id=None, due_on=None, chosen=None) -> dict:
    """`chosen` overrides the item's usual packaging and shelf life."""
    lot = {"due_on": due_on or default_due(c, product), **usual(product), **(chosen or {})}
    lot["packed_on"] = date.today().isoformat() if lot["shelf_months"] else None
    txn = uuid.uuid4().hex
    id_ = _put(c, product["id"], location_id, qty, lot)
    _log(c, txn, "in", product["id"], id_, qty)
    return {"txn": txn, "qty": qty, **_dates(c, id_)}


def follow_usual(c, old, new):
    """After an item's usual packaging or shelf life is edited, update the lots that still had the old one."""
    if not has_shelf_life(new):
        return
    was, now = usual(old), usual(new)
    if was["packaging"] != now["packaging"]:
        c.execute("UPDATE lots SET packaging=? WHERE product_id=? AND packaging=?", (now["packaging"], new["id"], was["packaging"]))
    if was["shelf_months"] != now["shelf_months"]:
        c.execute("""UPDATE lots SET shelf_months=?1, packed_on=CASE WHEN ?1 IS NULL THEN NULL ELSE COALESCE(packed_on, added_on) END
                     WHERE product_id=?2 AND shelf_months IS ?3""", (now["shelf_months"], new["id"], was["shelf_months"]))


def warn_settings(s: dict, product) -> dict:
    """The default for each kind of date, or the item's own setting where it has one."""
    return {**s["warn"], **json.loads(product["warn"])}


def dates_of(lot) -> dict[str, str]:
    """Each date on a lot, by what it means."""
    kind = "rotate" if lot["rotate_days"] else "expires" if lot["category"] == "medicine" else "best_by"
    return {k: v for k, v in ((kind, lot["due_on"]), ("shelf_life", lot["ends_on"])) if v}


def days_left(on: str, today: date) -> int:
    return (date.fromisoformat(on) - today).days


TAGS = ("Approaching Best-By", "Past Best-By", "Approaching Shelf Life", "Expired")


def tags(lot, warn: dict, today: date) -> list[str]:
    """Worked out from the dates each time, so they're never out of date. Medicine's expiration ends its shelf life."""
    left = {k: days_left(on, today) for k, on in dates_of(lot).items()}
    end = "expires" if "expires" in left else "shelf_life"
    if left.get(end, 0) < 0:
        return ["Expired"]
    out = []
    if "best_by" in left and left["best_by"] <= warn["best_by"]["soon"]:
        out.append("Past Best-By" if left["best_by"] < 0 else "Approaching Best-By")
    if end in left and left[end] <= warn[end]["soon"]:
        out.append("Approaching Shelf Life")
    return out


def check_out(c, product, qty, lot_id=None) -> dict:
    """Take first from the lots that run out of time soonest, or only from one lot. Says which ones to grab."""
    lots = c.execute(
        f"""SELECT l.*, {ENDS} AS ends_on, loc.name AS location FROM lots l JOIN products p ON p.id=l.product_id
            LEFT JOIN locations loc ON loc.id=l.location_id
            WHERE product_id=? AND qty>0 ORDER BY {LAST} IS NULL, {LAST}, l.due_on IS NULL, l.due_on, l.id""", (product["id"],)).fetchall()
    if lot_id is not None:
        lots = [l for l in lots if l["id"] == lot_id]
    have = sum(l["qty"] for l in lots)
    if have <= 0:
        raise StockError("None in stock")
    if have < qty - TINY:
        raise StockError(f"Only {have:.4g} in stock")
    txn, left, taken = uuid.uuid4().hex, qty, []
    for lot in lots:
        if left <= TINY:
            break
        n = min(left, lot["qty"])
        if lot["qty"] - n < TINY:
            n = lot["qty"]  # don't leave a crumb behind from rounding
        c.execute("UPDATE lots SET qty=qty-? WHERE id=?", (n, lot["id"]))
        _log(c, txn, "out", product["id"], lot["id"], -n)
        taken.append({"qty": n, **{k: lot[k] for k in ("id", "due_on", "ends_on", "packaging", "location")}})
        left -= n
    return {"txn": txn, "taken": taken, "qty": qty}


def undo(c, txn) -> int:
    """Reverse one scan. Returns the product id."""
    events = c.execute("SELECT * FROM events WHERE txn=? AND undone=0", (txn,)).fetchall()
    if not events:
        raise StockError("Nothing to undo")
    for e in events:
        have = c.execute("SELECT qty FROM lots WHERE id=?", (e["lot_id"],)).fetchone()["qty"]
        if have - e["delta"] < -1e-9:
            raise StockError("Some of these have already been checked out")
        c.execute("UPDATE lots SET qty=max(0,qty-?) WHERE id=?", (e["delta"], e["lot_id"]))
    c.execute("UPDATE events SET undone=1 WHERE txn=?", (txn,))
    return events[0]["product_id"]


def revise(c, txn, changes: dict) -> dict:
    """Change the date, packaging or shelf life of just the units from one check-in, not the whole lot."""
    e = c.execute("SELECT * FROM events WHERE txn=? AND undone=0 AND action='in'", (txn,)).fetchone()
    if not e:
        raise StockError("That check-in was undone")
    lot = dict(c.execute("SELECT * FROM lots WHERE id=?", (e["lot_id"],)).fetchone())
    new = {**{k: lot[k] for k in LOT_KEYS}, **changes}
    new["packed_on"] = (new["packed_on"] or date.today().isoformat()) if new["shelf_months"] else None
    id_ = lot["id"]
    if any(lot[k] != new[k] for k in LOT_KEYS):
        if lot["qty"] < e["delta"] - 1e-9:
            raise StockError("Some of these have already been checked out")
        c.execute("UPDATE lots SET qty=max(0,qty-?) WHERE id=?", (e["delta"], id_))
        id_ = _put(c, lot["product_id"], lot["location_id"], e["delta"], new)
        c.execute("UPDATE events SET lot_id=? WHERE id=?", (id_, e["id"]))
    return {"txn": txn, "qty": e["delta"], **_dates(c, id_)}


def adjust(c, lot, qty):
    if qty != lot["qty"]:
        c.execute("UPDATE lots SET qty=? WHERE id=?", (qty, lot["id"]))
        _log(c, uuid.uuid4().hex, "adjust", lot["product_id"], lot["id"], qty - lot["qty"])


def summary(c) -> dict:
    s = get_settings(c)
    today = date.today()
    rows = c.execute(
        f"""SELECT l.id, l.qty, l.due_on, l.packed_on, {ENDS} AS ends_on, loc.name AS location, p.id AS product_id, p.name, p.brand, p.category,
                  p.servings, p.kcal, p.protein, p.carbs, p.fat, p.gallons, p.rounds, p.caliber, p.rotate_days, p.warn
           FROM lots l JOIN products p ON p.id=l.product_id LEFT JOIN locations loc ON loc.id=l.location_id
           WHERE l.qty>0""").fetchall()
    food = dict(kcal=0.0, protein=0.0, carbs=0.0, fat=0.0, kcal_past_due=0.0)
    water = dict(gallons=0.0)
    ammo, incomplete, due = {}, {}, []
    counts = dict(food=0, water=0, medicine=0, ammo=0, other=0)
    for r in rows:
        counts[r["category"]] += r["qty"]
        past = (r["ends_on"] or r["due_on"] or "9999") < today.isoformat()
        servings = r["qty"] * (r["servings"] or 0)
        for k in ("kcal", "protein", "carbs", "fat"):
            food[k] += servings * (r[k] or 0)
        if past:
            food["kcal_past_due"] += servings * (r["kcal"] or 0)
        water["gallons"] += r["qty"] * (r["gallons"] or 0)
        if r["category"] == "ammo":
            key = r["caliber"] or "Caliber not set"
            ammo[key] = ammo.get(key, 0) + r["qty"] * (r["rounds"] or 0)
        missing = {"food": r["kcal"] is None or not r["servings"],
                   "water": not r["gallons"], "ammo": not r["rounds"]}
        if missing.get(r["category"]):
            incomplete[r["product_id"]] = {"id": r["product_id"], "name": r["name"], "category": r["category"]}
        warn = warn_settings(s, r)
        for kind, on in dates_of(r).items():
            left = days_left(on, today)
            if kind == "best_by" and left < 0 and r["ends_on"]:
                continue  # still within its shelf life
            if left <= warn[kind]["soon"]:
                due.append({"lot_id": r["id"], "product_id": r["product_id"], "name": r["name"], "brand": r["brand"],
                            "qty": r["qty"], "kind": kind, "due_on": on, "days_left": left, "location": r["location"],
                            "ends_on": r["ends_on"]})
    people = sum(g["count"] for g in s["household"])
    daily = sum(g["count"] * g["kcal"] for g in s["household"])
    food["daily_kcal"] = daily
    food["goal_days"], water["goal_days"] = s["goal_food_days"], s["goal_water_days"]
    food["days"] = food["kcal"] / daily if daily else None
    water["daily_gallons"] = people * s["water_gal_per_person"]
    water["days"] = water["gallons"] / water["daily_gallons"] if water["daily_gallons"] else None
    low = [dict(r) for r in c.execute(
        """SELECT p.id, p.name, p.min_qty, COALESCE(SUM(l.qty),0) AS qty FROM products p
           LEFT JOIN lots l ON l.product_id=p.id WHERE p.min_qty>0
           GROUP BY p.id HAVING COALESCE(SUM(l.qty),0) < p.min_qty ORDER BY p.name""")]
    return {"food": food, "water": water, "ammo": ammo, "counts": counts, "people": people,
            "due": sorted(due, key=lambda d: d["due_on"]), "low": low,
            "incomplete": sorted(incomplete.values(), key=lambda p: p["name"])}


def shopping(c) -> dict:
    """What to buy: items below their minimum, and what the food and water goals still need."""
    totals = summary(c)
    food, water = totals["food"], totals["water"]
    items = [dict(r) for r in c.execute(
        """SELECT p.id, p.name, p.brand, p.size, p.category, p.min_qty, COALESCE(SUM(l.qty),0) AS have,
                  p.min_qty - COALESCE(SUM(l.qty),0) AS need
           FROM products p LEFT JOIN lots l ON l.product_id=p.id WHERE p.min_qty>0
           GROUP BY p.id HAVING need > 1e-9 ORDER BY p.category, p.name COLLATE NOCASE""")]

    for i in items:  # an opened package still means buying a whole one
        i["need"], i["have"] = math.ceil(i["need"] - TINY), round(i["have"], 2)

    def goal(kind, unit, have, daily, days, per_unit):
        short = days * daily - have
        if short <= 1e-6:
            return None
        # Put the gap in terms of things this household already keeps.
        examples = [{"id": r["id"], "name": r["name"], "count": math.ceil(short / r["each"])} for r in c.execute(
            f"""SELECT p.id, p.name, {per_unit} AS each FROM products p JOIN lots l ON l.product_id=p.id
                WHERE {per_unit} > 0 AND l.qty > 0 GROUP BY p.id ORDER BY SUM(l.qty) * {per_unit} DESC LIMIT 3""")]
        return {"kind": kind, "unit": unit, "goal_days": days, "have_days": have / daily, "short": short,
                "examples": examples}
    goals = [goal("food", "calories", food["kcal"], food["daily_kcal"], food["goal_days"], "p.kcal * p.servings"),
             goal("water", "gallons", water["gallons"], water["daily_gallons"], water["goal_days"], "p.gallons")]
    return {"items": items, "goals": [g for g in goals if g], "has_goals": bool(food["goal_days"] or water["goal_days"])}


def shopping_text(shop: dict) -> str:
    lines = [f"- {i['need']:g} x {(i['brand'] + ' ' + i['name']).strip()}" + (f" ({i['size']})" if i["size"] else "")
             + f", have {i['have']:g} of {i['min_qty']:g}" for i in shop["items"]]
    for g in shop["goals"]:
        lines.append(f"- {g['kind'].title()}: {g['short']:,.0f} more {g['unit']} to reach {g['goal_days']} days"
                     + ((". Any one of: " if len(g["examples"]) > 1 else ". That's about ") + ", ".join(f"{e['count']:,} x {e['name']}" for e in g["examples"]) if g["examples"] else ""))
    return "\n".join(lines)
