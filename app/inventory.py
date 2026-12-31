"""Stock movements and the supply totals."""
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


def _put(c, product_id, location_id, due_on, qty) -> int:
    """Add to the matching lot (same item, place and date), or start one."""
    row = c.execute("SELECT id FROM lots WHERE product_id=? AND location_id IS ? AND due_on IS ? AND qty>0",
                    (product_id, location_id, due_on)).fetchone()
    if row:
        c.execute("UPDATE lots SET qty=qty+? WHERE id=?", (qty, row["id"]))
        return row["id"]
    return c.execute("INSERT INTO lots(product_id,location_id,due_on,qty) VALUES (?,?,?,?)",
                     (product_id, location_id, due_on, qty)).lastrowid


def default_due(product) -> str | None:
    days = product["rotate_days"] or product["shelf_days"]
    return (date.today() + timedelta(days=days)).isoformat() if days else None


def check_in(c, product, qty, location_id=None, due_on=None) -> dict:
    due_on = due_on or default_due(product)
    txn = uuid.uuid4().hex
    lot = _put(c, product["id"], location_id, due_on, qty)
    _log(c, txn, "in", product["id"], lot, qty)
    return {"txn": txn, "due_on": due_on, "qty": qty}


def check_out(c, product, qty) -> dict:
    """Take from the soonest-due lots first, and say which ones to grab."""
    lots = c.execute(
        """SELECT l.*, loc.name AS location FROM lots l LEFT JOIN locations loc ON loc.id=l.location_id
           WHERE product_id=? AND qty>0 ORDER BY due_on IS NULL, due_on, l.id""", (product["id"],)).fetchall()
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
        taken.append({"qty": n, "due_on": lot["due_on"], "location": lot["location"]})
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


def redate(c, txn, due_on) -> dict:
    """Change the date on just the units from one check-in, not the whole lot."""
    e = c.execute("SELECT * FROM events WHERE txn=? AND undone=0 AND action='in'", (txn,)).fetchone()
    if not e:
        raise StockError("That check-in was undone")
    lot = c.execute("SELECT * FROM lots WHERE id=?", (e["lot_id"],)).fetchone()
    if lot["due_on"] != due_on:
        if lot["qty"] < e["delta"] - 1e-9:
            raise StockError("Some of these have already been checked out")
        c.execute("UPDATE lots SET qty=max(0,qty-?) WHERE id=?", (e["delta"], lot["id"]))
        new = _put(c, lot["product_id"], lot["location_id"], due_on, e["delta"])
        c.execute("UPDATE events SET lot_id=? WHERE id=?", (new, e["id"]))
    return {"txn": txn, "due_on": due_on, "qty": e["delta"]}


def adjust(c, lot, qty):
    if qty != lot["qty"]:
        c.execute("UPDATE lots SET qty=? WHERE id=?", (qty, lot["id"]))
        _log(c, uuid.uuid4().hex, "adjust", lot["product_id"], lot["id"], qty - lot["qty"])


def summary(c) -> dict:
    s = get_settings(c)
    today = date.today()
    rows = c.execute(
        """SELECT l.id, l.qty, l.due_on, loc.name AS location, p.id AS product_id, p.name, p.brand, p.category,
                  p.servings, p.kcal, p.protein, p.carbs, p.fat, p.gallons, p.rounds, p.caliber, p.rotate_days
           FROM lots l JOIN products p ON p.id=l.product_id LEFT JOIN locations loc ON loc.id=l.location_id
           WHERE l.qty>0""").fetchall()
    food = dict(kcal=0.0, protein=0.0, carbs=0.0, fat=0.0, kcal_past_due=0.0)
    water = dict(gallons=0.0)
    ammo, incomplete, due = {}, {}, []
    counts = dict(food=0, water=0, medicine=0, ammo=0, other=0)
    for r in rows:
        counts[r["category"]] += r["qty"]
        past = bool(r["due_on"]) and r["due_on"] < today.isoformat()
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
        if r["due_on"]:
            left = (date.fromisoformat(r["due_on"]) - today).days
            if left <= max(s["alert_days"], default=30):
                due.append({"lot_id": r["id"], "product_id": r["product_id"], "name": r["name"], "brand": r["brand"],
                            "qty": r["qty"], "due_on": r["due_on"], "days_left": left, "location": r["location"],
                            "rotate": bool(r["rotate_days"])})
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
