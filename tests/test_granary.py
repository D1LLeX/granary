import base64
import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import __version__, alerts, backups, codes, db, inventory, lookup, scheduler, units, updates
from app.main import app

BEANS = {"name": "Baked Beans", "brand": "Bush", "category": "food", "servings": 6, "kcal": 150,
         "protein": 7, "carbs": 30, "fat": 1, "source": "test"}

LOOP = scheduler.loop  # the fixture below switches it off


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("GRANARY_DB", str(tmp_path / "g.db"))
    monkeypatch.setattr(lookup, "lookup", lambda code: dict(BEANS) if code == "039400016144" else None)
    monkeypatch.setattr(scheduler, "loop", lambda stop: None)
    with TestClient(app, headers={"X-Granary": "1"}) as c:
        yield c


def scan(api, code="039400016144", mode="in", **kw):
    r = api.post("/api/scan", json={"code": code, "mode": mode, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def day(n):
    return (date.today() + timedelta(days=n)).isoformat()


# --- barcodes ---

@pytest.mark.parametrize("raw,want", [
    ("039400016144", "039400016144"), ("0039400016144", "039400016144"), ("00039400016144", "039400016144"),
    ("04252614", "042100005264"),        # UPC-E, last digit 1: published GS1 example
    ("96385074", "96385074"),            # EAN-8 stays as it is
    ("grn-000001", "GRN-000001"),
])
def test_normalise(raw, want):
    assert codes.normalise(raw) == want


def test_upce_all_rules_give_valid_codes():
    for last in range(10):
        found = [codes.expand_upce(f"012345{last}{c}") for c in range(10)]
        assert len([f for f in found if f]) == 1


GTIN = "00305730150200"


@pytest.mark.parametrize("raw,due", [
    (f"01{GTIN}17280331", "2028-03-31"),
    (f"01{GTIN}17280200", "2028-02-29"),                      # day 00 = end of month
    (f"]d201{GTIN}21ABC123\x1d1728033110LOT9", "2028-03-31"),  # serial first, then expiry
    (f"01{GTIN}15280101", "2028-01-01"),
    (f"01{GTIN}10LOT17280331", None),                         # inside the lot number: not a date
    (f"01{GTIN}17289931", None),
])
def test_gs1(raw, due):
    s = codes.parse(raw)
    assert (s.code, s.due_on) == ("305730150200", due)


# --- lookups ---

def test_off_per_serving():
    p = lookup.from_off({"product_name": "Beans", "brands": "A,B", "product_quantity": 794, "serving_quantity": "130",
                         "nutriments": {"energy-kcal_serving": 150, "proteins_100g": 5}})
    assert p["servings"] == 6.11 and p["kcal"] == 150 and p["protein"] == 6.5 and p["fat"] is None


def test_off_without_serving_size_uses_100g():
    p = lookup.from_off({"product_name": "Rice", "product_quantity": 1000, "nutriments": {"energy-kcal_100g": 360}})
    assert p["servings"] * p["kcal"] == 3600


def test_off_calories_unknown_is_not_zero():
    assert lookup.from_off({"product_name": "Mystery"})["kcal"] is None


def test_ndc():
    assert "0573-0150-20" in lookup.ndc_candidates("305730150200")
    assert lookup.ndc_candidates("039400016144") == []


# --- stock ---

def test_check_in_and_totals(api):
    r = scan(api)
    assert r["status"] == "in" and r["product"]["qty"] == 1
    scan(api, "0039400016144", qty=9)
    s = api.get("/api/summary").json()
    assert s["food"]["kcal"] == 9000 and s["food"]["days"] == 4.5 and s["food"]["protein"] == 420
    api.put("/api/settings", json={"household": [{"label": "Adults", "count": 2, "kcal": 2000},
                                                 {"label": "Kids", "count": 1, "kcal": 1000}]})
    assert api.get("/api/summary").json()["food"]["days"] == pytest.approx(1.8)


def test_check_out_takes_soonest_first(api):
    scan(api, qty=2, due_on=day(400))
    scan(api, qty=2, due_on=day(10))
    scan(api, qty=1)
    r = scan(api, mode="out", qty=3)
    assert [(t["qty"], t["due_on"]) for t in r["taken"]] == [(2, day(10)), (1, day(400))]
    assert api.post(f"/api/txns/{r['txn']}/undo").json()["product"]["qty"] == 5
    assert api.post(f"/api/txns/{r['txn']}/undo").status_code == 409


def test_check_out_more_than_stock_changes_nothing(api):
    scan(api)
    r = api.post("/api/scan", json={"code": "039400016144", "mode": "out", "qty": 2})
    assert r.status_code == 409 and "Only 1" in r.json()["detail"]
    assert api.get("/api/products").json()[0]["qty"] == 1


def test_undo_check_in_after_use_is_refused(api):
    r = scan(api)
    scan(api, mode="out")
    assert api.post(f"/api/txns/{r['txn']}/undo").status_code == 409


def test_redate_moves_only_that_scan(api):
    scan(api, qty=3)
    r = scan(api)
    api.post(f"/api/txns/{r['txn']}/date", json={"due_on": day(50)})
    lots = api.get(f"/api/products/{r['product']['id']}").json()["lots"]
    assert [(l["qty"], l["due_on"]) for l in lots] == [(1, day(50)), (3, None)]
    api.post(f"/api/txns/{r['txn']}/undo")
    assert api.get("/api/products").json()[0]["qty"] == 3


def test_unknown_offline_and_control(api, monkeypatch):
    assert scan(api, "012345678905")["reason"] == "not_found"

    def down(code):
        raise lookup.Offline
    monkeypatch.setattr(lookup, "lookup", down)
    assert scan(api, "012345678905")["reason"] == "offline"
    assert scan(api, "granary-out")["action"] == "out"


def test_removed_location(api):
    assert api.post("/api/scan", json={"code": "039400016144", "mode": "in", "location_id": 99}).status_code == 409


def test_custom_code_case_and_labels(api):
    p = api.post("/api/products", json={"name": "<b>9mm</b> FMJ", "category": "ammo", "rounds": 50, "caliber": "9mm"}).json()
    assert p["codes"][0]["code"] == "GRN-000001"
    api.post(f"/api/products/{p['id']}/codes", json={"code": "012345678905", "qty": 10})
    scan(api, "012345678905")
    assert api.get("/api/summary").json()["ammo"] == {"9mm": 500}
    assert api.post(f"/api/products/{p['id']}/codes", json={"code": "012345678905"}).status_code == 409
    page = api.get(f"/labels/{p['id']}").text
    assert "<b>" not in page and page.count("<svg") == 4
    assert api.get("/labels/cards").text.count("<svg") == 6
    assert "style=" not in api.get("/labels/cards").text  # the security policy would block it


def test_water_rotation(api):
    p = api.post("/api/products", json={"name": "Jug", "category": "water", "gallons": 5, "rotate_days": 180}).json()
    r = scan(api, p["codes"][0]["code"], qty=4)
    assert r["due_on"] == day(180)
    lot = r["product"]["lots"][0]
    api.put(f"/api/lots/{lot['id']}", json={"qty": 4, "due_on": day(-1), "location_id": None})
    s = api.get("/api/summary").json()
    assert s["water"]["days"] == 20 and s["due"][0]["days_left"] == -1
    assert api.post(f"/api/lots/{lot['id']}/rotate").json()["due_on"] == day(180)


def test_incomplete_and_low(api):
    p = api.post("/api/products", json={"name": "Mystery can", "category": "food", "min_qty": 5}).json()
    scan(api, p["codes"][0]["code"])
    s = api.get("/api/summary").json()
    assert s["incomplete"][0]["name"] == "Mystery can" and s["low"][0]["qty"] == 1


def test_bad_input(api):
    for bad in ({"qty": -1}, {"qty": 0}, {"due_on": "nope"}):
        assert api.post("/api/scan", json={"code": "1", "mode": "in", **bad}).status_code == 422
    assert api.put("/api/settings", json={"alert_time": "25:00"}).status_code == 422


def test_export_blocks_formulas(api):
    p = api.post("/api/products", json={"name": "=1+1", "category": "other"}).json()
    scan(api, p["codes"][0]["code"])
    assert "'=1+1" in api.get("/api/export.csv").text


# --- security ---

def test_changes_need_header(api):
    assert api.post("/api/scan", json={"code": "1", "mode": "in"}, headers={"X-Granary": ""}).status_code == 403


def test_password(api, monkeypatch):
    monkeypatch.setenv("GRANARY_PASSWORD", "hunter2")
    assert api.get("/api/summary").status_code == 401
    assert api.get("/api/summary", auth=("x", "wrong")).status_code == 401
    assert api.get("/api/summary", auth=("x", "hunter2")).status_code == 200
    assert api.get("/api/health").status_code == 200


def test_secrets_stay_on_the_server(api):
    with db.connect() as c:
        db.put_settings(c, {"gmail_refresh_token": "SECRET1", "gmail_client_secret": "SECRET2"})
    assert "SECRET3" not in api.put("/api/settings", json={"ntfy_token": "SECRET3"}).text
    assert "SECRET" not in api.get("/api/settings").text


# --- alerts ---

def test_digest_once_per_threshold_and_retry(api, monkeypatch):
    sent, fail = [], [True]

    def send(s, title, text):
        if fail[0]:
            raise alerts.AlertError("down")
        sent.append(text)
    monkeypatch.setitem(alerts.SENDERS, "ntfy", send)
    api.put("/api/settings", json={"ntfy_topic": "t"})
    scan(api, due_on=day(29))
    assert alerts.run() == {"ntfy": "down"}
    assert api.get("/api/summary").json()["problems"] == ["Alerts aren't being sent. down"]
    fail[0] = False
    alerts.run()
    alerts.run()
    assert len(sent) == 1 and "Bush Baked Beans" in sent[0] and "in 29 days" in sent[0]
    alerts.run(date.today() + timedelta(days=22))
    alerts.run(date.today() + timedelta(days=29))
    alerts.run(date.today() + timedelta(days=30))
    assert len(sent) == 3 and "(today)" in sent[2]


def test_gmail_flow(api, monkeypatch):
    calls = []

    class Reply:
        status_code = 200

        def __init__(self, body):
            self.body = body

        def json(self):
            return self.body

    def post(url, **kw):
        calls.append((url, kw))
        return Reply({"access_token": "at", "refresh_token": "rt"})
    monkeypatch.setattr(alerts.httpx, "post", post)
    url = api.post("/api/gmail/start", json={"client_id": "x.apps.googleusercontent.com", "client_secret": "s"}).json()["url"]
    state = url.split("state=")[1].split("&")[0]
    assert "gmail.send" in url and "code_challenge_method=S256" in url
    assert api.post("/api/gmail/finish", json={"url": "http://127.0.0.1:8420/?code=c&state=wrong"}).status_code == 502
    assert not calls
    assert api.post("/api/gmail/finish", json={"url": f"http://127.0.0.1:8420/?code=c&state={state}"}).status_code == 200
    api.put("/api/settings", json={"gmail_to": "a@example.com"})
    assert api.post("/api/alerts/test/gmail").status_code == 200
    raw = base64.urlsafe_b64decode(calls[-1][1]["json"]["raw"]).decode()
    assert "To: a@example.com" in raw and calls[-1][1]["headers"]["Authorization"] == "Bearer at"
    assert json.dumps(api.get("/api/settings").json()).count("rt") == 0 or api.get("/api/settings").json()["gmail_connected"]


def test_brand_files_are_served(api):
    page = api.get("/").text
    css = api.get("/style.css").text
    paths = [p.split('"')[0] for p in page.split('"/')[1:]] + ["brand/" + u.split(")")[0] for u in css.split("url(brand/")[1:]]
    paths += [i["src"][1:] for i in api.get("/site.webmanifest").json()["icons"]] + ["brand/mark-black.svg"]
    assert len(paths) >= 12
    for p in paths:
        assert api.get("/" + p).status_code == 200, p
    assert "fonts.g" not in page + css  # must work offline


# --- backups ---

def test_backup_and_restore(api, tmp_path):
    with db.connect() as c:
        db.put_settings(c, {"gmail_refresh_token": "SECRET1", "ntfy_token": "SECRET2"})
    scan(api, qty=4)
    name = api.post("/api/backups").json()["files"][0]["name"]
    raw = (backups.folder() / name).read_bytes()
    assert b"SECRET" not in raw and b"SECRET" not in api.get("/api/backup").content
    scan(api, qty=1, mode="out")
    assert api.post("/api/backups/restore", json={"name": name}).status_code == 200
    assert api.get("/api/products").json()[0]["qty"] == 4
    with db.connect() as c:
        s = db.get_settings(c)
    assert s["gmail_refresh_token"] == "SECRET1" and s["ntfy_token"] == "SECRET2" and s["last_backup"]
    safety = next(f["name"] for f in api.get("/api/backups").json()["files"] if "before-restore" in f["name"])
    api.post("/api/backups/restore", json={"name": safety})
    assert api.get("/api/products").json()[0]["qty"] == 3


def test_restore_refuses_bad_files(api):
    scan(api)
    backups.folder().mkdir()
    (backups.folder() / "junk.db").write_bytes(b"not a database" * 100)
    (backups.folder() / "empty.db").write_bytes(b"")
    newer = backups.folder() / "newer.db"
    backups.snapshot(newer)
    import sqlite3
    c = sqlite3.connect(newer)
    c.execute("PRAGMA user_version=99")
    c.close()
    for name in ("junk.db", "empty.db", "newer.db", "../g.db", "missing.db"):
        assert api.post("/api/backups/restore", json={"name": name}).status_code == 409, name
    assert api.get("/api/products").json()[0]["qty"] == 1


def test_backup_failure_is_shown(api, monkeypatch, tmp_path):
    (tmp_path / "file").write_text("")
    monkeypatch.setenv("GRANARY_BACKUPS", str(tmp_path / "file"))
    assert api.post("/api/backups").status_code == 409
    assert "Backups aren't working" in api.get("/api/summary").json()["problems"][0]


def test_prune(api):
    backups.folder().mkdir()
    start = date(2026, 12, 30)
    for n in range(500):
        (backups.folder() / f"granary-{start - timedelta(days=n)}.db").touch()
    (backups.folder() / "my-own-copy.db").touch()
    backups.prune()
    names = sorted(p.name for p in backups.folder().iterdir())
    assert "my-own-copy.db" in names and "granary-2026-12-17.db" in names and "granary-2026-12-16.db" not in names
    assert "granary-2026-11-30.db" in names and len(names) == 1 + 14 + 11


def test_scheduler_runs_each_job_once_and_retries(api, monkeypatch):
    calls, clock, results = [], [0], {"backup": [False, True], "alerts": [True]}

    class Stop:  # each turn of the loop is 1,000 seconds later
        turns = 12

        def wait(self, _):
            self.turns -= 1
            clock[0] += 1000
            return self.turns < 0

    def job(name):
        def run():
            calls.append((name, clock[0]))
            return results[name].pop(0)
        return run
    monkeypatch.setattr(scheduler, "_backup_ok", job("backup"))
    monkeypatch.setattr(scheduler, "_alerts_ok", job("alerts"))
    monkeypatch.setattr(scheduler.time, "monotonic", lambda: clock[0])

    class Noon(scheduler.datetime):
        @classmethod
        def now(cls):
            return cls(2026, 12, 30, 12, 0)
    monkeypatch.setattr(scheduler, "datetime", Noon)
    LOOP(Stop())
    assert calls == [("backup", 1000), ("alerts", 1000), ("backup", 5000)]


# --- shopping and rotation ---

def test_shopping(api, monkeypatch):
    r = scan(api, qty=2)  # 1,800 kcal
    p = api.get(f"/api/products/{r['product']['id']}").json()
    api.put(f"/api/products/{p['id']}", json={**p, "min_qty": 5})
    api.put("/api/settings", json={"goal_food_days": 90, "goal_water_days": 14})
    s = api.get("/api/shopping").json()
    assert s["items"][0]["need"] == 3
    food, water = s["goals"]
    assert food["short"] == 178200 and food["examples"] == [{"id": p["id"], "name": "Baked Beans", "count": 198}]
    assert water["short"] == 14 and water["examples"] == []
    assert api.post("/api/shopping/send").status_code == 409
    sent = []
    monkeypatch.setitem(alerts.SENDERS, "ntfy", lambda s, title, text: sent.append(text))
    api.put("/api/settings", json={"ntfy_topic": "t"})
    assert api.post("/api/shopping/send").status_code == 200
    assert "3 x Bush Baked Beans, have 2 of 5" in sent[0] and "178,200 more calories to reach 90 days" in sent[0]


def test_shopping_goal_met_or_unset(api):
    assert api.get("/api/shopping").json() == {"items": [], "goals": [], "has_goals": False}
    scan(api, qty=100)
    api.put("/api/settings", json={"goal_food_days": 10})
    assert api.get("/api/shopping").json()["goals"] == []


def test_rotation_for_other_items(api, monkeypatch):
    p = api.post("/api/products", json={"name": "Gasoline", "category": "other", "rotate_days": 90}).json()
    r = scan(api, p["codes"][0]["code"], qty=5)
    assert r["due_on"] == day(90)
    sent = []
    monkeypatch.setitem(alerts.SENDERS, "ntfy", lambda s, title, text: sent.append(text))
    api.put("/api/settings", json={"ntfy_topic": "t"})
    alerts.run(date.today() + timedelta(days=60))
    assert sent[0].startswith("Rotate:\n- 5 x Gasoline")
    assert api.post(f"/api/lots/{r['product']['lots'][0]['id']}/rotate").status_code == 200


# --- part-used packages ---

RICE = {"name": "White rice", "category": "food", "size": "5 lb", "servings": 50, "serving_cups": 0.25, "kcal": 160}


def test_use_a_cup_of_rice(api):
    p = api.post("/api/products", json=RICE).json()
    assert p["units"]["cups"] == 12.5 and p["units"]["lb"] == pytest.approx(5, abs=.001)
    scan(api, p["codes"][0]["code"], qty=2)
    r = api.post(f"/api/products/{p['id']}/use", json={"amount": 1, "unit": "cups"}).json()
    assert r["used"] == "1 cup" and r["product"]["qty"] == pytest.approx(1.92)
    assert api.get("/api/summary").json()["food"]["kcal"] == pytest.approx(2 * 8000 - 4 * 160)
    api.post(f"/api/txns/{r['txn']}/undo")
    assert api.get("/api/products").json()[0]["qty"] == 2
    r = api.post(f"/api/products/{p['id']}/use", json={"amount": 6, "unit": "lb"}).json()  # more than one bag
    assert r["product"]["qty"] == pytest.approx(.8, abs=.001)
    r = api.post(f"/api/products/{p['id']}/use", json={"amount": 50, "unit": "servings"})
    assert r.status_code == 409 and r.json()["detail"].startswith("Only 40") and "servings left" in r.json()["detail"]


def test_using_it_up_a_bit_at_a_time_reaches_zero(api):
    p = api.post("/api/products", json={**RICE, "servings": 7}).json()
    scan(api, p["codes"][0]["code"])
    for _ in range(7):
        r = api.post(f"/api/products/{p['id']}/use", json={"amount": 1, "unit": "servings"})
        assert r.status_code == 200
    assert r.json()["product"]["qty"] == 0 and r.json()["product"]["lots"] == []


def test_use_needs_the_facts(api):
    p = api.post("/api/products", json={"name": "Flour", "category": "food"}).json()
    scan(api, p["codes"][0]["code"])
    assert api.post(f"/api/products/{p['id']}/use", json={"amount": 1, "unit": "cups"}).status_code == 409
    assert api.post(f"/api/products/{p['id']}/use", json={"amount": 0, "unit": "each"}).status_code == 422
    assert api.get("/api/products").json()[0]["qty"] == 1


def test_scanning_out_a_bulk_item_asks_first(api):
    p = api.post("/api/products", json={**RICE, "bulk": True}).json()
    code = p["codes"][0]["code"]
    assert api.post("/api/scan", json={"code": code, "mode": "out"}).status_code == 409
    scan(api, code)
    assert scan(api, code, mode="out")["status"] == "ask"
    assert api.get("/api/products").json()[0]["qty"] == 1


def test_opened_package_rounds_up_on_the_shopping_list(api):
    p = api.post("/api/products", json={**RICE, "min_qty": 3}).json()
    scan(api, p["codes"][0]["code"], qty=2)
    api.post(f"/api/products/{p['id']}/use", json={"amount": 1, "unit": "cups"})
    item = api.get("/api/shopping").json()["items"][0]
    assert item["need"] == 2 and item["have"] == 1.92


@pytest.mark.parametrize("text,want", [("5 lb", 2268), ("5LB bag", 2268), ("15 oz (425 g)", 425.2), ("794g", 794), ("1.5 kg", 1500),
                                       ("12 fl oz", None), ("6 x 100 g", None), ("24 TABLET", None), ("", None), ("5 gal", None)])
def test_weight(text, want):
    assert units.weight_g(text) == (pytest.approx(want, abs=.1) if want else None)


@pytest.mark.parametrize("text,want", [("0.5 cup (130 g)", .5), ("1/4 cup (45g)", .25), ("1 1/2 cups", 1.5), ("2 cups", 2), ("30 g", None), ("1/0 cup", None)])
def test_cups(text, want):
    assert units.cups(text) == want


def old_schema():
    """The tables as they were in 0.3."""
    s = db.SCHEMA.replace("shelf_months INTEGER,                                          -- copied", "shelf_days INTEGER, -- copied")
    s = s.replace("packed_on TEXT, shelf_months INTEGER, ", "")
    assert "  weight_unit TEXT" in s
    return "\n".join(l for l in s.splitlines() if not l.strip().startswith(("packaging TEXT", "warn TEXT", "weight_unit TEXT", "serving_size TEXT")))


def test_upgrade_from_first_schema(tmp_path, monkeypatch):
    import sqlite3
    monkeypatch.setenv("GRANARY_DB", str(tmp_path / "old.db"))
    old = old_schema().replace("net_g REAL, serving_cups REAL,", "").replace("bulk INTEGER NOT NULL DEFAULT 0,", "")
    c = sqlite3.connect(tmp_path / "old.db")
    c.executescript(old + "PRAGMA user_version=1; INSERT INTO products(name,category,size) VALUES ('Rice','food','5 lb');")
    assert "net_g" not in [r[1] for r in c.execute("PRAGMA table_info(products)")]
    c.close()
    db.init()
    db.init()
    with db.connect() as c:
        row = c.execute("SELECT * FROM products").fetchone()
        assert row["net_g"] == 2268 and row["bulk"] == 0 and row["serving_cups"] is None
        assert c.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION


# --- best by and shelf life ---

def months(n, start=None):
    with db.connect() as c:
        return c.execute("SELECT date(?, ?)", (start or date.today().isoformat(), f"+{n} months")).fetchone()[0]


def food(api, **kw):
    p = api.post("/api/products", json={**RICE, **kw}).json()
    return p, p["codes"][0]["code"]


def test_best_by_and_shelf_life_are_separate(api):
    p, code = food(api, packaging="mylar_o2", shelf_months=300)
    r = scan(api, code, due_on=day(20))
    assert (r["due_on"], r["packaging"], r["ends_on"]) == (day(20), "mylar_o2", months(300))
    r = scan(api, code)
    assert r["due_on"] is None and r["ends_on"] == months(300)  # no made-up best by date
    r = scan(api, code, packaging="original", shelf_months=None)
    assert r["packaging"] == "original" and r["ends_on"] is None
    assert len(r["product"]["lots"]) == 3
    csv = api.get("/api/export.csv").text
    assert "shelf_life_ends" in csv and months(300) in csv


def test_past_best_by_but_within_shelf_life(api):
    p, code = food(api, shelf_months=300)
    lot = scan(api, code, due_on=day(5))["product"]["lots"][0]
    base = {"qty": 1, "location_id": None}
    s = api.get("/api/summary").json()
    assert s["due"] == []  # the front page goes by shelf life when there is one
    api.put(f"/api/lots/{lot['id']}", json={**base, "due_on": day(-5), "packed_on": day(-100)})
    s = api.get("/api/summary").json()
    assert s["due"] == [] and s["food"]["kcal_past_due"] == 0
    api.put(f"/api/lots/{lot['id']}", json={**base, "due_on": day(-5), "packed_on": day(-100), "shelf_months": 1})
    s = api.get("/api/summary").json()
    assert [d["kind"] for d in s["due"]] == ["shelf_life"] and s["food"]["kcal_past_due"] == 8000
    r = api.put(f"/api/lots/{lot['id']}", json={**base, "due_on": day(-5), "shelf_months": None}).json()
    assert r["lots"][0]["packed_on"] is None
    assert [d["kind"] for d in api.get("/api/summary").json()["due"]] == ["best_by"]


def test_uses_what_runs_out_of_time_first(api):
    p, code = food(api)
    scan(api, code, due_on=day(100), packaging="mylar_o2", shelf_months=300)
    scan(api, code, due_on=day(400), packaging="original")
    t = scan(api, code, mode="out")["taken"][0]
    assert t["packaging"] == "original" and t["ends_on"] is None
    row = api.get("/api/products").json()[0]
    assert row["next_due"] == months(300) and row["next_is_shelf_life"] == 1


def test_revising_one_check_in(api):
    p, code = food(api)
    scan(api, code)
    r = scan(api, code)
    url = f"/api/txns/{r['txn']}/date"
    api.post(url, json={"packaging": "mylar"})
    api.post(url, json={"shelf_months": 120})
    r = api.post(url, json={"due_on": day(9)}).json()
    assert (r["packaging"], r["shelf_months"], r["due_on"], r["ends_on"]) == ("mylar", 120, day(9), months(120))
    lots = api.get(f"/api/products/{p['id']}").json()["lots"]
    assert [(l["qty"], l["packaging"]) for l in lots] == [(1, "mylar"), (1, "")]
    assert api.post(url, json={"packaging": "sock"}).status_code == 422


def test_editing_the_item_updates_stock_that_had_the_old_setting(api):
    p, code = food(api)
    scan(api, code)
    scan(api, code, packaging="mylar_o2", shelf_months=300)
    lots = api.put(f"/api/products/{p['id']}", json={**RICE, "packaging": "original", "shelf_months": 24}).json()["lots"]
    assert [(l["packaging"], l["ends_on"]) for l in lots] == [("original", months(24)), ("mylar_o2", months(300))]
    lots = api.put(f"/api/products/{p['id']}", json=RICE).json()["lots"]
    assert [(l["packaging"], l["ends_on"]) for l in lots] == [("mylar_o2", months(300)), ("", None)]


def test_medicine_goes_by_expiration(api):
    p = api.post("/api/products", json={"name": "Aspirin", "category": "medicine", "shelf_months": 24}).json()
    r = scan(api, p["codes"][0]["code"])
    assert r["due_on"] == months(24) and r["ends_on"] is None
    scan(api, p["codes"][0]["code"], due_on=day(-1))
    assert [d["kind"] for d in api.get("/api/summary").json()["due"]] == ["expires"]


def test_rotated_items_ignore_shelf_life(api):
    p = api.post("/api/products", json={"name": "Gas", "category": "other", "rotate_days": 90, "shelf_months": 1, "packaging": "can"}).json()
    r = scan(api, p["codes"][0]["code"])
    assert r["due_on"] == day(90) and r["ends_on"] is None


def cfg(alert=True, days=(60, 30, 7, 0), soon=60):
    return {"alert": alert, "days": list(days), "soon": soon}


@pytest.mark.parametrize("on,want", [(("best_by", "shelf_life"), ["Best By", "End of Shelf Life"]), (("best_by",), ["Best By"]),
                                     (("shelf_life",), ["End of Shelf Life"]), ((), [])])
def test_alerts_for_each_date(api, monkeypatch, on, want):
    sent = []
    monkeypatch.setitem(alerts.SENDERS, "ntfy", lambda s, title, text: sent.append(text))
    api.put("/api/settings", json={"ntfy_topic": "t", "warn": {k: cfg(k in on) for k in ("best_by", "shelf_life")}})
    p, code = food(api, shelf_months=12)
    scan(api, code, due_on=day(100))
    for n in range(0, 400):
        alerts.run(date.today() + timedelta(days=n))
    assert len(sent) == 4 * len(want)  # 60, 30, 7 and 0 days before each date
    assert list(dict.fromkeys(t.split(":")[0] for t in sent)) == want
    if "best_by" in on:
        assert f"Shelf life ends {months(12)}" in sent[0]


def test_same_day_for_both_dates_alerts_once(api, monkeypatch):
    sent = []
    monkeypatch.setitem(alerts.SENDERS, "ntfy", lambda s, title, text: sent.append(text))
    api.put("/api/settings", json={"ntfy_topic": "t"})
    p, code = food(api, shelf_months=1)
    scan(api, code, due_on=months(1))
    alerts.run()
    assert len(sent) == 1 and sent[0].count("White rice") == 1


def test_all_alerts_off(api, monkeypatch):
    sent = []
    monkeypatch.setitem(alerts.SENDERS, "ntfy", lambda s, title, text: sent.append(text))
    api.put("/api/settings", json={"ntfy_topic": "t", "alerts_on": False})
    scan(api, due_on=day(3))
    assert alerts.run() == {} and sent == []
    assert api.get("/api/products").json()[0]["tags"] == ["Approaching Best-By"]  # tags don't depend on alerts
    api.put("/api/settings", json={"alerts_on": True})
    alerts.run()
    assert len(sent) == 1


def test_an_item_can_have_its_own_alerts(api, monkeypatch):
    sent = []
    monkeypatch.setitem(alerts.SENDERS, "ntfy", lambda s, title, text: sent.append(text))
    api.put("/api/settings", json={"ntfy_topic": "t"})
    quiet, a = food(api, name="Quiet", warn={"best_by": cfg(False, soon=5)})
    early, b = food(api, name="Early", warn={"best_by": cfg(days=[7, 200, 200], soon=300)})
    plain, c = food(api, name="Plain")
    for code in (a, b, c):
        scan(api, code, due_on=day(150))
    alerts.run()
    assert len(sent) == 1 and "Early" in sent[0] and "Quiet" not in sent[0] and "Plain" not in sent[0]
    assert early["warn"]["best_by"]["days"] == [200, 7]
    assert {p["name"]: p["tags"] for p in api.get("/api/products").json()} == {"Quiet": [], "Early": ["Approaching Best-By"], "Plain": []}
    api.put(f"/api/products/{early['id']}", json={**RICE, "warn": {}})  # back to the default
    assert api.get(f"/api/products/{early['id']}").json()["lots"][0]["tags"] == []
    for bad in ({"best_by": cfg(days=[])}, {"best_by": cfg(days=[-1])}, {"nope": cfg()}):
        assert api.post("/api/products", json={**RICE, "warn": bad}).status_code == 422


def test_changing_one_default_keeps_the_others(api):
    api.put("/api/settings", json={"warn": {"rotate": cfg(False)}})
    warn = api.put("/api/settings", json={"warn": {"best_by": cfg(days=[90], soon=120)}}).json()["warn"]
    assert not warn["rotate"]["alert"] and warn["best_by"]["days"] == [90] and warn["expires"] == cfg()


@pytest.mark.parametrize("best,ends,want", [
    (61, 61, []), (60, None, ["Approaching Best-By"]), (0, None, ["Approaching Best-By"]), (-1, None, ["Past Best-By"]),
    (-1, 400, ["Past Best-By"]), (-1, 60, ["Past Best-By", "Approaching Shelf Life"]), (None, 0, ["Approaching Shelf Life"]),
    (5, 50, ["Approaching Best-By", "Approaching Shelf Life"]), (-50, -1, ["Expired"]), (None, None, [])])
def test_tags(best, ends, want):
    lot = {"category": "food", "rotate_days": None, "due_on": best if best is None else day(best), "ends_on": ends if ends is None else day(ends)}
    assert inventory.tags(lot, db.DEFAULTS["warn"], date.today()) == want
    pill = {**lot, "category": "medicine", "due_on": lot["ends_on"], "ends_on": None}
    assert inventory.tags(pill, db.DEFAULTS["warn"], date.today()) == [t for t in want if "Best" not in t]
    assert inventory.tags({**lot, "rotate_days": 90, "ends_on": None}, db.DEFAULTS["warn"], date.today()) == []


def test_tags_in_lists_and_export(api):
    p, code = food(api)
    scan(api, code, due_on=day(-3))
    scan(api, code, due_on=day(3))
    row = api.get("/api/products").json()[0]
    assert row["tags"] == ["Approaching Best-By", "Past Best-By"]
    assert [l["tags"] for l in api.get(f"/api/products/{p['id']}").json()["lots"]] == [["Past Best-By"], ["Approaching Best-By"]]
    assert "Past Best-By" in api.get("/api/export.csv").text


def test_upgrade_turns_estimated_dates_into_shelf_life(tmp_path, monkeypatch):
    import sqlite3
    monkeypatch.setenv("GRANARY_DB", str(tmp_path / "old.db"))
    c = sqlite3.connect(tmp_path / "old.db")
    c.executescript(old_schema() + """PRAGMA user_version=2;
        INSERT INTO products(id,name,category,shelf_days,rotate_days) VALUES (1,'PB','food',730,NULL),(2,'Pills','medicine',730,NULL),(3,'Gas','other',90,90);
        INSERT INTO lots(product_id,qty,due_on,added_on) VALUES (1,2,'2028-12-29','2026-12-30'),(1,1,'2028-03-31','2026-12-30'),
          (2,1,'2028-12-29','2026-12-30'),(3,1,'2027-03-30','2026-12-30');
        INSERT INTO settings VALUES ('alert_days','[45, 5]');""")
    c.close()
    db.init()
    db.init()
    with db.connect() as c:
        assert [tuple(r) for r in c.execute("SELECT due_on, packed_on, shelf_months FROM lots ORDER BY id")] == [
            (None, "2026-12-30", 24), ("2028-03-31", None, None), ("2028-12-29", None, None), ("2027-03-30", None, None)]
        assert [r[0] for r in c.execute("SELECT shelf_months FROM products ORDER BY id")] == [24, 24, 3]
        s = db.get_settings(c)
        assert s["warn"]["rotate"] == cfg(days=[45, 5], soon=45) and "alert_days" not in s


# --- updates ---

@pytest.fixture
def host(tmp_path, monkeypatch):
    """The folders install.sh sets up."""
    monkeypatch.setenv("GRANARY_UPDATE", str(tmp_path / "update"))
    for d in ("ask", "state"):
        (tmp_path / "update" / d).mkdir(parents=True)
    (tmp_path / "update/state/status").write_text("ready\n")
    return tmp_path / "update"


def github(monkeypatch, code=200, **body):
    import httpx
    monkeypatch.setattr(updates.httpx, "get", lambda *a, **k: httpx.Response(code, json=body))


@pytest.mark.parametrize("tag,newer", [("v99.0.0", True), (f"v{__version__}", False), ("v0.0.9", False), ("v0.10.0", True)])
def test_check_for_updates(api, host, monkeypatch, tag, newer):
    github(monkeypatch, tag_name=tag, body="- New things")
    r = api.post("/api/update/check").json()
    assert (r["newer"], r["latest"], r["can_update"], r["notes"]) == (newer, tag[1:], True, "- New things")


def test_check_when_github_is_unavailable(api, monkeypatch):
    github(monkeypatch, 403, message="rate limit")
    assert api.post("/api/update/check").status_code == 409

    def down(*a, **k):
        raise updates.httpx.ConnectError("no")
    monkeypatch.setattr(updates.httpx, "get", down)
    assert "online" in api.post("/api/update/check").json()["detail"]


def test_update_request(api, host):
    assert api.post("/api/update").json()["state"] == "running"
    assert (host / "ask/request").exists() and len(api.get("/api/backups").json()["files"]) == 1
    assert api.post("/api/update").status_code == 409  # already running
    import os
    old = (host / "ask/request").stat().st_mtime - 200
    os.utime(host / "ask/request", (old, old))
    assert api.get("/api/update").json()["state"] == "failed"  # nothing on the host picked it up
    assert api.post("/api/update").json()["state"] == "running"
    (host / "ask/request").unlink()
    (host / "state/status").write_text("ok\n")
    assert api.get("/api/update").json()["state"] == "ok"


def test_no_update_without_the_host_service(api, tmp_path, monkeypatch):
    monkeypatch.setenv("GRANARY_UPDATE", str(tmp_path / "nothing"))
    assert not api.get("/api/update").json()["can_update"]
    assert api.post("/api/update").status_code == 409


def test_no_update_if_the_backup_fails(api, host, monkeypatch):
    def fail():
        raise backups.BackupError("full")
    monkeypatch.setattr(backups, "run", fail)
    assert api.post("/api/update").status_code == 409 and not (host / "ask/request").exists()


def test_this_version_is_in_the_changelog():
    from pathlib import Path
    assert f"\n## {__version__}\n" in Path("CHANGELOG.md").read_text()


# --- units ---

def test_units_are_remembered(api):
    p = api.post("/api/products", json={"name": "Soup", "category": "food", "net_g": 15 * units.GRAMS["oz"], "weight_unit": "oz"}).json()
    assert p["weight_unit"] == "oz" and p["units"]["oz"] == pytest.approx(15) and p["units"]["lb"] == pytest.approx(.9375)
    assert api.post("/api/products", json={"name": "x", "category": "food", "weight_unit": "stone"}).status_code == 422


def test_upgrade_from_0_4_0(tmp_path, monkeypatch):
    import sqlite3
    monkeypatch.setenv("GRANARY_DB", str(tmp_path / "old.db"))
    c = sqlite3.connect(tmp_path / "old.db")
    c.executescript("\n".join(l for l in db.SCHEMA.splitlines() if "weight_unit" not in l and "serving_size" not in l)
                    + "PRAGMA user_version=3; INSERT INTO products(name,category,net_g,shelf_months) VALUES ('Rice','food',2268,24);")
    c.close()
    db.init()
    db.init()
    with db.connect() as c:
        row = c.execute("SELECT * FROM products").fetchone()
        assert (row["net_g"], row["shelf_months"], row["weight_unit"], row["volume_unit"]) == (2268, 24, "", "")


@pytest.mark.parametrize("facts,want", [
    ({"serving_size": "2 Tbsp (33 g)", "net_g": 1361, "servings": 41}, "2 Tbsp (33 g)"),
    ({"net_g": 5 * units.GRAMS["lb"], "servings": 50, "serving_cups": .25}, "1/4 cup (about 1.6 oz)"),
    ({"net_g": 500, "weight_unit": "g", "servings": 10}, "about 50 g"),
    ({"serving_cups": 1.5}, "1.5 cups"), ({"servings": 4}, ""), ({}, "")])
def test_serving_size(api, facts, want):
    p = api.post("/api/products", json={"name": "x", "category": "food", **facts}).json()
    assert p["serving"] == want == api.get("/api/products").json()[0]["serving"]


def test_cups_come_from_the_serving_size(api):
    p = api.post("/api/products", json={"name": "x", "category": "food", "servings": 10, "serving_size": "1/4 cup (45 g)"}).json()
    assert p["units"]["cups"] == 2.5
    assert api.post("/api/products", json={"name": "y", "category": "medicine", "servings": 10, "net_g": 5}).json()["serving"] == ""


def test_lookup_keeps_the_serving_size():
    assert lookup.from_off({"product_name": "Beans", "serving_quantity": 130, "serving_size": "0.5 cup (130 g)"})["serving_size"] == "0.5 cup (130 g)"
    assert lookup.from_off({"product_name": "Rice"})["serving_size"] == "100 g"


def test_same_item_with_two_expirations(api):
    p = api.post("/api/products", json={"name": "Tylenol", "category": "medicine", "servings": 100}).json()
    code = p["codes"][0]["code"]
    scan(api, code, due_on=day(700))
    scan(api, code, due_on=day(30), qty=2)
    row, = api.get("/api/products").json()
    assert row["qty"] == 3 and [(l["qty"], l["due_on"], l["tags"]) for l in row["lots"]] == [
        (2, day(30), ["Approaching Shelf Life"]), (1, day(700), [])]
    later = row["lots"][1]["id"]
    url = f"/api/products/{p['id']}/use"
    r = api.post(url, json={"amount": 25, "unit": "servings", "lot_id": later}).json()
    assert [(t["due_on"], t["id"]) for t in r["taken"]] == [(day(700), later)]
    assert [l["qty"] for l in r["product"]["lots"]] == [2, .75]
    r = api.post(url, json={"amount": 1, "unit": "each", "lot_id": later})
    assert r.status_code == 409 and r.json()["detail"] == "Only 0.75 packages left"
    assert api.post(url, json={"amount": 1, "unit": "each", "lot_id": 9999}).status_code == 409
    assert api.post(url, json={"amount": 1, "unit": "each"}).json()["taken"][0]["due_on"] == day(30)


def test_front_page_goes_by_shelf_life_then_best_by(api):
    p, code = food(api)
    scan(api, code, due_on=day(5), packaging="mylar_o2", shelf_months=300)  # long shelf life: not listed
    scan(api, code, due_on=day(400), shelf_months=1)
    scan(api, code, due_on=day(6))
    due = api.get("/api/summary").json()["due"]
    assert [(d["kind"], d["due_on"]) for d in due] == [("best_by", day(6)), ("shelf_life", months(1))]
